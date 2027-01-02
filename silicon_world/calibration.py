# -*- coding: utf-8 -*-
"""概率校准引擎：让输入 L0 固化层（freeze）的 prob 来自校准集，而非模型嘴上自报。

核心问题：大模型直接自报的置信度严重失准（过度自信或讨好）。
解决路径（对应宪章第五条「阈值按判错代价设定 → 在真实日志上校准 → 固化」）：
1. 通过多样本一致性频率（`estimate_consistency_prob`）或 token logprobs 获得原始经验概率；
2. 在 `CriterionPlugin.calibration` 校准集样本上用 Platt Scaling（带 L2 正则的逻辑回归）拟合
   校准映射 `sigmoid(a * logit(p_raw) + b)`；
3. 计算校准前后的 ECE（期望校准误差）与 Brier Score，输出可序列化、可版本钉住的校准器参数。
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Tuple

from silicon_core import CoreError
from silicon_core.judgment import Choice, Noul, Score

__all__ = [
    "CalibrationSample", "CalibrationReport", "ProbabilityCalibrator",
    "brier_score", "expected_calibration_error", "estimate_consistency_prob",
]

_EPS = 1e-6


def _clamp_prob(p: float) -> float:
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(p):
        raise CoreError("概率必须是有限浮点数，实得 %r" % (p,))
    if not 0.0 <= float(p) <= 1.0:
        raise CoreError("概率越界 [0, 1]: %r" % (p,))
    return float(p)


def _logit(p: float) -> float:
    pc = min(1.0 - _EPS, max(_EPS, p))
    return math.log(pc / (1.0 - pc))


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-min(x, 60.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(x, -60.0))
    return z / (1.0 + z)


@dataclass(frozen=True)
class CalibrationSample:
    """一条校准集标注样本：(原始概率, 真实是否正确)。"""

    raw_prob: float
    correct: bool

    def __post_init__(self) -> None:
        _clamp_prob(self.raw_prob)
        if not isinstance(self.correct, bool):
            raise CoreError("CalibrationSample.correct 必须是 bool")


@dataclass(frozen=True)
class CalibrationReport:
    """校准评估报告。"""

    n_samples: int
    slope: float
    intercept: float
    ece_before: float
    ece_after: float
    brier_before: float
    brier_after: float


def brier_score(probs: Sequence[float], labels: Sequence[bool]) -> float:
    """Brier Score（越低越好，0.0 表示完美校准且全对）。"""
    if not probs or len(probs) != len(labels):
        raise CoreError("probs 与 labels 必须非空且等长")
    total = 0.0
    for p, y in zip(probs, labels):
        pf = _clamp_prob(p)
        yf = 1.0 if y else 0.0
        total += (pf - yf) ** 2
    return total / len(probs)


def expected_calibration_error(probs: Sequence[float], labels: Sequence[bool],
                               n_bins: int = 10) -> float:
    """ECE（期望校准误差，越低越好）。"""
    if not probs or len(probs) != len(labels):
        raise CoreError("probs 与 labels 必须非空且等长")
    if n_bins <= 0:
        raise CoreError("n_bins 必须为正整数")
    bins: List[List[Tuple[float, float]]] = [[] for _ in range(n_bins)]
    for p, y in zip(probs, labels):
        pf = _clamp_prob(p)
        idx = min(n_bins - 1, int(pf * n_bins))
        bins[idx].append((pf, 1.0 if y else 0.0))
    n = len(probs)
    ece = 0.0
    for b in bins:
        if not b:
            continue
        avg_p = sum(x[0] for x in b) / len(b)
        avg_y = sum(x[1] for x in b) / len(b)
        ece += (len(b) / n) * abs(avg_p - avg_y)
    return ece


def estimate_consistency_prob(votes: Sequence[str]) -> Tuple[str, float]:
    """由多次独立采样投票计算多数选项与经验一致性概率（避免盲信单次口头置信度）。"""
    if not votes:
        raise CoreError("votes 不能为空")
    counts = Counter(votes)
    # 同票时按字典序确定性打破平局
    winner, freq = sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))[0]
    return winner, float(freq) / float(len(votes))


class ProbabilityCalibrator:
    """纯标准库 Platt Scaling 概率校准器（带 L2 正则，防小样本过拟合）。"""

    def __init__(self, slope: float = 1.0, intercept: float = 0.0,
                 fitted: bool = False, n_samples: int = 0) -> None:
        if not math.isfinite(slope) or not math.isfinite(intercept):
            raise CoreError("校准参数必须是有限浮点数")
        if type(fitted) is not bool:
            raise CoreError("fitted 必须是 bool")
        if isinstance(n_samples, bool) or not isinstance(n_samples, int) or n_samples < 0:
            raise CoreError("n_samples 必须是非负整数")
        self.slope = float(slope)
        self.intercept = float(intercept)
        self.fitted = fitted
        self.n_samples = int(n_samples)

    def fit(self, samples: Sequence[CalibrationSample], *,
            l2: float = 1e-2, steps: int = 400, lr: float = 0.1) -> CalibrationReport:
        """在校准集样本上拟合 Platt 参数，返回校准前后的 ECE 与 Brier Score。"""
        if len(samples) < 2:
            raise CoreError("校准样本至少需要 2 条，实得 %d" % len(samples))
        xs = [_logit(s.raw_prob) for s in samples]
        ys = [1.0 if s.correct else 0.0 for s in samples]
        raw_probs = [s.raw_prob for s in samples]
        labels = [s.correct for s in samples]

        ece_before = expected_calibration_error(raw_probs, labels)
        brier_before = brier_score(raw_probs, labels)

        # 梯度下降优化带 L2 正则的对数似然（slope 锚定在 1.0 附近，intercept 锚定在 0.0）
        a, b = 1.0, 0.0
        n = float(len(samples))
        for _ in range(steps):
            ga = l2 * (a - 1.0)
            gb = l2 * b
            for x, y in zip(xs, ys):
                p = _sigmoid(a * x + b)
                diff = p - y
                ga += (diff * x) / n
                gb += diff / n
            a -= lr * ga
            b -= lr * gb
            # 保持单调性：原始概率越高，校准概率不降
            if a < 0.05:
                a = 0.05

        self.slope = a
        self.intercept = b
        self.fitted = True
        self.n_samples = len(samples)

        cal_probs = [self.calibrate(p) for p in raw_probs]
        return CalibrationReport(
            n_samples=len(samples),
            slope=round(self.slope, 6),
            intercept=round(self.intercept, 6),
            ece_before=round(ece_before, 6),
            ece_after=round(expected_calibration_error(cal_probs, labels), 6),
            brier_before=round(brier_before, 6),
            brier_after=round(brier_score(cal_probs, labels), 6),
        )

    def calibrate(self, raw_prob: float) -> float:
        """将原始概率映射为校准概率（未拟合时恒等返回，绝不静默伪造）。"""
        p = _clamp_prob(raw_prob)
        if not self.fitted:
            return p
        out = _sigmoid(self.slope * _logit(p) + self.intercept)
        return max(0.0, min(1.0, round(out, 6)))

    def calibrate_judgment(self, judgment: Any) -> Any:
        """用校准后的概率重建类型化判断对象。"""
        if isinstance(judgment, Choice):
            return Choice(
                question_id=judgment.question_id,
                options=judgment.options,
                picked=judgment.picked,
                prob=self.calibrate(judgment.prob),
            )
        if isinstance(judgment, Score):
            return Score(
                question_id=judgment.question_id,
                value=judgment.value,
                prob=self.calibrate(judgment.prob),
                unit=judgment.unit,
            )
        if isinstance(judgment, Noul):
            return Noul(
                question_id=judgment.question_id,
                reason=judgment.reason,
                prob=self.calibrate(judgment.prob),
            )
        raise CoreError("不支持校准的判断类型: %r" % type(judgment))

    def to_dict(self) -> Dict[str, Any]:
        return {"slope": self.slope, "intercept": self.intercept,
                "fitted": self.fitted, "n_samples": self.n_samples}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProbabilityCalibrator":
        return cls(
            slope=float(data["slope"]),
            intercept=float(data["intercept"]),
            fitted=bool(data["fitted"]),
            n_samples=int(data.get("n_samples", 0)),
        )

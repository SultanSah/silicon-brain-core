# -*- coding: utf-8 -*-
"""类型化判断与固化。

概率判断可以存在，但不得直接进入裁决链——
它必须先固化为带哈希的确定性产物，裁决链只引用该产物的哈希。
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Dict, List, Optional

from . import QUESTION_TYPES, CoreError, EnumViolation, digest

__all__ = ["Choice", "Score", "Noul", "FrozenJudgment", "freeze", "BELOW_THRESHOLD"]

#: 未达阈值时的判定值。不得据此执行动作。
BELOW_THRESHOLD = "未达阈值"


@dataclass(frozen=True)
class Choice:
    """从预先声明的有限选项集中选一。"""
    question_id: str
    options: tuple
    picked: str
    prob: float

    def __post_init__(self) -> None:
        if self.picked not in self.options:
            raise EnumViolation("所选项不在预声明选项集内: %r" % self.picked)
        if not 0.0 <= self.prob <= 1.0:
            raise CoreError("概率越界: %r" % self.prob)


@dataclass(frozen=True)
class Score:
    """对预先声明的标量打分。"""
    question_id: str
    value: float
    prob: float
    unit: str = "1"

    def __post_init__(self) -> None:
        if not 0.0 <= self.prob <= 1.0:
            raise CoreError("概率越界: %r" % self.prob)


@dataclass(frozen=True)
class Noul:
    """明确弃权：无可选项、无足够证据、或应交由人。"""
    question_id: str
    reason: str
    prob: float

    def __post_init__(self) -> None:
        if not 0.0 <= self.prob <= 1.0:
            raise CoreError("概率越界: %r" % self.prob)


@dataclass(frozen=True)
class FrozenJudgment:
    """固化后的判断产物。裁决链只引用它的哈希，不读原始概率。

    content 用 MappingProxyType 包装——frozen=True 只冻结属性绑定，
    不冻结字典内容；红队证明改 content 后 product_hash 不变且无校验方法。
    """

    question_type: str
    question_id: str
    content: Any
    threshold: float
    verdict: str
    passed: bool
    product_hash: str

    def reference(self) -> str:
        """裁决链引用形态：只有哈希。"""
        return self.product_hash

    def verify(self) -> bool:
        """重算产物哈希，校验内容未被篡改。"""
        body = {"question_type": self.question_type,
                "question_id": self.question_id,
                "content": dict(self.content),
                "threshold": self.threshold,
                "verdict": self.verdict, "passed": self.passed}
        return digest(body) == self.product_hash


def freeze(j: Any, *, threshold: Optional[float] = None) -> FrozenJudgment:
    """把类型化判断固化为带哈希的确定性产物。

    固化内容：类型、问题 ID、判断内容、所用阈值、判定结果。
    阈值在此刻确定——之后不得热调（热调阈值是最隐蔽的临场裁决）。
    """
    if isinstance(j, Choice):
        qtype = "Choice"
        content = {"options": list(j.options), "picked": j.picked, "prob": j.prob}
        verdict = j.picked
        prob = j.prob
    elif isinstance(j, Score):
        qtype = "Score"
        content = {"value": j.value, "prob": j.prob, "unit": j.unit}
        verdict = "%.6f" % j.value
        prob = j.prob
    elif isinstance(j, Noul):
        qtype = "Noul"
        content = {"reason": j.reason, "prob": j.prob}
        verdict = "弃权"
        prob = j.prob
    else:
        raise CoreError("未知判断类型: %r" % type(j))

    if qtype not in QUESTION_TYPES:
        raise EnumViolation("问题类型非法: %r" % qtype)

    # 阈值必须真的被应用——否则「阈值按判错代价设定」是装饰性的，
    # 记录里有个 threshold 字段却不影响结论。
    if threshold is None:
        raise CoreError("threshold 必须给出（由判据插件派生，不得缺省）")
    if not 0.0 <= threshold <= 1.0:
        raise CoreError("阈值越界: %r" % threshold)
    passed = prob >= threshold
    if qtype == "Noul":
        # 明确弃权不得据此执行任何动作——红队证明 Noul 配高概率即可执行
        passed = False
        verdict = "弃权"
    elif not passed:
        verdict = "未达阈值"

    body = {"question_type": qtype, "question_id": j.question_id,
            "content": content, "threshold": threshold,
            "verdict": verdict, "passed": passed}
    return FrozenJudgment(
        question_type=qtype, question_id=j.question_id,
        content=MappingProxyType(content),
        threshold=threshold, verdict=verdict, passed=passed,
        product_hash=digest(body),
    )

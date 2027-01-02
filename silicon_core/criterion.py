# -*- coding: utf-8 -*-
"""判据插件：取代「判据不可修改」。

判据不是宪法条款，是版本化插件：
- 每个版本自带它的选择集 / 留出集 / 校准集与评分函数
- 会话钉住某个版本，就等于钉住一整套判据
- 「冻结」靠哈希可见 + 版本钉住 + 可复现，不靠不可修改
- 改进判据 = 发布新版本，不 = 分叉身份
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple

from . import CoreError, Plugin, canonical, digest

__all__ = ["EvalSet", "CriterionPlugin", "EvalCounters", "DataCriterion", "SetRef"]


@dataclass(frozen=True)
class EvalSet:
    """一个评测集合。角色由所属判据插件的登记决定，不由调用方自填。"""

    name: str
    role: str                      # 择优 / 确认 / 标定
    items: Tuple[str, ...]         # 用例 ID
    scorer: Callable[[Dict[str, Any]], float]

    @property
    def set_id(self) -> str:
        """集合身份：**由角色与用例内容决定，不含名称**。

        红队 A05：身份含名称时，留出集改名即可重置链上的确认计数。
        """
        return digest({"role": self.role, "items": sorted(self.items)})

    @property
    def content_key(self) -> str:
        """计数器键：**只由用例内容派生**，不含名称与角色。

        红队证明：键含 name 时，改名即换键，计数器归零——上限形同虚设。
        """
        return digest({"items": sorted(self.items)})

    def score(self, sample: Dict[str, Any]) -> float:
        return float(self.scorer(sample))


@dataclass
class EvalCounters:
    """留出集确认次数计数器。

    键是**留出集内容哈希**，跨版本、跨重新创世继承——
    若按天条版本或创世指纹重置，任何一次升级都会把计数归零，上限形同虚设。
    """

    limit: int
    used: Dict[str, int] = field(default_factory=dict)

    def bump(self, key: str) -> None:
        self.used[key] = self.used.get(key, 0) + 1

    def exhausted(self, key: str) -> bool:
        return self.used.get(key, 0) >= self.limit

    def carry_over(self, other: "EvalCounters") -> None:
        """跨版本／跨重新创世结转。键是内容哈希，同内容必然继承。"""
        for k, v in other.used.items():
            self.used[k] = max(self.used.get(k, 0), v)


@dataclass
class CriterionPlugin:
    """判据插件：选择集 + 留出集 + 校准集 + 评分函数。

    这是判据层的载体。v2.1 规范把判据层列为「不可经修法门修改」，
    代价是任何人改进评测集都等于分叉身份——本核心改用版本化插件解决。
    """

    name: str
    version: str
    selection: EvalSet      # 选择集：候选之间的打分、比较、晋级
    holdout: EvalSet        # 留出集：已晋级候选的一次性确认
    calibration: EvalSet    # 校准集：阈值标定
    resolution: Dict[int, Tuple[float, float]] = field(default_factory=dict)
    thresholds: Dict[str, float] = field(default_factory=dict)   # question_id -> 阈值
    counters: EvalCounters = field(default_factory=lambda: EvalCounters(limit=0))

    def __post_init__(self) -> None:
        # 记录创建时的内容指纹。Session 每步据此校验判据未被中途篡改。
        object.__setattr__(self, "_pid_at_creation", self.as_plugin().pid)
        # 槽位绑定，不是多重集：红队 A06 证明只查多重集时，对调 selection/holdout
        # 的角色即可让留出集得分进入候选比较且不计数。
        for slot, s, role in (("selection", self.selection, "择优"),
                              ("holdout", self.holdout, "确认"),
                              ("calibration", self.calibration, "标定")):
            if s.role != role:
                raise ValueError("槽位 %s 的角色必须是 %s，实得 %s" % (slot, role, s.role))
        # 不相交要比对**用例集合**，不能只比 set_id——
        # set_id 含名称与角色，两个名称不同但用例相同的集合仍会算出不同哈希，
        # 那不是真的不相交（同一批题被当成三个集合，留出集就形同虚设）。
        sets = [self.selection, self.holdout, self.calibration]
        for i in range(len(sets)):
            for j in range(i + 1, len(sets)):
                overlap = set(sets[i].items) & set(sets[j].items)
                if overlap:
                    raise ValueError(
                        "集合 %s 与 %s 的用例相交（%s），必须互不相交"
                        % (sets[i].name, sets[j].name, sorted(overlap))
                    )

    def unchanged(self) -> bool:
        """判据自创建以来是否未被篡改。

        红队证明：会话 pin 只写入一次，step_once 从不复核——
        阈值可在会话中途被改，prob=0.1 的步骤从被拒变放行。
        """
        return self.as_plugin().pid == getattr(self, "_pid_at_creation", None)

    def threshold_of(self, question_id: str) -> Optional[float]:
        """阈值查表。**派生字段的来源**——调用方不得自带阈值。

        未登记阈值的 question_id 返回 None，调用方必须显式处理（不得默认放行）。
        """
        return self.thresholds.get(question_id)

    def role_of(self, set_id: Optional[str]) -> Optional[str]:
        """集合角色查表。**派生字段的来源**——调用方不得自填。"""
        if type(set_id) is not str:      # 鸭子类型的 str 子类可伪造相等（红队 A18）
            return None
        for s in (self.selection, self.holdout, self.calibration):
            if s.set_id == set_id:
                return s.role
        return None

    def as_plugin(self, source: str = "builtin") -> Plugin:
        return Plugin(
            name=self.name, version=self.version, kind="判据",
            payload={
                "selection_id": self.selection.set_id,
                "holdout_id": self.holdout.set_id,
                "calibration_id": self.calibration.set_id,
                # 集合的角色与用例：进程外的账本服务端据此重建派生依据，
                # 不需要也不加载任何评分代码。
                "sets": {slot: {"role": s.role, "items": list(s.items),
                                "set_id": s.set_id, "content_key": s.content_key}
                         for slot, s in (("selection", self.selection),
                                         ("holdout", self.holdout),
                                         ("calibration", self.calibration))},
                "resolution": {str(k): list(v) for k, v in self.resolution.items()},
                "thresholds": dict(self.thresholds),
                "holdout_limit": self.counters.limit,
            },
            source=source,
        )

    def min_detectable(self, n_tasks: int) -> Optional[Tuple[float, float]]:
        """该任务数对应的（最小可检出提升, 功效）。表外按最严档；未标定返回 None。"""
        if not self.resolution:
            return None
        if n_tasks in self.resolution:
            return self.resolution[n_tasks]
        return max(self.resolution.values(), key=lambda v: v[0])

    def confirm_once(self, sample: Dict[str, Any]) -> Tuple[bool, str]:
        """留出集一次性确认。计数超限即判污染。键是内容哈希。"""
        key = self.holdout.content_key
        if self.counters.exhausted(key):
            return False, "留出集确认次数超限（%d），判定已污染，只能更换留出集" % self.counters.limit
        self.counters.bump(key)
        score = self.holdout.score(sample)
        return True, "确认得分 %.6f" % score


@dataclass(frozen=True)
class SetRef:
    """集合的身份引用——数据化判据用，替代带评分函数的 EvalSet。"""

    role: str
    set_id: str
    content_key: str


@dataclass
class DataCriterion:
    """只由数据构成的判据（**无评分代码**）。

    记录路径只需要 role_of / threshold_of / counters / 留出集身份——评分函数从不进入
    裁决链。因此进程外的账本服务端可以只凭签名载荷重建派生依据，
    **不需要也不加载任何评分代码**。
    """

    name: str
    version: str
    sets: Dict[str, Dict[str, Any]]          # 槽位 -> {role, items, set_id, content_key}
    thresholds: Dict[str, float]
    counters: EvalCounters
    payload: Dict[str, Any]                   # **原样保留**签名产物里的载荷，重建指纹才一致

    @classmethod
    def from_artifact(cls, artifact: Dict[str, Any]) -> "DataCriterion":
        """从已签名的会话产物重建。字段不齐即拒绝（fail-closed）。"""
        crit = artifact.get("criterion") if isinstance(artifact, dict) else None
        if not isinstance(crit, dict):
            raise CoreError("会话产物缺 criterion")
        payload = crit.get("payload")
        sets = payload.get("sets") if isinstance(payload, dict) else None
        if not isinstance(sets, dict) or set(sets) != {"selection", "holdout", "calibration"}:
            raise CoreError("判据载荷缺三个集合")
        for slot, key in (("selection", "selection_id"), ("holdout", "holdout_id"),
                          ("calibration", "calibration_id")):
            s = sets.get(slot)
            if not isinstance(s, dict) or payload.get(key) != s.get("set_id"):
                raise CoreError("判据载荷的 %s 与集合 %s 的 set_id 不一致" % (key, slot))
        thresholds = payload.get("thresholds")
        limit = payload.get("holdout_limit")
        if not isinstance(thresholds, dict) or type(limit) is not int or limit < 0:
            raise CoreError("判据载荷的阈值或确认上限非法")
        if (type(crit.get("name")) is not str or not crit.get("name")
                or type(crit.get("version")) is not str or not crit.get("version")):
            raise CoreError("判据产物缺 name / version")
        rebuilt = cls(name=crit["name"], version=crit["version"],
                      sets={k: dict(v) for k, v in sets.items()},
                      thresholds=dict(thresholds),
                      counters=EvalCounters(limit=limit),
                      payload=dict(payload))
        _validate_data_sets(rebuilt.sets, rebuilt.thresholds, rebuilt.counters.limit)
        return rebuilt

    def __post_init__(self) -> None:
        # 语义校验：本地直接构造 DataCriterion（trust=None 路径）也不得绕过三集合纪律。
        if not isinstance(self.payload, dict):
            raise CoreError("DataCriterion.payload 必须是对象")
        _validate_data_sets(self.sets, self.thresholds, self.counters.limit)
        if canonical(self.payload.get("sets")) != canonical(self.sets):
            raise CoreError("DataCriterion.sets 与签名载荷不一致")
        if canonical(self.payload.get("thresholds")) != canonical(self.thresholds):
            raise CoreError("DataCriterion.thresholds 与签名载荷不一致")
        if self.payload.get("holdout_limit") != self.counters.limit:
            raise CoreError("DataCriterion.holdout_limit 与计数器上限不一致")
        object.__setattr__(self, "_payload_at_creation", canonical(self.payload))

    def unchanged(self) -> bool:
        """载荷自建立以来未被改。"""
        return canonical(self.payload) == getattr(self, "_payload_at_creation", None)

    @property
    def holdout(self) -> SetRef:
        s = self.sets["holdout"]
        return SetRef(role=s["role"], set_id=s["set_id"], content_key=s["content_key"])

    def role_of(self, set_id):
        """集合角色查表——派生字段的来源。"""
        if type(set_id) is not str:
            return None
        for s in self.sets.values():
            if s["set_id"] == set_id:
                return s["role"]
        return None

    def threshold_of(self, question_id):
        return self.thresholds.get(question_id)

    def as_plugin(self, source: str = "data"):
        from . import Plugin
        # 载荷原样返回：重建出的插件指纹必须与签名产物一致
        return Plugin(name=self.name, version=self.version, kind="判据",
                      payload=self.payload, source=source)


_DATA_ROLES = {"selection": "择优", "holdout": "确认", "calibration": "标定"}


def _validate_data_sets(sets: Any, thresholds: Any, limit: Any) -> None:
    """三集合的语义校验：角色槽位、用例类型、内容派生身份与两两不相交。

    只查字段存在性时，签出「holdout 角色=择优」或「两集合用例相交」的畸形产物
    就能把留出集得分放回候选比较（F7）。
    """
    if not isinstance(sets, dict) or set(sets) != set(_DATA_ROLES):
        raise CoreError("判据集合必须恰好是 selection / holdout / calibration 三个槽位")
    seen: Dict[str, set] = {}
    for slot, role in _DATA_ROLES.items():
        s = sets[slot]
        if not isinstance(s, dict) or set(s) != {"role", "items", "set_id", "content_key"}:
            raise CoreError("集合 %s 的字段集非法" % slot)
        if s["role"] != role:
            raise CoreError("集合 %s 的角色必须是 %s，实得 %r" % (slot, role, s["role"]))
        items = s["items"]
        if not isinstance(items, (list, tuple)) or not all(type(x) is str for x in items):
            raise CoreError("集合 %s 的 items 必须是字符串列表" % slot)
        if s["set_id"] != digest({"role": role, "items": sorted(items)}):
            raise CoreError("集合 %s 的 set_id 与 role/items 不一致" % slot)
        if s["content_key"] != digest({"items": sorted(items)}):
            raise CoreError("集合 %s 的 content_key 与 items 不一致" % slot)
        seen[slot] = set(items)
    names = ("selection", "holdout", "calibration")
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            overlap = seen[names[i]] & seen[names[j]]
            if overlap:
                raise CoreError("集合 %s 与 %s 的用例相交（%s），必须互不相交"
                                % (names[i], names[j], sorted(overlap)))
    if not isinstance(thresholds, dict):
        raise CoreError("thresholds 必须是对象")
    for k, v in thresholds.items():
        if type(k) is not str or not k:
            raise CoreError("阈值键必须是非空字符串")
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(float(v)) or not (0.0 <= float(v) <= 1.0):
            raise CoreError("阈值 %s 必须是 [0,1] 内的有限数，实得 %r" % (k, v))
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise CoreError("确认上限必须是非负整数")

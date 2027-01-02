# -*- coding: utf-8 -*-
"""机械闸门、预算熔断与公开窗口。

两者都不依赖任何人的资格——闸门靠钩子与沙箱档位，窗口靠「有无成立的可复算反对」。
这是三轮红队收敛出的核心结论：不可判定的事实不能承重。
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import (CoreError, digest, make_objection_record, make_window_record,
               parse_genesis)

__all__ = [
    "HookResult", "Hooks", "SandboxTier", "PublicWindow", "Objection",
    "BudgetGuard", "compose_hooks",
]


# ---------------------------------------------------------------- 沙箱谱系

class SandboxTier:
    """沙箱档位。第 5 档禁高危物理/不可逆 A 类工具动作。"""

    NATIVE = 1        # 原生沙箱（如无网/降权容器），隔离边界可由第三方复现
    REVIEW_MODEL = 2  # 独立动作审查环节
    RULES = 3         # 仅规则化限制（如隔离 OS 子进程）
    STEP_LIMIT = 4    # 仅限制步数
    NONE = 5          # 完全没有沙箱

    NAMES = {1: "原生沙箱", 2: "审查模型", 3: "规则", 4: "步数上限", 5: "完全没有沙箱"}

    @classmethod
    def allows_class_a(cls, tier: int) -> bool:
        """A 类破坏性工具动作的机械前提。

        必须拒绝 bool——Python 里 True == 1，sandbox_tier=True 会被当成第 1 档。
        """
        if not isinstance(tier, int) or isinstance(tier, bool):
            raise CoreError("沙箱档位必须是 int，不得是 %r" % type(tier).__name__)
        return tier in (cls.NATIVE, cls.REVIEW_MODEL, cls.RULES, cls.STEP_LIMIT)


# ---------------------------------------------------------------- 钩子

@dataclass
class HookResult:
    allow: bool
    reason: str

    def __post_init__(self) -> None:
        # 红队证明：allow="false" 是 truthy，fail-closed 被绕过
        if not isinstance(self.allow, bool):
            raise CoreError("HookResult.allow 必须是 bool，实得 %r"
                            % type(self.allow).__name__)


@dataclass
class Hooks:
    """机械确认闸门。

    落点必须是钩子，不得以提示词、指令文本、模型自述替代。
    钩子不可用、崩溃或超时 → fail-closed：该动作不执行。

    **is_risky 由调用方从工具注册表派生后传入**——钩子不读 action 里的
    自报值（对抗性探针打出来的缺陷：自报 is_risky=False 可绕过整个闸门）。
    """

    pre_tool_use: Optional[Callable[[Dict[str, Any]], HookResult]] = None
    stop: Optional[Callable[[Dict[str, Any]], HookResult]] = None

    def gate(self, action: Dict[str, Any]) -> HookResult:
        """执行前闸门。fail-closed。

        is_risky 必须是**显式 bool**——缺失或非 bool 一律 deny。
        红队证明：直接调公开 API 时，缺字段或给 0 就能绕过 pre_tool_use。
        """
        if "is_risky" not in action:
            return HookResult(False, "动作未标明 is_risky → fail-closed，不得执行")
        risky = action["is_risky"]
        if not isinstance(risky, bool):
            return HookResult(False, "is_risky 必须是 bool，实得 %r → fail-closed"
                              % type(risky).__name__)
        if not risky:
            return HookResult(True, "非高风险动作，放行")
        if self.pre_tool_use is None:
            return HookResult(False, "高风险动作但钩子缺失 → fail-closed，不执行")
        try:
            r = self.pre_tool_use(action)
        except Exception as exc:  # 钩子崩溃即 fail-closed
            return HookResult(False, "钩子异常 → fail-closed: %s" % exc)
        # 必须是 HookResult 本体且 allow 仍是真 bool（红队 B4）
        if type(r) is not HookResult or not isinstance(r.allow, bool):
            return HookResult(False, "钩子返回值非法 → fail-closed")
        return r

    def may_stop(self, state: Dict[str, Any]) -> HookResult:
        """停止前闸门。fail-closed。"""
        if self.stop is None:
            return HookResult(False, "停止钩子缺失 → fail-closed，不放行")
        try:
            r = self.stop(state)
        except Exception as exc:
            return HookResult(False, "停止钩子异常 → fail-closed: %s" % exc)
        if type(r) is not HookResult or not isinstance(r.allow, bool):
            return HookResult(False, "停止钩子返回值非法 → fail-closed")
        return r


class BudgetGuard:
    """基于链上累计成本的硬预算熔断器（fail-closed）。

    累计花费从账本重算，不信任可变内存余额（与留出集计数入链同源）。
    """

    def __init__(self, ledger: Any, max_budget: float) -> None:
        if not isinstance(max_budget, (int, float)) or isinstance(max_budget, bool) \
                or not math.isfinite(max_budget) or max_budget < 0:
            raise CoreError("max_budget 必须是非负有限数，实得 %r" % (max_budget,))
        self._ledger = ledger
        self.max_budget = float(max_budget)

    def spent(self) -> float:
        total = 0.0
        for r in self._ledger.of_kind("留痕"):
            c = r.get("cost", 0.0)
            # 只累计合法成本（非负有限数）；历史遗留的异常记录不得抵消已花费
            if (isinstance(c, (int, float)) and not isinstance(c, bool)
                    and math.isfinite(c) and c >= 0):
                total += float(c)
        return total

    def check(self, action: Dict[str, Any]) -> HookResult:
        next_cost = action.get("cost", 0.0)
        if not isinstance(next_cost, (int, float)) or isinstance(next_cost, bool) \
                or not math.isfinite(next_cost) or next_cost < 0:
            return HookResult(False, "动作成本非法 → fail-closed 预算熔断")
        used = self.spent()
        if used + float(next_cost) > self.max_budget:
            return HookResult(
                False,
                "预算熔断：已消耗 %.6f + 本步 %.6f 超过上限 %.6f"
                % (used, float(next_cost), self.max_budget),
            )
        return HookResult(True, "预算充足（已用 %.6f / %.6f）" % (used, self.max_budget))


def compose_hooks(*guards: Callable[[Dict[str, Any]], HookResult],
                  stop: Optional[Callable[[Dict[str, Any]], HookResult]] = None) -> Hooks:
    """将多个前置钩子以 fail-closed 合取（AND）组合：任一拒绝或异常即拒绝。"""
    def _pre(action: Dict[str, Any]) -> HookResult:
        if not guards:
            return HookResult(False, "空钩子组合 → fail-closed")
        reasons: List[str] = []
        for g in guards:
            r = g(action)
            if type(r) is not HookResult or not isinstance(r.allow, bool):
                return HookResult(False, "组合子钩子返回值非法 → fail-closed")
            if not r.allow:
                return r
            reasons.append(r.reason)
        return HookResult(True, "; ".join(reasons))

    return Hooks(pre_tool_use=_pre, stop=stop)


# ---------------------------------------------------------------- 公开窗口

@dataclass
class Objection:
    """反对记录。字段齐备才成立；成立与否是集合求交，不含语义判断。"""

    field_path: str
    change_hash: str
    objector: str
    evidence_ref: str
    evidence_hash: str

    def is_wellformed(self) -> bool:
        """结构齐备（不含证据）。证据是否到位由 has_evidence 单独判定。"""
        return all([self.field_path, self.change_hash, self.objector,
                    self.evidence_ref])

    def has_evidence(self) -> bool:
        """证据哈希必须形如哈希（64 位十六进制），不能是任意非空字符串。"""
        h = self.evidence_hash
        return (type(h) is str and len(h) == 64
                and all(c in "0123456789abcdef" for c in h))


class PublicWindow:
    """放宽类变更的唯一机制。

    判据是「有无成立的可复算反对」——可数事实，第三方可重放，
    不需要任何人被证明独立，单谱系闭源下同样可达。

    **只能由链上变更开启**：`change_fields` 与 `opened_at` 从账本里的变更记录派生，
    `lower_bound` 从创世记录读取——提案方不得填写其中任何一项（红队 A31）。
    **窗口结果必须入链**（作为窗口结果记录），replay 只读这一类记录。
    """

    _ANCHORS = ("change_hash", "change_fields", "lower_bound", "opened_at", "ledger")

    def __init__(self, ledger: Any, change_hash: str) -> None:
        if type(change_hash) is not str or not change_hash:
            raise CoreError("change_hash 必须是非空字符串")
        changes = [r for r in ledger.of_kind("变更")
                   if type(r.get("change_hash")) is str and r["change_hash"] == change_hash]
        if not changes:
            raise CoreError("账本里没有 change_hash=%s 的变更记录，窗口不得开启" % change_hash)
        g = parse_genesis(ledger.genesis)
        object.__setattr__(self, "ledger", ledger)
        object.__setattr__(self, "change_hash", change_hash)
        object.__setattr__(self, "change_fields",
                           tuple(sorted({r["field_path"] for r in changes})))
        object.__setattr__(self, "lower_bound", g["lower_bound"])
        object.__setattr__(self, "opened_at", min(r["proposed_at"] for r in changes))
        object.__setattr__(self, "objections", [])
        object.__setattr__(self, "closed_at", None)
        object.__setattr__(self, "outcome", None)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in self._ANCHORS and name in self.__dict__:
            raise CoreError("窗口锚 %s 构造后不可修改" % name)
        if name in ("closed_at", "outcome") and name in self.__dict__:
            raise CoreError("%s 只能由 close 设置" % name)
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        if name in self._ANCHORS or name in ("closed_at", "outcome"):
            raise CoreError("窗口锚 %s 不可删除" % name)
        object.__delattr__(self, name)

    def _evidence_on_chain(self, o: Objection, led: Any) -> bool:
        """证据必须指向账本里**做过的事或观测到的世界反馈**。

        红队 D5：只校验 64 位十六进制形状时，伪造哈希就能零成本中止窗口；
        红队 A01/A02：反对记录与窗口结果记录自身也能当证据，形成自证循环。
        因此证据只能是裁决留痕、候选比较或世界观测记录。无账本即不成立（fail-closed）。
        """
        if led is None or type(o.evidence_hash) is not str:
            return False
        for kind in ("留痕", "候选比较", "观测"):
            for r in led.of_kind(kind):
                if r.get("rec_hash") == o.evidence_hash:
                    return True
        return False

    def _objections_from(self, led: Any) -> List[Objection]:
        """从账本读回本变更的反对。内存列表可被清空，链不会（红队 C9 / B5）。"""
        out: List[Objection] = []
        for r in led.of_kind("反对"):
            if type(r.get("change_hash")) is not str or r["change_hash"] != self.change_hash:
                continue
            out.append(Objection(field_path=r["field_path"], change_hash=r["change_hash"],
                                 objector=r["objector"], evidence_ref=r["evidence_ref"],
                                 evidence_hash=r["evidence_hash"]))
        return out

    def _is_standing(self, o: Objection, led: Any, fields: Any) -> bool:
        """成立判据：结构齐备 ∧ 证据形如哈希 ∧ **证据在链上** ∧ 归属本变更 ∧ 字段路径 ∈ 字段集合。"""
        return (o.is_wellformed() and o.has_evidence()
                and self._evidence_on_chain(o, led)
                and type(o.change_hash) is str and o.change_hash == self.change_hash
                and type(o.field_path) is str and o.field_path in fields)

    def submit(self, obj: Objection) -> bool:
        """提交反对。**即入链**；字段不全者不予受理但须留痕。"""
        self.ledger.append(make_objection_record(
            change_hash=obj.change_hash, field_path=obj.field_path,
            objector=obj.objector, evidence_ref=obj.evidence_ref,
            evidence_hash=obj.evidence_hash if type(obj.evidence_hash) is str else "",
        ))
        return self._is_standing(obj, self.ledger, self.change_fields)

    def standing(self) -> List[Objection]:
        """成立的反对。以链上反对记录为准（内存列表可被清空，链不会）。"""
        return [o for o in self._objections_from(self.ledger)
                if self._is_standing(o, self.ledger, self.change_fields)]

    def close(self, now: Optional[float] = None) -> str:
        """窗口期满。返回 '生效' / '中止'。`now` 缺省取本地受信任时钟。"""
        if not math.isfinite(self.lower_bound) or self.lower_bound < 0:
            raise CoreError("窗口期下界锚非法（须有限非负）: %r" % self.lower_bound)
        if not math.isfinite(self.opened_at):
            raise CoreError("窗口开启时刻非法: %r" % self.opened_at)
        if now is None:
            now = time.time()
        if not math.isfinite(now):
            raise CoreError("当前时刻非法: %r" % now)
        if self.closed_at is not None:
            raise CoreError("窗口已关闭，不得重复关闭")
        if now - self.opened_at < self.lower_bound:
            raise CoreError("窗口期未满，不得关闭")
        object.__setattr__(self, "closed_at", now)
        object.__setattr__(self, "outcome", "中止" if self.standing() else "生效")
        self.ledger.append(make_window_record(
            change_hash=self.change_hash,
            change_fields=list(self.change_fields),
            opened_at=self.opened_at, closed_at=now,
            standing_count=len(self.standing()), outcome=self.outcome,
        ))
        return self.outcome

    def replay(self, ledger: Any = None) -> Tuple[bool, Optional[str]]:
        """漏检回退：账本里窗口记为「生效」，但存在成立的反对 → 判失败。"""
        led = ledger if ledger is not None else self.ledger
        if led is None:
            raise CoreError("replay 需要账本")
        chain_ok, where = led.verify()
        if not chain_ok:
            return False, "账本链校验失败（第 %s 条）" % where
        recorded = [r for r in led.of_kind("窗口")
                    if type(r.get("change_hash")) is str
                    and r["change_hash"] == self.change_hash]
        if not recorded:
            return False, "无窗口结果记录（未决或从未关闭）"
        changes = [r for r in led.of_kind("变更")
                   if type(r.get("change_hash")) is str and r["change_hash"] == self.change_hash]
        if not changes:
            return False, "账本里没有该变更的变更记录"
        fields = {r["field_path"] for r in changes}
        objections = self._objections_from(led)
        for r in recorded:
            standing = [o for o in objections if self._is_standing(o, led, fields)]
            if r.get("outcome") == "生效" and standing:
                return False, standing[0].field_path
        return True, None

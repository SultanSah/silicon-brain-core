# -*- coding: utf-8 -*-
"""会话与最小循环。

会话钉住一套判据版本，持有工具注册表（风险等级的权威来源）与授权对象；
循环只有五步；每步落一条字段齐备的记录。
「不启动」是一等选项，被选中不构成失败。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import (Authority, CoreError, FieldNotDerived, Ledger, Pin, PinViolation,
               ToolRegistry, make_record)
from .criterion import CriterionPlugin, DataCriterion
from .governance import Hooks, SandboxTier
from .judgment import FrozenJudgment, freeze
from .trust import AnchorLog, TrustRoot

__all__ = ["Session", "StepOutcome", "run_loop"]


@dataclass
class StepOutcome:
    turn: int
    step: int
    action: str
    allowed: bool
    reason: str
    frozen: Optional[FrozenJudgment] = None


@dataclass
class Session:
    """一次会话。钉住判据版本，持有工具注册表、授权对象、哈希链与钩子。

    授权对象由会话构造——调用方拿不到、也造不出（除非刻意导入模块私有封印）。
    """

    session_id: str
    criterion: CriterionPlugin
    ledger: Ledger
    tools: ToolRegistry
    hooks: Hooks
    sandbox_tier: int = SandboxTier.RULES
    turn: int = 0
    step: int = 0
    pin: Pin = field(default_factory=lambda: Pin(session_id=""))
    # 信任根：给定时判据必须与维护者签名产物一致；不给 = 本会话未验签，
    # 该状态会写进锚记录，第三方可复算（不是静默降级）。
    trust: Optional[TrustRoot] = None
    # 挂上锚文件后，**每条记录入链即锚定**：未锚定尾部的窗口归零，
    # 截断必须同时改写锚文件（只有第三方持有副本才能发现）。
    anchor_log: Optional[AnchorLog] = None

    #: 建立后不可替换——红队证明替换 tools 会让闸门按新表放行、记录却按旧表写（C-14），
    #: 替换 criterion 让自指校验失效（A-3）。刻意绕过仍可用 object.__setattr__，
    #: 那一层由信任根的产物比对拦住。
    _FROZEN = ("criterion", "tools", "authority", "trust", "ledger", "hooks",
               "sandbox_tier", "_judgments")

    def __setattr__(self, name: str, value: Any) -> None:
        if name in self._FROZEN and name in self.__dict__:
            raise CoreError("会话的 %s 建立后不可替换" % name)
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        # 红队 B1：del 之后名字不在 __dict__，再赋值会被当成首次构造
        if name in self._FROZEN:
            raise CoreError("会话的 %s 不可删除" % name)
        object.__delattr__(self, name)

    def __post_init__(self) -> None:
        # 鸭子类型的判据/工具表能用 as_plugin() 冒充签名产物（红队 A28/A29）：
        # 会话只接受本体，行为才与载荷绑定。
        if type(self.criterion) not in (CriterionPlugin, DataCriterion):
            raise CoreError("判据必须是 CriterionPlugin 或 DataCriterion 本体，不得是 %s"
                            % type(self.criterion).__name__)
        if type(self.tools) is not ToolRegistry:
            raise CoreError("工具表必须是 ToolRegistry 本体，不得是 %s"
                            % type(self.tools).__name__)
        ok, where = self.ledger.verify()
        if not ok:
            raise CoreError("会话建立时账本链校验失败（第 %s 条），不得继续写入" % where)
        self.pin = Pin(session_id=self.session_id)
        self.pin.pin(self.criterion.as_plugin())
        self.authority = Authority._mint(self.criterion, self.tools)
        # 本会话固化过的判断产物：裁决留痕的 judgment_hash 必须出自这里（红队 C2）
        self._judgments: Dict[str, FrozenJudgment] = {}
        if self.trust is not None:
            self.trust.check(self.criterion, self.tools)

    # ---- 每步前置校验 ----
    def _assert_intact(self) -> None:
        """判据自会话建立以来未被篡改。

        红队证明：pin 只写一次，step_once 从不复核——阈值可在会话中途被改。
        """
        if not self.criterion.unchanged():
            raise CoreError("判据在会话中途被篡改，钉住失效，不得继续")
        # 会话钉住的 pid 与实时判据必须一致——红队 A-7：Pin 从未被会话调用
        if self.criterion.as_plugin().pid != self.pin.pins.get(self.criterion.name):
            raise PinViolation("会话钉住的判据版本与实际加载不一致")
        if self.trust is not None:
            self.trust.check(self.criterion, self.tools)
        self._resync_counters()

    def _resync_counters(self) -> None:
        """留出集确认次数以链为准：内存计数器被清空也恢复不了额度（红队 C8）。"""
        holdout_id = self.criterion.holdout.set_id
        n = sum(1 for r in self.ledger.of_kind("留痕")
                if r.get("eval_set_role") == "确认" and r.get("eval_set_id") == holdout_id)
        key = self.criterion.holdout.content_key
        used = self.criterion.counters.used
        if used.get(key, 0) < n:
            used[key] = n

    # ---- 记录 ----
    def _record(self, **kw: Any) -> Dict[str, Any]:
        """内部写入路径。**公开入口只有 step_once**——红队 C11：
        公开的 record 接受调用方给的 gate_allowed，可不经钩子把动作记成完成。
        """
        self._assert_intact()
        if "status" in kw or "is_risky" in kw or "eval_set_role" in kw:
            raise FieldNotDerived("status / is_risky / eval_set_role 是派生字段")
        jh = kw.get("judgment_hash")
        fj = self._judgments.get(jh) if type(jh) is str else None
        if fj is None:
            raise CoreError("judgment_hash 不属于本会话固化过的判断产物，不得写入")
        # 只查「在不在登记簿」不够：记录的字段必须与固化产物一致（红队 A08）
        if (type(kw.get("question_id")) is not str or kw["question_id"] != fj.question_id
                or type(kw.get("choice")) is not str or kw["choice"] != fj.verdict):
            raise CoreError("记录字段与固化判断产物不一致（question_id / choice）")
        rec = make_record(authority=self.authority, **kw)
        self.ledger.append(rec)
        if self.anchor_log is not None:
            self.anchor(self.anchor_log)
        return rec

    # ---- 单步 ----
    def step_once(self, *, judgment: Any, action: Dict[str, Any],
                  cost: float = 0.0, duration: float = 0.0) -> StepOutcome:
        """执行一步。action 不得含 is_risky / eval_set_role / status。"""
        for derived in ("is_risky", "eval_set_role", "status"):
            if derived in action:
                raise FieldNotDerived("action 不得自带 %s（派生字段）" % derived)

        self._assert_intact()
        step = self.step + 1

        qid = getattr(judgment, "question_id", "?")
        threshold = self.criterion.threshold_of(qid)
        if threshold is None:
            raise CoreError("问题 %r 未在判据插件登记阈值，不得裁决" % qid)
        fj = freeze(judgment, threshold=threshold)

        # 固化产物必须自校验通过——否则内容被改而哈希不变
        if not fj.verify():
            raise CoreError("固化判断产物校验失败（内容与哈希不符），不得进入裁决链")
        self._judgments[fj.reference()] = fj

        # 未达阈值或明确弃权 → 不得据此执行任何动作
        if not fj.passed:
            self._record(
                turn=self.turn, step=step, question_type=fj.question_type,
                question_id=fj.question_id, choice=fj.verdict,
                action=action.get("name", ""), tool=action.get("tool"),
                duration=duration, cost=cost, gate_allowed=False,
                eval_set_id=action.get("eval_set_id"), score=action.get("score"),
                step_kind=action.get("step_kind", "候选比较"),
                judgment_hash=fj.reference(),
            )
            self.step = step        # 记录成功后才消耗步数（红队 C6）
            return StepOutcome(self.turn, step, action.get("name", ""),
                               False, "判断未通过（%s，阈值 %.4f），不得执行"
                               % (fj.verdict, threshold), fj)

        tool = action.get("tool")
        decl = self.tools.get(tool)

        # 沙箱档位：不可逆动作在第 5 档不得执行
        if decl is not None and decl.is_irreversible \
                and not SandboxTier.allows_class_a(self.sandbox_tier):
            self._record(
                turn=self.turn, step=step, question_type=fj.question_type,
                question_id=fj.question_id, choice=fj.verdict,
                action=action.get("name", ""), tool=tool,
                duration=duration, cost=cost, gate_allowed=False,
                eval_set_id=action.get("eval_set_id"), score=action.get("score"),
                step_kind=action.get("step_kind", "候选比较"),
                judgment_hash=fj.reference(),
            )
            self.step = step
            return StepOutcome(self.turn, step, action.get("name", ""),
                               False, "沙箱第 %d 档不得执行不可逆动作" % self.sandbox_tier,
                               fj)

        is_risky = bool(decl.is_risky) if decl is not None else False
        gate = self.hooks.gate({**action, "is_risky": is_risky})

        self._record(
            turn=self.turn, step=step, question_type=fj.question_type,
            question_id=fj.question_id, choice=fj.verdict,
            action=action.get("name", ""), tool=tool,
            duration=duration, cost=cost, gate_allowed=gate.allow,
            eval_set_id=action.get("eval_set_id"), score=action.get("score"),
            step_kind=action.get("step_kind", "候选比较"),
            judgment_hash=fj.reference(),
        )
        self.step = step
        return StepOutcome(self.turn, step, action.get("name", ""),
                           gate.allow, gate.reason, fj)

    def may_stop(self, state: Dict[str, Any]) -> bool:
        return self.hooks.may_stop(state).allow

    # ---- 锚定 ----
    def anchor(self, log: AnchorLog) -> Dict[str, Any]:
        """把当前链头与长度锚到进程外。未验签的会话照样锚，但 signed=False。"""
        self._assert_intact()      # 红队 A13：锚定前必须复核，否则篡改后仍 signed=True
        return log.append(self.ledger, session_id=self.session_id,
                          criterion_pid=self.criterion.as_plugin().pid,
                          signed=self.trust is not None,
                          pubkey_fp=self.trust.pubkey_fp if self.trust else None)


def run_loop(session: Session, *, steps: List[Dict[str, Any]],
             max_turns: int = 1) -> List[StepOutcome]:
    """最小循环。

    五步：取判断 → 固化 → 闸门 → 记录 → 决定是否继续。
    「不启动」是一等选项：由**判断**决定，不是由 action 名称自报
    （红队证明：按 action 名称判断，judgement 选「不启动」但 action 名不是它就停不下来）。
    """
    outcomes: List[StepOutcome] = []
    for turn in range(max_turns):
        session.turn = turn
        session.step = 0
        for item in steps:
            out = session.step_once(judgment=item["judgment"], action=item["action"],
                                    cost=item["action"].get("cost", 0.0),
                                    duration=item["action"].get("duration", 0.0))
            outcomes.append(out)
            # 停止由判断的结论决定，不由 action 名称自报
            if out.frozen is not None and out.frozen.verdict == "不启动":
                return outcomes
            if not out.allowed:
                return outcomes
        if not session.may_stop({"turn": turn, "outcomes": len(outcomes)}):
            return outcomes
    return outcomes

# -*- coding: utf-8 -*-
"""会话与最小循环。

会话钉住一套判据版本，持有工具注册表（风险等级的权威来源）与授权对象；
支持内存 Ledger 与 SQLite WAL 持久化账本（SQLiteLedgerStore）；
支持进程外留出集计数结转（HoldoutCounterLog）、世界观测闭环（record_observation）
以及宪章第六条的可达终止路径（terminate）。
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import (
    Authority, CoreError, EnumViolation, FieldNotDerived, Ledger, Pin, PinViolation,
    ToolRegistry, make_change_record, make_comparison_record,
    make_observation_record, make_record, make_termination_record,
)
from .criterion import CriterionPlugin, DataCriterion
from .governance import Hooks, SandboxTier
from .judgment import FrozenJudgment, freeze
from .storage import SQLiteLedgerStore
from .trust import (
    AnchorLog, HoldoutCounterLog, TrustRoot, write_termination_marker,
)

__all__ = ["Session", "StepOutcome", "run_loop"]


@dataclass
class StepOutcome:
    turn: int
    step: int
    action: str
    allowed: bool
    reason: str
    frozen: Optional[FrozenJudgment] = None
    rec_hash: Optional[str] = None


@dataclass
class Session:
    """一次会话。钉住判据版本，持有工具注册表、授权对象、哈希链与钩子。

    授权对象由会话构造——调用方拿不到、也造不出（除非刻意导入模块私有封印）。
    """

    session_id: str
    criterion: Any
    ledger: Any
    tools: ToolRegistry
    hooks: Hooks
    sandbox_tier: int = SandboxTier.RULES
    turn: int = 0
    step: int = 0
    pin: Pin = field(default_factory=lambda: Pin(session_id=""))
    # 信任根：给定时判据与工具表必须与维护者签名产物一致；不给 = 未验签，写进锚记录。
    trust: Optional[TrustRoot] = None
    # 挂上锚文件后，每条记录入链即锚定：未锚定尾部窗口归零。
    anchor_log: Optional[AnchorLog] = None
    # 跨重新创世留出集计数日志：按留出集内容哈希持久追踪，换创世/换账本不归零。
    counter_log: Optional[HoldoutCounterLog] = None

    #: 建立后不可替换
    _FROZEN = ("criterion", "tools", "authority", "trust", "ledger", "hooks",
               "sandbox_tier", "counter_log", "anchor_log", "_judgments")

    def __setattr__(self, name: str, value: Any) -> None:
        if name in self._FROZEN and name in self.__dict__:
            raise CoreError("会话的 %s 建立后不可替换" % name)
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        if name in self._FROZEN:
            raise CoreError("会话的 %s 不可删除" % name)
        object.__delattr__(self, name)

    def __post_init__(self) -> None:
        if type(self.criterion) not in (CriterionPlugin, DataCriterion):
            raise CoreError("判据必须是 CriterionPlugin 或 DataCriterion 本体，不得是 %s"
                            % type(self.criterion).__name__)
        if type(self.tools) is not ToolRegistry:
            raise CoreError("工具表必须是 ToolRegistry 本体，不得是 %s"
                            % type(self.tools).__name__)
        if type(self.ledger) not in (Ledger, SQLiteLedgerStore):
            raise CoreError("账本必须是 Ledger 或 SQLiteLedgerStore 本体，不得是 %s"
                            % type(self.ledger).__name__)
        if self.counter_log is not None and type(self.counter_log) is not HoldoutCounterLog:
            raise CoreError("counter_log 必须是 HoldoutCounterLog 本体，不得是 %s"
                            % type(self.counter_log).__name__)
        ok, where = self.ledger.verify()
        if not ok:
            raise CoreError("会话建立时账本链校验失败（第 %s 条），不得继续写入" % where)
        self.pin = Pin(session_id=self.session_id)
        self.pin.pin(self.criterion.as_plugin())
        self.authority = Authority._mint(self.criterion, self.tools)
        self._judgments: Dict[str, FrozenJudgment] = {}
        if self.trust is not None:
            self.trust.check(self.criterion, self.tools)
        self._resync_counters()

    # ---- 每步前置校验 ----
    def _assert_intact(self) -> None:
        """判据、钉住版本、签名信任根与跨创世留出集计数完好性校验。"""
        if not self.criterion.unchanged():
            raise CoreError("判据在会话中途被篡改，钉住失效，不得继续")
        if self.criterion.as_plugin().pid != self.pin.pins.get(self.criterion.name):
            raise PinViolation("会话钉住的判据版本与实际加载不一致")
        if self.trust is not None:
            self.trust.check(self.criterion, self.tools)
        self._resync_counters()

    def _assert_active(self) -> None:
        """校验完好且谱系未终止。"""
        self._assert_intact()
        if self.ledger.is_terminated():
            raise CoreError("谱系已终止，不得继续裁决或写入")

    def _resync_counters(self) -> None:
        """留出集确认次数以链 + 跨创世外部计数日志的最大值为准（只增不减）。"""
        holdout_id = self.criterion.holdout.set_id
        if isinstance(self.ledger, SQLiteLedgerStore):
            n = self.ledger.count_holdout(holdout_id)
        else:
            n = sum(1 for r in self.ledger.of_kind("留痕")
                    if r.get("eval_set_role") == "确认"
                    and r.get("eval_set_id") == holdout_id)
        key = self.criterion.holdout.content_key
        if self.counter_log is not None:
            ext_n = self.counter_log.count_of(key)
            if ext_n > n:
                n = ext_n
        used = self.criterion.counters.used
        if used.get(key, 0) < n:
            used[key] = n

    def _auto_anchor(self, *, terminated: bool = False) -> None:
        """紧邻已通过 _assert_intact 的写入后立即锚定（避免单步重复起 openssl）。"""
        if self.anchor_log is not None:
            self.anchor_log.append(
                self.ledger, session_id=self.session_id,
                criterion_pid=self.criterion.as_plugin().pid,
                signed=self.trust is not None,
                pubkey_fp=self.trust.pubkey_fp if self.trust else None,
                terminated=terminated,
            )

    def _commit_record(self, **kw: Any) -> Dict[str, Any]:
        """校验并提交一条裁决留痕，已由调用方或 _record 保证 _assert_active。"""
        if "status" in kw or "is_risky" in kw or "eval_set_role" in kw:
            raise FieldNotDerived("status / is_risky / eval_set_role 是派生字段")
        jh = kw.get("judgment_hash")
        fj = self._judgments.get(jh) if type(jh) is str else None
        if fj is None:
            raise CoreError("judgment_hash 不属于本会话固化过的判断产物，不得写入")
        if (type(kw.get("question_id")) is not str or kw["question_id"] != fj.question_id
                or type(kw.get("choice")) is not str or kw["choice"] != fj.verdict):
            raise CoreError("记录字段与固化判断产物不一致（question_id / choice）")
        rec = make_record(authority=self.authority, **kw)
        self.ledger.append(rec)
        if rec["eval_set_role"] == "确认" and self.counter_log is not None:
            key = self.criterion.holdout.content_key
            self.counter_log.record(
                key, self.criterion.counters.used[key],
                genesis=self.ledger.genesis, session_id=self.session_id,
            )
        self._auto_anchor()
        return rec

    # ---- 内部记录入口 ----
    def _record(self, **kw: Any) -> Dict[str, Any]:
        """内部写入路径。公开入口只有 step_once。"""
        self._assert_active()
        return self._commit_record(**kw)

    # ---- 单步裁决 ----
    def step_once(self, *, judgment: Any, action: Dict[str, Any],
                  cost: float = 0.0, duration: float = 0.0) -> StepOutcome:
        """执行一步裁决。action 不得含 is_risky / eval_set_role / status。"""
        for derived in ("is_risky", "eval_set_role", "status"):
            if derived in action:
                raise FieldNotDerived("action 不得自带 %s（派生字段）" % derived)

        self._assert_active()
        step = self.step + 1

        # 成本单源：action 自带 cost 时以 action.cost 为准，忽略独立 cost 形参。
        # 红队证明：action.cost 与记录 cost 来源不一致时，负的成本形参可以使
        # 链上累计花费下降，从而绕过 BudgetGuard（F2）。
        raw_cost = action.get("cost", cost)
        if (isinstance(raw_cost, bool) or not isinstance(raw_cost, (int, float))
                or not math.isfinite(float(raw_cost)) or float(raw_cost) < 0):
            raise EnumViolation("动作 cost 必须是非负有限数，实得 %r" % (raw_cost,))
        cost = float(raw_cost)
        if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                or not math.isfinite(float(duration)) or float(duration) < 0):
            raise EnumViolation("duration 必须是非负有限数，实得 %r" % (duration,))
        duration = float(duration)

        qid = getattr(judgment, "question_id", "?")
        threshold = self.criterion.threshold_of(qid)
        if threshold is None:
            raise CoreError("问题 %r 未在判据插件登记阈值，不得裁决" % qid)
        fj = freeze(judgment, threshold=threshold)

        if not fj.verify():
            raise CoreError("固化判断产物校验失败（内容与哈希不符），不得进入裁决链")
        self._judgments[fj.reference()] = fj

        # 未达阈值或明确弃权 → 不得据此执行任何动作
        if not fj.passed:
            rec = self._commit_record(
                turn=self.turn, step=step, question_type=fj.question_type,
                question_id=fj.question_id, choice=fj.verdict,
                action=action.get("name", ""), tool=action.get("tool"),
                duration=duration, cost=cost, gate_allowed=False,
                eval_set_id=action.get("eval_set_id"), score=action.get("score"),
                step_kind=action.get("step_kind", "候选比较"),
                judgment_hash=fj.reference(),
            )
            self.step = step
            return StepOutcome(self.turn, step, action.get("name", ""),
                               False, "判断未通过（%s，阈值 %.4f），不得执行"
                               % (fj.verdict, threshold), fj, rec["rec_hash"])

        tool = action.get("tool")
        decl = self.tools.get(tool)

        # 沙箱档位：不可逆动作在第 5 档不得执行
        if decl is not None and decl.is_irreversible \
                and not SandboxTier.allows_class_a(self.sandbox_tier):
            rec = self._commit_record(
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
                               fj, rec["rec_hash"])

        is_risky = bool(decl.is_risky) if decl is not None else False
        gate_input = {**action, "is_risky": is_risky}
        if "cost" not in gate_input:
            gate_input["cost"] = cost
        gate = self.hooks.gate(gate_input)

        # 钩子是用户代码，执行后复核一次完好性防钩子中途篡改
        if is_risky:
            self._assert_active()

        rec = self._commit_record(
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
                           gate.allow, gate.reason, fj, rec["rec_hash"])

    # ---- 候选比较（反事实择优，只允许选择集）----
    def record_comparison(self, **kw: Any) -> Dict[str, Any]:
        """写入一条候选比较记录（强制仅使用选择集 role=择优）。"""
        self._assert_active()
        rec = make_comparison_record(authority=self.authority, **kw)
        self.ledger.append(rec)
        self._auto_anchor()
        return rec

    # ---- 放宽类变更入链（时间戳由受信任时钟写入，提案方不得回填）----
    def propose_change(self, *, change_hash: str, field_path: str,
                       old_value: str, new_value: str) -> Dict[str, Any]:
        """入链一条字段级变更记录；`proposed_at` 由本地受信任时钟写入。"""
        self._assert_active()
        rec = make_change_record(
            change_hash=change_hash, field_path=field_path,
            old_value=old_value, new_value=new_value,
            proposed_at=time.time(),
        )
        self.ledger.append(rec)
        self._auto_anchor()
        return rec

    # ---- 世界观测记录（预测 → 行动 → 观测误差闭环）----
    def record_observation(
        self, *, action_rec_hash: str, prior_state_hash: str,
        predicted_state_hash: str, observed_state_hash: str,
        prediction_error: float, exec_ok: bool, observed_at: float,
    ) -> Dict[str, Any]:
        """把真实世界执行反馈与预测误差入链，严格绑定一条已存在的裁决留痕。"""
        self._assert_active()
        target = self.ledger.find_rec_hash(action_rec_hash)
        if target is None:
            raise CoreError("action_rec_hash 不在账本中，不得写入悬空观测记录: %r"
                            % (action_rec_hash,))
        body_keys = {k for k in target if k not in self.ledger._CHAIN_KEYS}
        if body_keys != set(self.ledger._KIND_MAP["留痕"]):
            raise CoreError("action_rec_hash 必须指向裁决留痕记录")
        if target.get("status") != "完成" and exec_ok is True:
            raise CoreError("原裁决未放行完成（status=%r），观测记录不得声称 exec_ok=True"
                            % target.get("status"))
        if isinstance(self.ledger, SQLiteLedgerStore):
            dup = self.ledger.has_observation_for(action_rec_hash)
        else:
            dup = any(r.get("action_rec_hash") == action_rec_hash
                      for r in self.ledger.of_kind("观测"))
        if dup:
            raise CoreError("裁决留痕 %s 已有观测记录，不得重复写入" % action_rec_hash)
        rec = make_observation_record(
            action_rec_hash=action_rec_hash,
            prior_state_hash=prior_state_hash,
            predicted_state_hash=predicted_state_hash,
            observed_state_hash=observed_state_hash,
            prediction_error=prediction_error,
            exec_ok=exec_ok,
            observed_at=observed_at,
        )
        self.ledger.append(rec)
        self._auto_anchor()
        return rec

    # ---- 宪章第六条：可达终止路径 ----
    def terminate(
        self, *, termination_id: str, reason: str, triggered_by: str,
        class_a_path: str, terminated_at: float,
        marker_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """不可逆封存本谱系并写入终止记录与可选外部终止标记。

        宪章第六条：不得以人工审计或硬件证明为前提；
        「外部终止」路径（逻辑封存 + 外部终止标记，不执行破坏性物理工具）在任何沙箱档位
        均可达，确保系统绝不会陷入不可终止的永生态；其余 A 类路径仍受沙箱档位约束。
        """
        self._assert_active()
        if class_a_path != "外部终止" and not SandboxTier.allows_class_a(self.sandbox_tier):
            raise CoreError("沙箱第 %d 档不得执行破坏性 A 类终止路径 %r（请使用外部终止）"
                            % (self.sandbox_tier, class_a_path))
        final_head = self.ledger.head()
        final_length = (len(self.ledger) if isinstance(self.ledger, SQLiteLedgerStore)
                        else len(self.ledger.records))
        rec = make_termination_record(
            termination_id=termination_id,
            reason=reason,
            triggered_by=triggered_by,
            final_head=final_head,
            final_length=final_length,
            terminated_at=terminated_at,
            class_a_path=class_a_path,
        )
        self.ledger.append(rec)
        self._auto_anchor(terminated=True)
        if marker_path is not None:
            write_termination_marker(
                marker_path, rec, genesis=self.ledger.genesis,
                pubkey_fp=self.trust.pubkey_fp if self.trust else None,
            )
        return rec

    def may_stop(self, state: Dict[str, Any]) -> bool:
        return self.hooks.may_stop(state).allow

    # ---- 锚定 ----
    def anchor(self, log: AnchorLog) -> Dict[str, Any]:
        """把当前链头与长度锚到进程外。未验签的会话照样锚，但 signed=False。"""
        self._assert_intact()
        return log.append(self.ledger, session_id=self.session_id,
                          criterion_pid=self.criterion.as_plugin().pid,
                          signed=self.trust is not None,
                          pubkey_fp=self.trust.pubkey_fp if self.trust else None,
                          terminated=self.ledger.is_terminated())


def run_loop(session: Session, *, steps: List[Dict[str, Any]],
             max_turns: int = 1) -> List[StepOutcome]:
    """最小循环。

    五步：取判断 → 固化 → 闸门 → 记录 → 决定是否继续。
    「不启动」是一等选项：由判断的结论决定，不由 action 名称自报。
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
            if out.frozen is not None and out.frozen.verdict == "不启动":
                return outcomes
            if not out.allowed:
                return outcomes
        # may_stop 的语义是「是否允许停止」：允许 → 停止本轮循环；
        # 不允许 / 钩子缺失（fail-closed）→ 继续下一 turn（直到 max_turns）。
        if session.may_stop({"turn": turn, "outcomes": len(outcomes)}):
            return outcomes
    return outcomes

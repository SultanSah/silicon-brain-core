# -*- coding: utf-8 -*-
"""神经-符号世界模型主循环引擎（L0 治理微内核 + L1 隔离执行观测 + L2 世界状态与校准判断）。

单步完整闭环：
  1. 观测当前世界状态 `prior_state`
  2. 模型后端生成多候选提案（含动作 + 结构化预期状态增量 `expected_patch`）
  3. 多候选反事实比较（严格走选择集 `role=择优` 写入候选比较记录）
  4. 概率校准器按校准集参数校准原始概率（拒信未校准口头置信度）
  5. 提交 L0 `Session` / `RemoteSession`（固化判断 + 沙箱档位检查 + 机械闸门 + 预算熔断 + 写入裁决留痕）
  6. 仅当 L0 放行且非「不启动」时，在隔离沙箱执行工具并获取真实环境反馈 `observed_state`
  7. 计算确定性 `prediction_error` → 写入绑定 `action_rec_hash` 的世界观测记录 → 更新三库记忆与免疫印记
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from silicon_core import CoreError, canonical, digest
from silicon_core.judgment import Choice, Noul, Score
from silicon_core.remote import RemoteSession
from silicon_core.session import Session

from .calibration import ProbabilityCalibrator
from .llm import CandidateProposal, ModelBackend
from .memory import CausalMemory, ImmuneImprint
from .sandbox import ExecutionResult, GovernedExecutor
from .state import StatePatch, StatePrediction, WorldState, compute_prediction_error

__all__ = [
    "WorldEnvironment", "SimulatedWorkspaceEnv", "CycleOutcome",
    "WorldModelEngine",
]


class WorldEnvironment:
    """外部世界环境接口：提供初始状态与真实执行后的状态观测。"""

    def current_state(self) -> WorldState:
        raise NotImplementedError

    def apply_execution(
        self, *, tool_name: Optional[str], args: Dict[str, Any],
        exec_result: ExecutionResult,
    ) -> WorldState:
        raise NotImplementedError


class SimulatedWorkspaceEnv(WorldEnvironment):
    """可编程的确定性验证环境（支持真实沙箱工具补丁 + 可控环境漂移/扰动）。

    - 当隔离沙箱工具返回 `observed_patch` 时，应用该真实补丁更新世界状态；
    - 可注入 `perturbation(state, tool_name, args, exec_result) -> StatePatch` 模拟真实世界
      与模型预测之间的偏差（用于验证预测误差入链与免疫印记捕获）。
    """

    def __init__(
        self,
        initial_state: WorldState,
        perturbation: Optional[Callable[[WorldState, Optional[str], Dict[str, Any], ExecutionResult], Optional[StatePatch]]] = None,
    ) -> None:
        self._state = initial_state
        self._perturbation = perturbation

    def current_state(self) -> WorldState:
        return self._state

    def apply_execution(
        self, *, tool_name: Optional[str], args: Dict[str, Any],
        exec_result: ExecutionResult,
    ) -> WorldState:
        next_state = self._state
        if exec_result.ok and exec_result.observed_patch is not None:
            next_state = next_state.apply(exec_result.observed_patch)
        if self._perturbation is not None:
            extra = self._perturbation(next_state, tool_name, args, exec_result)
            if extra is not None:
                next_state = next_state.apply(extra)
        self._state = next_state
        return self._state


@dataclass(frozen=True)
class CycleOutcome:
    """世界模型单周期完整可审计产出。"""

    allowed: bool
    reason: str
    verdict: str
    winning_candidate_id: str
    comparison_count: int
    action_rec_hash: str
    observation_rec_hash: str
    prior_state_hash: str
    predicted_state_hash: str
    observed_state_hash: str
    prediction_error: float
    exec_result: ExecutionResult
    imprint: Optional[ImmuneImprint] = None
    outcome_kind: str = ""
    calibrator_hash: str = ""
    scorer_hash: str = ""
    winner_score: float = 0.0


def _judgment_to_wire(j: Any) -> Dict[str, Any]:
    if isinstance(j, Choice):
        return {"type": "Choice", "question_id": j.question_id,
                "options": list(j.options), "picked": j.picked, "prob": j.prob}
    if isinstance(j, Score):
        return {"type": "Score", "question_id": j.question_id,
                "value": j.value, "prob": j.prob, "unit": j.unit}
    if isinstance(j, Noul):
        return {"type": "Noul", "question_id": j.question_id,
                "reason": j.reason, "prob": j.prob}
    raise CoreError("无法序列化的判断对象: %r" % type(j))


class WorldModelEngine:
    """受 L0 治理的神经-符号世界模型主控引擎。

    同时支持进程内 `Session` 与进程外 `RemoteSession`（运维方独立守护进程）。
    """

    def __init__(
        self,
        *,
        session: Any,
        backend: ModelBackend,
        executor: GovernedExecutor,
        env: WorldEnvironment,
        calibrator: Optional[ProbabilityCalibrator] = None,
        memory: Optional[CausalMemory] = None,
        selection_eval_set_id: Optional[str] = None,
        judge_hash: Optional[str] = None,
        allow_uncalibrated: bool = False,
    ) -> None:
        if not isinstance(session, (Session, RemoteSession)):
            raise CoreError("session 必须是 Session 或 RemoteSession")
        self.session = session
        self.backend = backend
        self.executor = executor
        self.env = env
        if calibrator is not None and not isinstance(calibrator, ProbabilityCalibrator):
            raise CoreError("calibrator 必须是 ProbabilityCalibrator 实例")
        if type(allow_uncalibrated) is not bool:
            raise CoreError("allow_uncalibrated 必须是 bool，实得 %r"
                            % type(allow_uncalibrated).__name__)
        self.allow_uncalibrated = allow_uncalibrated
        self.calibrator = calibrator if calibrator is not None else ProbabilityCalibrator()
        # 必须有「已拟合 + 至少 2 条校准样本」的证据；仅 fitted=True 的恒等器过不了门。
        if not (self.calibrator.fitted and self.calibrator.n_samples >= 2) \
                and not self.allow_uncalibrated:
            raise CoreError(
                "WorldModelEngine 需要已拟合且至少 2 条样本的概率校准器："
                "请先 calibration.fit(...)；未校准路径必须显式 allow_uncalibrated=True"
            )
        self.calibrator_hash = digest(self.calibrator.to_dict())
        self.memory = memory or CausalMemory()
        self.selection_eval_set_id = selection_eval_set_id
        self.scorer_version = "calibrated_prob_minus_cost_v1"
        # 判定器哈希绑定真正的评分器版本、校准器状态与选择集，而不是模型自报分数。
        computed_judge = digest({
            "scorer": self.scorer_version,
            "calibrator": self.calibrator.to_dict(),
            "selection_set": selection_eval_set_id,
        })
        if judge_hash is not None and judge_hash != computed_judge:
            raise CoreError("judge_hash 由评分器版本/校准器/选择集派生，不接受调用方覆盖")
        self.judge_hash = computed_judge

    def _candidate_score(self, cal_judgment: Any, proposal: CandidateProposal) -> float:
        """确定性选择集评分：校准概率为主项，模型自报成本只作 ≤0.25 的次级惩罚。

        模型自报的 `selection_score` 不再参与排序（防自我抬分/提示注入）。
        """
        p = float(getattr(cal_judgment, "prob", 0.0))
        if not (0.0 <= p <= 1.0):
            raise CoreError("校准后的概率越界: %r" % (p,))
        cost = float(proposal.estimated_cost)
        if not math.isfinite(cost) or cost < 0:
            raise CoreError("候选 estimated_cost 必须是非负有限数: %r" % (proposal.estimated_cost,))
        return round(p - 0.25 * min(cost, 1.0), 6)

    def _record_comparisons(
        self, proposals: List[CandidateProposal], winner: CandidateProposal,
        scores: Dict[str, float],
    ) -> int:
        if len(proposals) < 2 or self.selection_eval_set_id is None:
            return 0
        all_hash = digest([
            {"id": p.candidate_id, "score": scores[p.candidate_id], "cost": p.estimated_cost}
            for p in proposals
        ])
        count = 0
        for p in proposals:
            prop_hash = digest({
                "id": p.candidate_id, "action": p.action,
                "patch": p.expected_patch.to_dict(),
            })
            score = scores[p.candidate_id]
            elim = ("" if p.candidate_id == winner.candidate_id else
                    "选择集得分 %.6f 低于胜出候选 %s (%.6f)"
                    % (score, winner.candidate_id, scores[winner.candidate_id]))
            fields = {
                "提案哈希": prop_hash,
                "候选全体哈希": all_hash,
                "候选ID": p.candidate_id,
                "eval_set_id": self.selection_eval_set_id,
                "得分": float(score),
                "cost": float(p.estimated_cost),
                "淘汰理由": elim,
                "判定器哈希": self.judge_hash,
            }
            if isinstance(self.session, RemoteSession):
                self.session.compare(**fields)
            else:
                self.session.record_comparison(**fields)
            count += 1
        return count

    def run_cycle(
        self,
        *,
        goal: str,
        question_id: str,
        options: Tuple[str, ...],
        n_candidates: int = 2,
        now: Optional[float] = None,
    ) -> CycleOutcome:
        """执行一个完整的世界模型预测-裁决-隔离执行-观测误差闭环周期。"""
        prior_state = self.env.current_state()
        prior_hash = prior_state.state_hash

        # 1. 模型提出候选提案（含动作与预期状态补丁）
        proposals = self.backend.propose(
            state=prior_state,
            goal=goal,
            question_id=question_id,
            options=options,
            available_tools=self.executor.tool_names(),
            n_candidates=max(1, int(n_candidates)),
        )
        if not proposals:
            raise CoreError("模型后端未返回任何候选提案")

        # 2. 先校准、再按确定性选择集评分器排序；模型自报 selection_score 不参与排序。
        if len({p.candidate_id for p in proposals}) != len(proposals):
            raise CoreError("候选 candidate_id 必须唯一")
        calibrated: Dict[str, Any] = {}
        for p in proposals:
            calibrated[p.candidate_id] = self.calibrator.calibrate_judgment(p.judgment)
        scores: Dict[str, float] = {
            p.candidate_id: self._candidate_score(calibrated[p.candidate_id], p)
            for p in proposals
        }
        ranked = sorted(
            proposals,
            key=lambda p: (-scores[p.candidate_id], float(p.estimated_cost), p.candidate_id),
        )
        winner = ranked[0]
        comp_count = self._record_comparisons(proposals, winner, scores)

        # 3. 概率校准（杜绝盲信模型原始口头概率）
        cal_judgment = calibrated[winner.candidate_id]

        # 4. 构造动作前世界状态预测（动作被拒或「不启动」时预期状态不变，仍保留预测供对比）
        predicted_state = prior_state.apply(winner.expected_patch)
        prediction = StatePrediction(
            prior_state_hash=prior_hash,
            expected_patch=winner.expected_patch,
            predicted_state=predicted_state,
            confidence=getattr(cal_judgment, "prob", 0.0),
            rationale=winner.rationale,
        )

        # 5. 提交 L0 治理微内核裁决与留痕（严禁夹带派生字段）
        tool_args = winner.action.get("args") if isinstance(winner.action.get("args"), dict) else {}
        clean_action = {
            "name": winner.action.get("name", ""),
            "tool": winner.action.get("tool"),
            "args": tool_args,
            "step_kind": winner.action.get("step_kind", "候选比较"),
        }
        if "eval_set_id" in winner.action:
            clean_action["eval_set_id"] = winner.action["eval_set_id"]
        if "score" in winner.action:
            clean_action["score"] = winner.action["score"]

        if isinstance(self.session, RemoteSession):
            resp = self.session.step(
                _judgment_to_wire(cal_judgment),
                clean_action,
                cost=float(winner.estimated_cost),
                duration=0.0,
            )
            allowed = bool(resp["outcome"]["allowed"])
            reason = str(resp["outcome"]["reason"])
            action_rec_hash = str(resp["outcome"]["rec_hash"])
            verdict = str(resp["record"]["choice"])
        else:
            out = self.session.step_once(
                judgment=cal_judgment,
                action=clean_action,
                cost=float(winner.estimated_cost),
                duration=0.0,
            )
            allowed = out.allowed
            reason = out.reason
            action_rec_hash = str(out.rec_hash)
            verdict = out.frozen.verdict if out.frozen is not None else ""

        # 6. 仅在 L0 放行且非「不启动」时，在隔离沙箱执行真实工具并观测世界
        tool_name = clean_action.get("tool")
        exec_res = self.executor.execute_if_allowed(
            allowed=allowed, verdict=verdict, tool_name=tool_name, args=tool_args,
        )
        executed = bool(allowed and verdict != "不启动" and tool_name is not None)
        if executed:
            observed_state = self.env.apply_execution(
                tool_name=tool_name, args=tool_args, exec_result=exec_res,
            )
            # 动作已放行并执行：对比预测状态与真实观测状态
            pred_for_error = prediction.predicted_state
            outcome_kind = "executed"
        else:
            # 动作被 L0 拒绝或一等选项「不启动」：环境不变。
            # 误差始终比较「预测状态 vs 实际观测状态」；不再把「不启动」替换成
            # prior_state 从而记为 0 误差（奖励不行动的偏差信号）。
            observed_state = self.env.current_state()
            pred_for_error = prediction.predicted_state
            if verdict == "不启动":
                outcome_kind = "abstained"
            elif not allowed:
                outcome_kind = "gate_blocked"
            else:
                outcome_kind = "no_tool"

        err, diffs = compute_prediction_error(pred_for_error, observed_state)
        obs_ts = float(now) if now is not None else time.time()

        # 7. 将观测结果与预测误差入链（严格绑定 action_rec_hash）
        if isinstance(self.session, RemoteSession):
            obs_resp = self.session.observe(
                action_rec_hash=action_rec_hash,
                prior_state_hash=prior_hash,
                predicted_state_hash=pred_for_error.state_hash,
                observed_state_hash=observed_state.state_hash,
                prediction_error=err,
                exec_ok=bool(exec_res.ok and allowed),
                observed_at=obs_ts,
            )
            obs_rec = obs_resp["record"]
        else:
            obs_rec = self.session.record_observation(
                action_rec_hash=action_rec_hash,
                prior_state_hash=prior_hash,
                predicted_state_hash=pred_for_error.state_hash,
                observed_state_hash=observed_state.state_hash,
                prediction_error=err,
                exec_ok=bool(exec_res.ok and allowed),
                observed_at=obs_ts,
            )

        # 8. 更新三库分离记忆（带句柄摘要 + 免疫印记）
        imprint: Optional[ImmuneImprint] = None
        if isinstance(self.session, Session):
            self.memory.add_summary(
                text="goal=%s cand=%s allowed=%s err=%.4f" % (
                    goal, winner.candidate_id, allowed, err),
                evidence_handles=(action_rec_hash, obs_rec["rec_hash"]),
                tags=("cycle", winner.candidate_id),
                created_at=obs_ts,
            )
            imprint = self.memory.ingest_observation(
                ledger=self.session.ledger,
                obs_record=obs_rec,
                detail=canonical(diffs),
            )
            self.memory.push_working_item(
                text="step=%s action=%s err=%.4f" % (
                    action_rec_hash[:8], clean_action["name"], err),
                kind="observation",
                rec_hash=obs_rec["rec_hash"],
                created_at=obs_ts,
            )

        return CycleOutcome(
            allowed=allowed,
            reason=reason,
            verdict=verdict,
            winning_candidate_id=winner.candidate_id,
            comparison_count=comp_count,
            action_rec_hash=action_rec_hash,
            observation_rec_hash=obs_rec["rec_hash"],
            prior_state_hash=prior_hash,
            predicted_state_hash=pred_for_error.state_hash,
            observed_state_hash=observed_state.state_hash,
            prediction_error=err,
            exec_result=exec_res,
            imprint=imprint,
            outcome_kind=outcome_kind,
            calibrator_hash=self.calibrator_hash,
            scorer_hash=self.judge_hash,
            winner_score=float(scores[winner.candidate_id]),
        )

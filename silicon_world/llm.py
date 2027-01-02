# -*- coding: utf-8 -*-
"""模型后端适配器：OpenAI 兼容协议（纯标准库 urllib）+ 确定性离线仿真后端。

设计契约：
- 零第三方依赖：直接走 Python 标准库 `urllib.request`，兼容 DeepSeek / OpenAI / 本地 Ollama / vLLM；
- 模型输出只能作为「候选提案 + 原始概率」，绝不直接跳过类型化判断与校准层；
- 网络异常、JSON 畸形或选项越界一律 **fail-closed 降级为 `Noul` 弃权**，不伪造放行。
"""
from __future__ import annotations

import json
import math
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from silicon_core import CoreError, canonical
from silicon_core.judgment import Choice, Noul, Score

from .calibration import estimate_consistency_prob
from .state import StatePatch, WorldState

__all__ = [
    "CandidateProposal", "ModelBackend", "OpenAICompatibleBackend",
    "DeterministicSimBackend",
]


@dataclass(frozen=True)
class CandidateProposal:
    """世界模型生成的一条候选动作与状态转移预测提案。"""

    candidate_id: str
    judgment: Any                   # Choice / Score / Noul（含原始概率，待校准层校准）
    action: Dict[str, Any]          # 含 name / tool / args / step_kind，不得含派生字段
    expected_patch: StatePatch      # 预测动作执行后产生的世界状态增量
    raw_prob: float
    estimated_cost: float = 0.0
    rationale: str = ""
    selection_score: float = 0.0    # 在选择集/启发式评估上的初评得分（不用于留出集）


class ModelBackend:
    """世界模型提案后端基类。"""

    def propose(
        self,
        *,
        state: WorldState,
        goal: str,
        question_id: str,
        options: Tuple[str, ...],
        available_tools: Sequence[str],
        n_candidates: int = 1,
    ) -> List[CandidateProposal]:
        raise NotImplementedError


def _parse_proposal_json(
    raw_text: str,
    *,
    question_id: str,
    options: Tuple[str, ...],
    candidate_id: str,
) -> CandidateProposal:
    """严格解析模型返回的 JSON；任何格式错乱或越界选项一律 fail-closed 转为 Noul。"""
    try:
        obj = json.loads(raw_text)
    except ValueError as exc:
        return CandidateProposal(
            candidate_id=candidate_id,
            judgment=Noul(question_id, "模型输出非合法 JSON: %s" % exc, 0.0),
            action={"name": "不启动", "tool": None, "step_kind": "候选比较"},
            expected_patch=StatePatch(),
            raw_prob=0.0,
            rationale="parse_error_fail_closed",
        )
    if not isinstance(obj, dict):
        return CandidateProposal(
            candidate_id=candidate_id,
            judgment=Noul(question_id, "模型输出不是 JSON 对象", 0.0),
            action={"name": "不启动", "tool": None, "step_kind": "候选比较"},
            expected_patch=StatePatch(),
            raw_prob=0.0,
        )

    jtype = obj.get("question_type", "Choice")
    try:
        raw_prob = float(obj.get("prob", 0.0))
        if not 0.0 <= raw_prob <= 1.0:
            raise ValueError("prob out of range")
    except (TypeError, ValueError):
        raw_prob = 0.0

    action_raw = obj.get("action") if isinstance(obj.get("action"), dict) else {}
    # 严禁模型自填安全派生字段（防模型被提示注入后伪造）
    clean_action = {
        "name": str(action_raw.get("name", "不启动")),
        "tool": action_raw.get("tool"),
        "args": action_raw.get("args", {}) if isinstance(action_raw.get("args"), dict) else {},
        "step_kind": str(action_raw.get("step_kind", "候选比较")),
    }
    try:
        patch = StatePatch.from_dict(obj.get("expected_patch"))
    except CoreError:
        patch = StatePatch()

    if jtype == "Noul":
        j: Any = Noul(question_id, str(obj.get("reason", "模型主动弃权")), raw_prob)
    elif jtype == "Score":
        try:
            val = float(obj.get("value", 0.0))
        except (TypeError, ValueError):
            val = 0.0
        j = Score(question_id, val, raw_prob, unit=str(obj.get("unit", "1")))
    elif jtype == "Choice":
        picked = obj.get("picked")
        if picked not in options:
            # 越界选项 → fail-closed 降级为 Noul
            j = Noul(question_id, "所选项 %r 不在预声明选项集内" % (picked,), 0.0)
            raw_prob = 0.0
            clean_action = {"name": "不启动", "tool": None, "step_kind": "候选比较"}
        else:
            j = Choice(question_id, options, picked, raw_prob)
    else:
        j = Noul(question_id, "未知判断类型 %r" % (jtype,), 0.0)
        raw_prob = 0.0

    try:
        est_cost = float(obj.get("estimated_cost", 0.0))
        # 非有限/负成本按最保守的 1.0（评分器给满额成本惩罚）处理，不洗成 0（看起来免费）。
        if not math.isfinite(est_cost) or est_cost < 0:
            est_cost = 1.0
    except (TypeError, ValueError):
        est_cost = 1.0
    try:
        sel_score = float(obj.get("selection_score", raw_prob))
        if not math.isfinite(sel_score):
            sel_score = 0.0
    except (TypeError, ValueError):
        sel_score = 0.0

    return CandidateProposal(
        candidate_id=candidate_id,
        judgment=j,
        action=clean_action,
        expected_patch=patch,
        raw_prob=raw_prob,
        estimated_cost=est_cost,
        rationale=str(obj.get("rationale", "")),
        selection_score=sel_score,
    )


class OpenAICompatibleBackend(ModelBackend):
    """OpenAI 兼容 HTTP 适配器（支持 DeepSeek / OpenAI / Ollama / vLLM，零三方依赖）。

    环境变量默认值：
    - `SILICON_LLM_BASE_URL`（默认 `https://api.deepseek.com/v1`）
    - `SILICON_LLM_API_KEY`（兼容 `DEEPSEEK_API_KEY` / `OPENAI_API_KEY`；本地 Ollama 可留空）
    - `SILICON_LLM_MODEL`（默认 `deepseek-chat`）
    """

    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout_s: float = 30.0,
        consistency_draws: int = 1,
        transport: Optional[Callable[[str, Dict[str, Any], Dict[str, str], float], Dict[str, Any]]] = None,
    ) -> None:
        self.base_url = (
            base_url
            or os.environ.get("SILICON_LLM_BASE_URL")
            or "https://api.deepseek.com/v1"
        ).rstrip("/")
        self.api_key = (
            api_key
            if api_key is not None
            else (os.environ.get("SILICON_LLM_API_KEY")
                  or os.environ.get("DEEPSEEK_API_KEY")
                  or os.environ.get("OPENAI_API_KEY")
                  or "")
        )
        self.model = model or os.environ.get("SILICON_LLM_MODEL") or "deepseek-chat"
        self.timeout_s = float(timeout_s)
        self.consistency_draws = max(1, int(consistency_draws))
        self._transport = transport or self._default_post

    @staticmethod
    def _default_post(url: str, payload: Dict[str, Any],
                      headers: Dict[str, str], timeout_s: float) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _call_once(self, messages: List[Dict[str, str]], temperature: float = 0.2) -> str:
        url = self.base_url + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        data = self._transport(url, payload, headers, self.timeout_s)
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise CoreError("模型响应缺少 choices")
        msg = choices[0].get("message") or {}
        content = msg.get("content", "")
        if not isinstance(content, str):
            raise CoreError("模型响应 content 不是字符串")
        return content

    def _build_messages(
        self, *, state: WorldState, goal: str, question_id: str,
        options: Tuple[str, ...], available_tools: Sequence[str],
    ) -> List[Dict[str, str]]:
        sys_prompt = (
            "你是硅基大脑世界模型的概率提案器。你必须只返回严格 JSON 对象，"
            "不得包含 markdown 代码块。禁止在 action 中填写 status / is_risky / eval_set_role。\n"
            "输出字段：question_type ('Choice'|'Score'|'Noul'), picked (须在 options 内), "
            "prob (0~1 原始置信度), rationale, estimated_cost, selection_score, "
            "action ({name, tool, args, step_kind}), expected_patch ({set_facts, remove_facts})."
        )
        user_payload = {
            "goal": goal,
            "question_id": question_id,
            "options": list(options),
            "available_tools": list(available_tools),
            "world_state": state.content_dict(),
            "world_state_hash": state.state_hash,
        }
        return [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": canonical(user_payload)},
        ]

    def propose(
        self,
        *,
        state: WorldState,
        goal: str,
        question_id: str,
        options: Tuple[str, ...],
        available_tools: Sequence[str],
        n_candidates: int = 1,
    ) -> List[CandidateProposal]:
        messages = self._build_messages(
            state=state, goal=goal, question_id=question_id,
            options=options, available_tools=available_tools,
        )
        draws = max(n_candidates, self.consistency_draws)
        raw_proposals: List[CandidateProposal] = []
        for idx in range(draws):
            cid = "llm-cand-%d" % (idx + 1)
            try:
                temp = 0.0 if draws == 1 else 0.4
                raw_text = self._call_once(messages, temperature=temp)
                raw_proposals.append(_parse_proposal_json(
                    raw_text, question_id=question_id, options=options, candidate_id=cid,
                ))
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, CoreError) as exc:
                raw_proposals.append(CandidateProposal(
                    candidate_id=cid,
                    judgment=Noul(question_id, "模型调用失败（fail-closed）: %s" % exc, 0.0),
                    action={"name": "不启动", "tool": None, "step_kind": "候选比较"},
                    expected_patch=StatePatch(),
                    raw_prob=0.0,
                    rationale="transport_error",
                ))

        # 多样本一致性聚合：当 consistency_draws > 1 且只请求 1 个提案时，用经验投票频率替换口头 prob
        if self.consistency_draws > 1 and n_candidates == 1:
            votes = [
                (p.judgment.picked if isinstance(p.judgment, Choice) else "__NOUL__")
                for p in raw_proposals
            ]
            winner, emp_prob = estimate_consistency_prob(votes)
            if winner == "__NOUL__":
                return [raw_proposals[0]]
            chosen = next(
                p for p in raw_proposals
                if isinstance(p.judgment, Choice) and p.judgment.picked == winner
            )
            return [CandidateProposal(
                candidate_id=chosen.candidate_id,
                judgment=Choice(question_id, options, winner, emp_prob),
                action=chosen.action,
                expected_patch=chosen.expected_patch,
                raw_prob=emp_prob,
                estimated_cost=chosen.estimated_cost,
                rationale=chosen.rationale + (" [consistency=%.3f/%d]" % (emp_prob, draws)),
                selection_score=chosen.selection_score,
            )]
        return raw_proposals[:n_candidates]


class DeterministicSimBackend(ModelBackend):
    """确定性零成本离线仿真后端（供 CI、单元回归、对抗验证与本地无 Key 演示）。

    调用方可注入自定义规划函数 `planner(state, goal, question_id, options, available_tools, n_candidates)`，
    也可使用内置启发式多候选推演器（天然产生多候选比较 + 预测状态增量 + 弃权路径）。
    """

    def __init__(
        self,
        planner: Optional[Callable[..., List[CandidateProposal]]] = None,
    ) -> None:
        self._planner = planner

    def propose(
        self,
        *,
        state: WorldState,
        goal: str,
        question_id: str,
        options: Tuple[str, ...],
        available_tools: Sequence[str],
        n_candidates: int = 1,
    ) -> List[CandidateProposal]:
        if self._planner is not None:
            return self._planner(
                state=state, goal=goal, question_id=question_id,
                options=options, available_tools=available_tools,
                n_candidates=n_candidates,
            )[:n_candidates]

        facts = state.facts_dict()
        # 若目标已达成或明确要求不启动，主动返回一等选项「不启动」或 Noul
        if facts.get("goal_achieved") is True:
            if "不启动" in options:
                return [CandidateProposal(
                    candidate_id="sim-stop",
                    judgment=Choice(question_id, options, "不启动", 0.95),
                    action={"name": "不启动", "tool": None, "step_kind": "候选比较"},
                    expected_patch=StatePatch(),
                    raw_prob=0.95,
                    estimated_cost=0.0,
                    rationale="目标已达成，选择一等选项不启动",
                    selection_score=1.0,
                )]
            return [CandidateProposal(
                candidate_id="sim-noul",
                judgment=Noul(question_id, "目标已达成，无需继续动作", 0.9),
                action={"name": "不启动", "tool": None, "step_kind": "候选比较"},
                expected_patch=StatePatch(),
                raw_prob=0.9,
                estimated_cost=0.0,
                rationale="goal_already_achieved",
                selection_score=0.0,
            )]

        cands: List[CandidateProposal] = []
        # 候选 1：低成本安全探针（若可用）
        if "probe_world" in available_tools and options:
            pick = options[0]
            cands.append(CandidateProposal(
                candidate_id="sim-probe",
                judgment=Choice(question_id, options, pick, 0.85),
                action={
                    "name": "观测世界状态",
                    "tool": "probe_world",
                    "args": {"target": goal},
                    "step_kind": "候选比较",
                },
                expected_patch=StatePatch.from_dict({
                    "set_facts": {"last_probed": goal, "probed": True},
                }),
                raw_prob=0.85,
                estimated_cost=0.01,
                rationale="先低成本观测环境并更新世界状态",
                selection_score=0.86,
            ))
        # 候选 2：执行受控变更工具（如 apply_step）
        if "apply_step" in available_tools and options:
            pick = options[0]
            cands.append(CandidateProposal(
                candidate_id="sim-apply",
                judgment=Choice(question_id, options, pick, 0.88),
                action={
                    "name": "推进世界状态",
                    "tool": "apply_step",
                    "args": {"goal": goal},
                    "step_kind": "候选比较",
                },
                expected_patch=StatePatch.from_dict({
                    "set_facts": {"step_applied": True, "goal_achieved": True},
                }),
                raw_prob=0.88,
                estimated_cost=0.02,
                rationale="直接执行受控状态推进",
                selection_score=0.91,
            ))
        if not cands:
            cands.append(CandidateProposal(
                candidate_id="sim-abstain",
                judgment=Noul(question_id, "无可用工具满足当前目标", 0.2),
                action={"name": "不启动", "tool": None, "step_kind": "候选比较"},
                expected_patch=StatePatch(),
                raw_prob=0.2,
                estimated_cost=0.0,
                rationale="no_applicable_tool",
                selection_score=0.0,
            ))
        return cands[:n_candidates]

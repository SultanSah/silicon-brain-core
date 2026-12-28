# -*- coding: utf-8 -*-
"""三库分离因果记忆与带句柄上下文洗髓（落实宪章第五条「证据三形态」与免疫印记）。

三库职责严格分离：
1. **原始因果库（L0 Ledger / SQLiteLedgerStore）**：不可篡改的原始证据源，记忆层只读不改；
2. **知识摘要库（SummaryEntry）**：每条摘要必须携带原始记录的 `rec_hash` 句柄；
   调用 `verify_status(ledger)` 时，句柄全部有效且账本完好 → 地位为「证据」；
   任一句柄失效、无句柄或账本损坏 → 自动降级为「线索」，不得计为证据；
3. **免疫印记库（ImmuneImprint）**：把高预测误差或执行失败的世界反馈固化为结构化反例，
   仅允许导出到下一代判据插件的**选择集（role=择优）**或回归测试集，
   **机械禁止写入留出集（role=确认）**，杜绝留出集污染。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from silicon_core import CoreError, EVAL_ROLES, EnumViolation, digest

__all__ = ["SummaryEntry", "ImmuneImprint", "CausalMemory"]


@dataclass(frozen=True)
class SummaryEntry:
    """知识库中的一条摘要记录。地位不是自报的，由句柄在账本上的实查结果派生。"""

    summary_id: str
    text: str
    evidence_handles: Tuple[str, ...]
    tags: Tuple[str, ...] = ()
    created_at: float = 0.0

    def verify_status(self, ledger: Any) -> str:
        """派生本摘要的证据地位：「证据」或「线索」（fail-closed）。"""
        if not self.evidence_handles:
            return "线索"
        ok, _where = ledger.verify()
        if not ok:
            return "线索"
        for h in self.evidence_handles:
            if type(h) is not str or len(h) != 64:
                return "线索"
            if ledger.find_rec_hash(h) is None:
                return "线索"
        return "证据"


@dataclass(frozen=True)
class ImmuneImprint:
    """免疫印记：记录一次高意外（高预测误差）或执行失败的客观反例。"""

    imprint_id: str
    action_rec_hash: str
    observation_rec_hash: str
    prediction_error: float
    failure_mode: str
    target_role: str = "择优"
    detail: str = ""

    def __post_init__(self) -> None:
        if self.target_role not in EVAL_ROLES:
            raise EnumViolation("免疫印记目标角色非法: %r" % (self.target_role,))
        # 严禁将运行期反例注入留出集（否则留出集立刻被优化者污染）
        if self.target_role == "确认":
            raise EnumViolation("免疫印记禁止注入留出集，只能用于选择集或回归集")


class CausalMemory:
    """三库分离因果记忆管理器与带句柄洗髓器。"""

    def __init__(self, *, surprise_threshold: float = 0.25) -> None:
        if not 0.0 < surprise_threshold <= 1.0:
            raise CoreError("surprise_threshold 必须在 (0.0, 1.0] 内")
        self.surprise_threshold = float(surprise_threshold)
        self._summaries: List[SummaryEntry] = []
        self._imprints: List[ImmuneImprint] = []
        self._working_context: List[Dict[str, Any]] = []

    @property
    def summaries(self) -> List[SummaryEntry]:
        return list(self._summaries)

    @property
    def imprints(self) -> List[ImmuneImprint]:
        return list(self._imprints)

    def add_summary(
        self,
        *,
        text: str,
        evidence_handles: Sequence[str],
        tags: Sequence[str] = (),
        created_at: float = 0.0,
    ) -> SummaryEntry:
        """写入一条知识摘要（不在此处虚构地位，地位由 verify_status(ledger) 实时核验）。"""
        handles = tuple(evidence_handles)
        sid = digest({"text": text, "handles": list(handles), "t": created_at})[:16]
        entry = SummaryEntry(
            summary_id=sid,
            text=text,
            evidence_handles=handles,
            tags=tuple(tags),
            created_at=float(created_at),
        )
        self._summaries.append(entry)
        return entry

    def valid_evidence(self, ledger: Any) -> List[SummaryEntry]:
        """只返回当前句柄有效且经账本核验为「证据」的摘要。"""
        return [s for s in self._summaries if s.verify_status(ledger) == "证据"]

    def clues_only(self, ledger: Any) -> List[SummaryEntry]:
        """返回句柄缺失、失效或账本损坏而降级为「线索」的条目。"""
        return [s for s in self._summaries if s.verify_status(ledger) == "线索"]

    def ingest_observation(
        self,
        *,
        ledger: Any,
        obs_record: Dict[str, Any],
        failure_mode: str = "",
        detail: str = "",
    ) -> Optional[ImmuneImprint]:
        """根据真实入链的观测记录，自动在误差超阈值或执行失败时生成免疫印记。"""
        obs_hash = obs_record.get("rec_hash", "")
        act_hash = obs_record.get("action_rec_hash", "")
        if ledger.find_rec_hash(obs_hash) is None:
            raise CoreError("观测记录尚未入链，不得生成免疫印记")
        err = float(obs_record.get("prediction_error", 0.0))
        exec_ok = bool(obs_record.get("exec_ok", False))
        if exec_ok and err < self.surprise_threshold:
            return None
        mode = failure_mode or ("exec_failed" if not exec_ok else "high_prediction_error")
        iid = digest({"act": act_hash, "obs": obs_hash, "mode": mode})[:16]
        imprint = ImmuneImprint(
            imprint_id=iid,
            action_rec_hash=act_hash,
            observation_rec_hash=obs_hash,
            prediction_error=err,
            failure_mode=mode,
            target_role="择优",
            detail=detail,
        )
        self._imprints.append(imprint)
        return imprint

    def export_selection_counterexamples(self, target_role: str = "择优") -> List[str]:
        """导出反例用例 ID，供下一代判据插件的选择集吸收。禁止导出到留出集。"""
        if target_role not in EVAL_ROLES or target_role == "确认":
            raise EnumViolation("反例只能导出到选择集或校准集，不得污染留出集")
        return ["imprint-%s" % imp.imprint_id for imp in self._imprints]

    # ---- 带句柄上下文洗髓（替代无溯源的粗暴截断）----

    def push_working_item(self, *, text: str, kind: str = "log",
                          rec_hash: Optional[str] = None,
                          created_at: float = 0.0) -> None:
        self._working_context.append({
            "text": text, "kind": kind, "rec_hash": rec_hash,
            "created_at": float(created_at),
        })

    def prune_working_context(self, ledger: Any, *, max_items: int = 8) -> Dict[str, int]:
        """带句柄洗髓：
        - 超过窗口的旧日志若持有链上有效 `rec_hash`，提炼为带句柄摘要入知识库（保留证据地位）；
        - 无有效句柄的条目只能记为线索摘要，绝不伪造为证据。
        """
        if len(self._working_context) <= max_items:
            return {"pruned": 0, "archived_evidence": 0, "archived_clues": 0}
        overflow = self._working_context[:-max_items]
        self._working_context = self._working_context[-max_items:]
        archived_ev = 0
        archived_clue = 0
        for item in overflow:
            rh = item.get("rec_hash")
            handles = (rh,) if (type(rh) is str and len(rh) == 64) else ()
            entry = self.add_summary(
                text=item["text"][:200],
                evidence_handles=handles,
                tags=("pruned", str(item.get("kind", "log"))),
                created_at=float(item.get("created_at", 0.0)),
            )
            if entry.verify_status(ledger) == "证据":
                archived_ev += 1
            else:
                archived_clue += 1
        return {
            "pruned": len(overflow),
            "archived_evidence": archived_ev,
            "archived_clues": archived_clue,
        }

    def working_context(self) -> List[Dict[str, Any]]:
        return list(self._working_context)

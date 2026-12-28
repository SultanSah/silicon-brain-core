# -*- coding: utf-8 -*-
"""硅基大脑 · 神经-符号世界模型运行时（L1 执行观测 + L2 世界状态与校准判断）。

架构红线：
1. 严格单向依赖：`silicon_world` 依赖 `silicon_core`（L0 治理微内核），绝不反向污染核心；
2. 零第三方依赖：全部基于 Python 标准库实现（含 OpenAI 兼容 HTTP 适配器与隔离沙箱）；
3. 绝不自评自嗨：所有动作必须经 `Session` / `RemoteSession` 固化判断与机械闸门放行，
   所有真实执行反馈必须以「观测记录」入链形成「预测 → 行动 → 观测误差」因果闭环，
   所有摘要证据必须持有效 `rec_hash` 句柄，否则自动降级为「线索」。
"""
from .calibration import (
    CalibrationReport, CalibrationSample, ProbabilityCalibrator,
    brier_score, estimate_consistency_prob, expected_calibration_error,
)
from .engine import (
    CycleOutcome, SimulatedWorkspaceEnv, WorldEnvironment, WorldModelEngine,
)
from .llm import (
    CandidateProposal, DeterministicSimBackend, ModelBackend,
    OpenAICompatibleBackend,
)
from .memory import (
    CausalMemory, ImmuneImprint, SummaryEntry,
)
from .sandbox import (
    DockerSandbox, ExecutionResult, GovernedExecutor, SandboxExecutor,
    SubprocessSandbox, ToolSpec, detect_best_sandbox, make_hitl_guard,
)
from .state import (
    Entity, Relation, StatePatch, StatePrediction, WorldState,
    compute_prediction_error,
)

__all__ = [
    "Entity", "Relation", "StatePatch", "StatePrediction", "WorldState",
    "compute_prediction_error",
    "CalibrationSample", "CalibrationReport", "ProbabilityCalibrator",
    "brier_score", "expected_calibration_error", "estimate_consistency_prob",
    "CandidateProposal", "ModelBackend", "OpenAICompatibleBackend",
    "DeterministicSimBackend",
    "ToolSpec", "ExecutionResult", "SandboxExecutor", "SubprocessSandbox",
    "DockerSandbox", "GovernedExecutor", "detect_best_sandbox", "make_hitl_guard",
    "SummaryEntry", "ImmuneImprint", "CausalMemory",
    "WorldEnvironment", "SimulatedWorkspaceEnv", "CycleOutcome",
    "WorldModelEngine",
]

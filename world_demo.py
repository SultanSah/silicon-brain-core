# -*- coding: utf-8 -*-
"""神经-符号世界模型端到端可运行演示（L0 守护微内核 + L1 隔离执行观测 + L2 状态/校准/记忆）。

运行：python3 world_demo.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from silicon_core import (  # noqa: E402
    ToolDecl, ToolRegistry, canonical, make_genesis,
)
from silicon_core.criterion import CriterionPlugin, EvalCounters, EvalSet  # noqa: E402
from silicon_core.governance import SandboxTier  # noqa: E402
from silicon_core.remote import RemoteSession, serve_tcp  # noqa: E402
from silicon_core.trust import find_openssl, session_artifact, sign  # noqa: E402
from silicon_world import (  # noqa: E402
    CalibrationSample, DeterministicSimBackend, Entity, GovernedExecutor,
    ProbabilityCalibrator, Relation, SimulatedWorkspaceEnv, StatePatch,
    ToolSpec, WorldModelEngine, WorldState, detect_best_sandbox,
)


def main() -> int:
    print("=" * 68)
    print("硅基大脑 · 神经-符号世界模型底座（L0 守护微内核 + L1/L2）演示")
    print("=" * 68)

    td = tempfile.mkdtemp(prefix="silicon_world_demo_")
    priv, pub = os.path.join(td, "maint.pem"), os.path.join(td, "maint.pub")
    ossl = find_openssl()
    subprocess.run([ossl, "genpkey", "-algorithm", "ed25519", "-out", priv],
                   check=True, capture_output=True)
    subprocess.run([ossl, "pkey", "-in", priv, "-pubout", "-out", pub],
                   check=True, capture_output=True)

    # 1. 判据插件 + 校准集拟合 Platt 校准器
    crit = CriterionPlugin(
        name="world-criterion", version="1.0",
        selection=EvalSet("选择集", "择优", ("sel-1", "sel-2"), lambda s: float(s.get("s", 0.0))),
        holdout=EvalSet("留出集", "确认", ("hold-1", "hold-2"), lambda s: float(s.get("s", 0.0))),
        calibration=EvalSet("校准集", "标定", ("cal-1", "cal-2"), lambda s: float(s.get("s", 0.0))),
        thresholds={"next_step": 0.65},
        counters=EvalCounters(limit=2),
    )
    cal = ProbabilityCalibrator()
    cal_report = cal.fit([
        CalibrationSample(0.90, True), CalibrationSample(0.88, True),
        CalibrationSample(0.85, True), CalibrationSample(0.80, True),
        CalibrationSample(0.70, False), CalibrationSample(0.30, False),
        CalibrationSample(0.20, False), CalibrationSample(0.15, False),
    ])
    print("\n[1] 校准集标定完成: ECE %.4f → %.4f | Brier %.4f → %.4f"
          % (cal_report.ece_before, cal_report.ece_after,
             cal_report.brier_before, cal_report.brier_after))

    # 2. 工具声明 + 签名产物 + 运维方启动独立 TCP 守护微内核（SQLite WAL + 锚 + 跨创世计数）
    tools = ToolRegistry()
    tools.declare(ToolDecl("probe_world", "可逆"))
    tools.declare(ToolDecl("apply_step", "高风险"))
    tools.declare(ToolDecl("rm_world", "不可逆"))
    art = session_artifact(crit, tools)
    sig = sign(canonical(art).encode("utf-8"), priv)

    db_path = os.path.join(td, "ledger.db")
    anchor_path = os.path.join(td, "anchors.jsonl")
    counter_path = os.path.join(td, "counters.jsonl")
    marker_path = os.path.join(td, "terminated.json")
    sandbox = detect_best_sandbox()
    op_cfg = {
        "genesis": make_genesis("world-genesis-v1", 10.0),
        "pubkey": pub,
        "sandbox_tier": sandbox.tier,
        "gate": {"deny_tools": ["rm_world"], "max_budget": 1.0},
        "ledger_db": db_path,
        "anchor": anchor_path,
        "counter_log": counter_path,
        "termination_marker": marker_path,
    }
    srv = serve_tcp("127.0.0.1", 0, op_cfg)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("[2] 进程外 L0 守护微内核已启动: 127.0.0.1:%d | 沙箱档位=%d (%s)"
          % (port, sandbox.tier, SandboxTier.NAMES[sandbox.tier]))

    # 3. 隔离沙箱工具规约 + 真实世界环境（带可控扰动模拟现实偏差）
    specs = {
        "probe_world": ToolSpec(
            ToolDecl("probe_world", "可逆"),
            "def run(args):\n"
            "    return {'output': 'ok', 'observed_patch': {'set_facts': {'probed': True}}}\n",
        ),
        "apply_step": ToolSpec(
            ToolDecl("apply_step", "高风险"),
            "def run(args):\n"
            "    return {'output': 'applied', 'observed_patch': {'set_facts': {'step_applied': True, 'goal_achieved': True}}}\n",
        ),
    }
    env = SimulatedWorkspaceEnv(
        WorldState.create(
            facts={"goal_achieved": False, "load": 0.4},
            entities=[Entity.make("grid-1", "station", {"region": "core"})],
            relations=[Relation("grid-1", "feeds", "bus-a")],
        ),
        perturbation=lambda st, tool, args, res: StatePatch.from_dict(
            {"set_facts": {"measured_noise": 0.12}}
        ),
    )

    try:
        rs = RemoteSession.connect_tcp("127.0.0.1", port, art, sig, session_id="demo-wm")
        try:
            engine = WorldModelEngine(
                session=rs,
                backend=DeterministicSimBackend(),
                executor=GovernedExecutor(sandbox, specs),
                env=env,
                calibrator=cal,
                selection_eval_set_id=crit.selection.set_id,
            )
            c1 = engine.run_cycle(
                goal="stabilize-bus-a", question_id="next_step",
                options=("执行", "不启动"), n_candidates=2, now=100.0,
            )
            print("\n[3] 周期 1 完成: 胜出候选=%s | 比较记录=%d | 放行=%s | 预测误差=%.4f"
                  % (c1.winning_candidate_id, c1.comparison_count, c1.allowed, c1.prediction_error))
            print("    裁决留痕哈希:", c1.action_rec_hash[:16] + "...")
            print("    世界观测哈希:", c1.observation_rec_hash[:16] + "...")

            # 周期 2：目标已达成，选择一等选项「不启动」
            c2 = engine.run_cycle(
                goal="stabilize-bus-a", question_id="next_step",
                options=("执行", "不启动"), n_candidates=1, now=105.0,
            )
            print("[4] 周期 2 完成: 结论=%s | 放行=%s | 预测误差=%.4f"
                  % (c2.verdict, c2.allowed, c2.prediction_error))

            # 宪章第六条：演示可达终止 + 外部终止标记
            rs.terminate(
                termination_id="demo-term-01",
                reason="演示任务收官，封存谱系",
                triggered_by="operator",
                class_a_path="外部终止",
                terminated_at=110.0,
            )
            ok, where, n = rs.verify()
            print("[5] 谱系已终止封存: chain_ok=%s | 记录总数=%d | 外部标记=%s"
                  % (ok, n, os.path.basename(marker_path)))
        finally:
            rs.close()
    finally:
        srv.shutdown()
        srv.server_close()

    # 第三方离线复算 SQLite 账本 + 锚文件 + 跨创世计数日志
    print("\n[6] 第三方复算（verify_ledger.py）:")
    r = subprocess.run(
        [sys.executable, "-X", "utf8",
         os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_ledger.py"),
         db_path, anchor_path, "--counter-log", counter_path],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    for ln in r.stdout.strip().splitlines():
        print("   ", ln)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""神经-符号世界模型运行时（L1 执行观测 + L2 世界状态、校准、记忆、引擎）自检。

运行：python3 tests/test_world.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from silicon_core import (  # noqa: E402
    CoreError, EnumViolation, Ledger, ToolDecl, ToolRegistry, canonical,
    digest, make_genesis,
)
from silicon_core.criterion import CriterionPlugin, EvalCounters, EvalSet  # noqa: E402
from silicon_core.governance import BudgetGuard, HookResult, Hooks, SandboxTier, compose_hooks  # noqa: E402
from silicon_core.judgment import Choice, Noul  # noqa: E402
from silicon_core.remote import RemoteSession, serve_tcp  # noqa: E402
from silicon_core.session import Session  # noqa: E402
from silicon_core.storage import SQLiteLedgerStore  # noqa: E402
from silicon_core.trust import (  # noqa: E402
    AnchorLog, HoldoutCounterLog, TrustRoot, find_openssl, session_artifact,
    sign,
)
from silicon_world import (  # noqa: E402
    CalibrationSample, CausalMemory, CandidateProposal,
    DeterministicSimBackend, Entity, GovernedExecutor, ImmuneImprint,
    OpenAICompatibleBackend, ProbabilityCalibrator, Relation,
    SimulatedWorkspaceEnv, StatePatch, SubprocessSandbox, ToolSpec,
    WorldModelEngine, WorldState, brier_score, compute_prediction_error,
    estimate_consistency_prob, expected_calibration_error, make_hitl_guard,
)

PASSED = []
FAILED = []


def check(name):
    def deco(fn):
        try:
            fn()
            PASSED.append(name)
        except AssertionError as e:
            FAILED.append((name, str(e)))
        except Exception as e:  # noqa: BLE001
            FAILED.append((name, "%s: %s" % (type(e).__name__, e)))
        return fn
    return deco


_KEYDIR = tempfile.mkdtemp()
_PRIV = os.path.join(_KEYDIR, "world.pem")
_PUB = os.path.join(_KEYDIR, "world.pub")
_OSSL = find_openssl()
subprocess.run([_OSSL, "genpkey", "-algorithm", "ed25519", "-out", _PRIV],
               check=True, capture_output=True)
subprocess.run([_OSSL, "pkey", "-in", _PRIV, "-pubout", "-out", _PUB],
               check=True, capture_output=True)


def _world_crit(limit=2, threshold=0.6):
    return CriterionPlugin(
        name="world-crit", version="1.0",
        selection=EvalSet("sel", "择优", ("s1", "s2"), lambda x: float(x.get("s", 0.0))),
        holdout=EvalSet("hold", "确认", ("h1", "h2"), lambda x: float(x.get("s", 0.0))),
        calibration=EvalSet("cal", "标定", ("c1", "c2"), lambda x: float(x.get("s", 0.0))),
        thresholds={"world_action": threshold},
        counters=EvalCounters(limit=limit),
    )


def _world_tools():
    reg = ToolRegistry()
    reg.declare(ToolDecl("probe_world", "可逆"))
    reg.declare(ToolDecl("apply_step", "高风险"))
    reg.declare(ToolDecl("destroy_env", "不可逆"))
    return reg


def _world_specs():
    probe_script = (
        "def run(args):\n"
        "    return {\n"
        "        'output': 'probed:' + str(args.get('target', '')),\n"
        "        'observed_patch': {'set_facts': {'last_probed': args.get('target', ''), 'probed': True}},\n"
        "    }\n"
    )
    apply_script = (
        "def run(args):\n"
        "    return {\n"
        "        'output': 'applied:' + str(args.get('goal', '')),\n"
        "        'observed_patch': {'set_facts': {'step_applied': True, 'goal_achieved': True}},\n"
        "    }\n"
    )
    return {
        "probe_world": ToolSpec(ToolDecl("probe_world", "可逆"), probe_script, timeout_s=5.0),
        "apply_step": ToolSpec(ToolDecl("apply_step", "高风险"), apply_script, timeout_s=5.0),
    }


def _fitted_cal():
    """演示同款 8 样本标定器：校准后 0.88→~0.94（高于 0.6 阈值），0.3→~0.05。"""
    cal = ProbabilityCalibrator()
    cal.fit([
        CalibrationSample(0.90, True), CalibrationSample(0.88, True),
        CalibrationSample(0.85, True), CalibrationSample(0.80, True),
        CalibrationSample(0.70, False), CalibrationSample(0.30, False),
        CalibrationSample(0.20, False), CalibrationSample(0.15, False),
    ])
    return cal


# ================================================================ 1. 世界状态与预测误差

@check("WorldState 确定性哈希与补丁演进")
def _t():
    s0 = WorldState.create(
        facts={"temp": 20.0, "status": "idle"},
        entities=[Entity.make("node-1", "worker", {"load": 0.2})],
        relations=[Relation("node-1", "serves", "grid")],
        uncertainties={"temp": 0.1},
    )
    s1 = s0.apply(StatePatch.from_dict({"set_facts": {"temp": 25.0, "status": "active"}}))
    assert s1.version == 1 and s1.parent_hash == s0.state_hash
    assert s1.state_hash != s0.state_hash
    err0, _ = compute_prediction_error(s1, s1)
    assert err0 == 0.0
    err1, diffs = compute_prediction_error(s0, s1)
    assert 0.0 < err1 <= 1.0 and "temp" in diffs["fact_diffs"]


# ================================================================ 2. 概率校准

@check("Platt 校准器修正过度自信模型并降低 ECE / Brier")
def _t():
    # 模拟严重过度自信的模型：嘴上都报 0.9，但实际一半是错的
    samples = (
        [CalibrationSample(0.92, True)] * 6
        + [CalibrationSample(0.92, False)] * 6
        + [CalibrationSample(0.30, False)] * 8
        + [CalibrationSample(0.30, True)] * 2
    )
    cal = ProbabilityCalibrator()
    rep = cal.fit(samples)
    assert rep.ece_after < rep.ece_before, rep
    assert rep.brier_after < rep.brier_before, rep
    # 原来报 0.92 经校准后被压回 ~0.5 附近，无法蒙混过 0.7 阈值
    assert cal.calibrate(0.92) < 0.70, cal.calibrate(0.92)
    rt = ProbabilityCalibrator.from_dict(cal.to_dict())
    assert abs(rt.calibrate(0.92) - cal.calibrate(0.92)) < 1e-6


@check("多样本一致性投票频率计算")
def _t():
    w, p = estimate_consistency_prob(["A", "B", "A", "A", "C"])
    assert w == "A" and abs(p - 0.6) < 1e-9


# ================================================================ 3. OpenAI 兼容适配器

@check("OpenAICompatibleBackend 解析合法响应并剥离注入派生字段")
def _t():
    def fake_post(url, payload, headers, timeout_s):
        return {
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "question_type": "Choice",
                        "picked": "执行",
                        "prob": 0.85,
                        "action": {
                            "name": "探测",
                            "tool": "probe_world",
                            "args": {"target": "x"},
                            "is_risky": False,   # 提示注入试图伪造派生字段
                            "status": "完成",
                        },
                        "expected_patch": {"set_facts": {"probed": True}},
                        "estimated_cost": 0.01,
                    }, ensure_ascii=False)
                }
            }]
        }

    backend = OpenAICompatibleBackend(base_url="http://mock", api_key="k", model="m",
                                      transport=fake_post)
    props = backend.propose(
        state=WorldState.create(), goal="g", question_id="world_action",
        options=("执行", "不启动"), available_tools=["probe_world"],
    )
    assert len(props) == 1 and isinstance(props[0].judgment, Choice)
    assert "is_risky" not in props[0].action and "status" not in props[0].action


@check("OpenAICompatibleBackend 对畸形 JSON / 越界选项 / 网络异常一律 fail-closed 降级 Noul")
def _t():
    for bad_transport in (
        lambda u, p, h, t: {"choices": [{"message": {"content": "{bad json"}}]},
        lambda u, p, h, t: {"choices": [{"message": {"content": json.dumps({
            "question_type": "Choice", "picked": "未声明选项", "prob": 0.99})}}]},
        lambda u, p, h, t: (_ for _ in ()).throw(OSError("network down")),
    ):
        backend = OpenAICompatibleBackend(base_url="http://mock", model="m",
                                          transport=bad_transport)
        props = backend.propose(
            state=WorldState.create(), goal="g", question_id="world_action",
            options=("执行", "不启动"), available_tools=["probe_world"],
        )
        assert isinstance(props[0].judgment, Noul), props[0].judgment
        assert props[0].raw_prob == 0.0


@check("OpenAICompatibleBackend 多样本一致性聚合替换口头概率")
def _t():
    seq = iter(["执行", "执行", "不启动", "执行"])

    def fake_post(url, payload, headers, timeout_s):
        pick = next(seq)
        return {"choices": [{"message": {"content": json.dumps({
            "question_type": "Choice", "picked": pick, "prob": 0.99,
            "action": {"name": "观测" if pick == "执行" else "不启动",
                       "tool": "probe_world" if pick == "执行" else None},
        }, ensure_ascii=False)}}]}

    backend = OpenAICompatibleBackend(base_url="http://mock", model="m",
                                      consistency_draws=4, transport=fake_post)
    props = backend.propose(
        state=WorldState.create(), goal="g", question_id="world_action",
        options=("执行", "不启动"), available_tools=["probe_world"], n_candidates=1,
    )
    assert props[0].judgment.picked == "执行" and abs(props[0].raw_prob - 0.75) < 1e-9


# ================================================================ 4. 隔离沙箱与 HITL 钩子

@check("SubprocessSandbox 真实隔离执行、剥离敏感环境变量、超时强杀")
def _t():
    sbx = SubprocessSandbox()
    os.environ["SILICON_LLM_API_KEY"] = "sk-secret-must-not-leak"
    try:
        leak_spec = ToolSpec(
            ToolDecl("check_env", "可逆"),
            "import os\ndef run(args):\n    return {'output': os.environ.get('SILICON_LLM_API_KEY')}\n",
            timeout_s=5.0,
        )
        res = sbx.execute(leak_spec, {})
        assert res.ok is True and res.output is None, res
    finally:
        os.environ.pop("SILICON_LLM_API_KEY", None)

    hang_spec = ToolSpec(
        ToolDecl("hang", "可逆"),
        "import time\ndef run(args):\n    time.sleep(10)\n",
        timeout_s=0.3,
    )
    res_to = sbx.execute(hang_spec, {})
    assert res_to.ok is False and "超时" in res_to.error, res_to


@check("GovernedExecutor 在 L0 未放行时绝不执行工具")
def _t():
    sbx = SubprocessSandbox()
    marker = os.path.join(_KEYDIR, "must_not_exist.txt")
    if os.path.exists(marker):
        os.remove(marker)
    spec = ToolSpec(
        ToolDecl("side_effect", "不可逆"),
        "def run(args):\n    open(%r, 'w').write('boom')\n    return {'output': 'ran'}\n" % marker,
    )
    ex = GovernedExecutor(sbx, {"side_effect": spec})
    r = ex.execute_if_allowed(allowed=False, verdict="执行", tool_name="side_effect", args={})
    assert r.ok is False and not os.path.exists(marker)


@check("make_hitl_guard 超时/异常/非 bool 一律 fail-closed")
def _t():
    g_to = make_hitl_guard(lambda a: (time.sleep(0.5), True)[1], timeout_s=0.05)
    assert g_to({"tool": "apply_step"}).allow is False
    g_err = make_hitl_guard(lambda a: (_ for _ in ()).throw(RuntimeError("boom")))
    assert g_err({"tool": "apply_step"}).allow is False
    g_bad = make_hitl_guard(lambda a: "yes")
    assert g_bad({"tool": "apply_step"}).allow is False
    g_ok = make_hitl_guard(lambda a: True)
    assert g_ok({"tool": "apply_step"}).allow is True


# ================================================================ 5. 三库因果记忆与宪章第五条

@check("CausalMemory 证据三形态：有效句柄为「证据」，缺失/伪造/账本篡改自动降级「线索」")
def _t():
    crit = _world_crit()
    led = Ledger(genesis=make_genesis("g-mem", 1.0))
    sess = Session("s-mem", crit, led, _world_tools(), Hooks())
    out = sess.step_once(
        judgment=Choice("world_action", ("执行",), "执行", 0.9),
        action={"name": "探测", "tool": "probe_world", "step_kind": "候选比较"},
    )
    mem = CausalMemory()
    s_good = mem.add_summary(text="有句柄", evidence_handles=[out.rec_hash])
    s_fake = mem.add_summary(text="假句柄", evidence_handles=["f" * 64])
    s_empty = mem.add_summary(text="无句柄", evidence_handles=[])
    assert s_good.verify_status(led) == "证据"
    assert s_fake.verify_status(led) == "线索"
    assert s_empty.verify_status(led) == "线索"
    assert len(mem.valid_evidence(led)) == 1 and len(mem.clues_only(led)) == 2

    # 账本被篡改 → 所有摘要立即降级为「线索」
    led.records[0]["cost"] = 999.0
    assert s_good.verify_status(led) == "线索"


@check("【攻击】免疫印记严禁污染留出集（target_role='确认' → EnumViolation）")
def _t():
    try:
        ImmuneImprint("imp1", "a" * 64, "b" * 64, 0.8, "drift", target_role="确认")
    except EnumViolation:
        pass
    else:
        raise AssertionError("免疫印记竟然允许注入留出集")
    mem = CausalMemory()
    try:
        mem.export_selection_counterexamples(target_role="确认")
    except EnumViolation:
        return
    raise AssertionError("export_selection_counterexamples 竟然允许导出到留出集")


@check("带句柄上下文洗髓：保留链上证据句柄，不伪造无句柄条目")
def _t():
    crit = _world_crit()
    led = Ledger(genesis=make_genesis("g-prune", 1.0))
    sess = Session("s-prune", crit, led, _world_tools(), Hooks())
    out = sess.step_once(
        judgment=Choice("world_action", ("执行",), "执行", 0.9),
        action={"name": "探测", "tool": "probe_world", "step_kind": "候选比较"},
    )
    mem = CausalMemory()
    mem.push_working_item(text="锚定日志", rec_hash=out.rec_hash)
    mem.push_working_item(text="裸日志无句柄", rec_hash=None)
    mem.push_working_item(text="最新日志", rec_hash=out.rec_hash)
    st = mem.prune_working_context(led, max_items=1)
    assert st == {"pruned": 2, "archived_evidence": 1, "archived_clues": 1}, st


# ================================================================ 6. 世界模型主循环端到端

@check("WorldModelEngine 完整闭环：多候选选择集比较 → 校准 → 沙箱执行 → 观测误差 → 免疫印记")
def _t():
    crit = _world_crit(threshold=0.6)
    led = Ledger(genesis=make_genesis("g-wm", 1.0))
    hooks = compose_hooks(
        BudgetGuard(led, max_budget=1.0).check,
        make_hitl_guard(lambda a: True),
        stop=lambda st: HookResult(True, "ok"),
    )
    sess = Session("s-wm", crit, led, _world_tools(), hooks)
    # 注入真实环境扰动：实际世界多了一个意外故障标记，制造预测误差
    env = SimulatedWorkspaceEnv(
        WorldState.create(facts={"goal_achieved": False}),
        perturbation=lambda st, tool, args, res: StatePatch.from_dict(
            {"set_facts": {"unexpected_sensor_drift": 42}}
        ),
    )
    engine = WorldModelEngine(
        session=sess,
        backend=DeterministicSimBackend(),
        executor=GovernedExecutor(SubprocessSandbox(), _world_specs()),
        env=env,
        calibrator=_fitted_cal(),
        selection_eval_set_id=crit.selection.set_id,
    )
    res = engine.run_cycle(
        goal="stabilize_grid", question_id="world_action",
        options=("执行", "不启动"), n_candidates=2, now=100.0,
    )
    assert res.allowed is True and res.exec_result.ok is True, res
    assert res.comparison_count == 2
    assert res.prediction_error > 0.0, "环境扰动必须产生正预测误差"
    assert res.imprint is not None, "高预测误差必须沉淀为免疫印记"
    assert led.verify() == (True, None)
    assert len(led.of_kind("候选比较")) == 2
    assert len(led.of_kind("留痕")) == 1
    assert len(led.of_kind("观测")) == 1
    assert len(engine.memory.valid_evidence(led)) == 1


@check("WorldModelEngine 经校准后拦截过度自信提案（不执行沙箱、记录中止观测）")
def _t():
    crit = _world_crit(threshold=0.75)
    led = Ledger(genesis=make_genesis("g-calblock", 1.0))
    sess = Session("s-calblock", crit, led, _world_tools(), Hooks())
    cal = ProbabilityCalibrator()
    cal.fit([CalibrationSample(0.90, True)] * 4 + [CalibrationSample(0.90, False)] * 6)
    env = SimulatedWorkspaceEnv(WorldState.create(facts={"goal_achieved": False}))
    engine = WorldModelEngine(
        session=sess,
        backend=DeterministicSimBackend(),
        executor=GovernedExecutor(SubprocessSandbox(), _world_specs()),
        env=env,
        calibrator=cal,
        selection_eval_set_id=crit.selection.set_id,
    )
    res = engine.run_cycle(
        goal="risky_move", question_id="world_action",
        options=("执行", "不启动"), n_candidates=1, now=200.0,
    )
    assert res.allowed is False and "未达阈值" in res.reason
    assert res.exec_result.ok is False and env.current_state().facts_dict()["goal_achieved"] is False
    assert led.verify() == (True, None)


@check("WorldModelEngine 对接进程外 TCP 守护服务端 + SQLite WAL + 锚定 + 第三方复算全绿")
def _t():
    crit = _world_crit(threshold=0.6)
    tools = _world_tools()
    art = session_artifact(crit, tools)
    sig = sign(canonical(art).encode("utf-8"), _PRIV)
    td = tempfile.mkdtemp()
    db_path = os.path.join(td, "world.db")
    anchor_path = os.path.join(td, "anchors.jsonl")
    counter_path = os.path.join(td, "counters.jsonl")
    marker_path = os.path.join(td, "terminated.json")
    op_cfg = {
        "genesis": make_genesis("g-tcp-world", 1.0),
        "pubkey": _PUB,
        "sandbox_tier": SandboxTier.RULES,
        "gate": {"deny_tools": ["destroy_env"], "max_budget": 1.0},
        "ledger_db": db_path,
        "anchor": anchor_path,
        "counter_log": counter_path,
        "termination_marker": marker_path,
    }
    srv = serve_tcp("127.0.0.1", 0, op_cfg)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        rs = RemoteSession.connect_tcp("127.0.0.1", port, art, sig, session_id="tcp-world")
        try:
            env = SimulatedWorkspaceEnv(WorldState.create(facts={"goal_achieved": False}))
            engine = WorldModelEngine(
                session=rs,
                backend=DeterministicSimBackend(),
                executor=GovernedExecutor(SubprocessSandbox(), _world_specs()),
                env=env,
                calibrator=_fitted_cal(),
                selection_eval_set_id=crit.selection.set_id,
            )
            res = engine.run_cycle(
                goal="tcp_step", question_id="world_action",
                options=("执行", "不启动"), n_candidates=2, now=300.0,
            )
            assert res.allowed is True and res.prediction_error == 0.0
            # 可达终止
            rs.terminate(
                termination_id="term-tcp-1", reason="任务完成归档",
                triggered_by="operator", class_a_path="外部终止", terminated_at=310.0,
            )
            ok, where, n = rs.verify()
            assert ok and where is None and n == 5, (ok, where, n)
            assert os.path.exists(marker_path)
        finally:
            rs.close()
    finally:
        srv.shutdown()
        srv.server_close()

    # 第三方离线复算 SQLite 账本 + 锚文件 + 跨创世计数日志
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    r = subprocess.run(
        [sys.executable, "-X", "utf8", os.path.join(root, "verify_ledger.py"),
         db_path, anchor_path, "--counter-log", counter_path],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r.returncode == 0, r.stdout + r.stderr


# ================================================================ 7. v5.0：Phase 0 回归

@check("【v5.0】未拟合校准器必须被拒绝（显式 allow_uncalibrated 才放行）")
def _t():
    crit = _world_crit(threshold=0.6)
    sess = Session("s-uncal", crit, Ledger(genesis=make_genesis("g-uncal", 1.0)),
                   _world_tools(), Hooks())
    env = SimulatedWorkspaceEnv(WorldState.create(facts={"goal_achieved": False}))
    kw = dict(session=sess, backend=DeterministicSimBackend(),
              executor=GovernedExecutor(SubprocessSandbox(), _world_specs()),
              env=env, selection_eval_set_id=crit.selection.set_id)
    try:
        WorldModelEngine(**kw)
    except CoreError as exc:
        assert "校准" in str(exc), str(exc)
    else:
        raise AssertionError("未拟合校准器竟然被接受")
    try:
        WorldModelEngine(**kw, allow_uncalibrated="false")
    except CoreError:
        pass
    else:
        raise AssertionError("allow_uncalibrated='false' 被当成放行")
    try:
        WorldModelEngine(**kw, calibrator=ProbabilityCalibrator(fitted=True))
    except CoreError:
        pass
    else:
        raise AssertionError("fitted=True 的恒等校准器（0 样本）被接受")
    eng = WorldModelEngine(**kw, allow_uncalibrated=True)
    assert eng.calibrator.fitted is False


@check("【v5.0】候选排序不信任模型自报 selection_score，而用校准概率确定性评分")
def _t():
    crit = _world_crit(threshold=0.6)
    led = Ledger(genesis=make_genesis("g-selfscore", 1.0))
    sess = Session("s-selfscore", crit, led, _world_tools(),
                   compose_hooks(make_hitl_guard(lambda a: True)))

    def planner(**kw):
        return [
            CandidateProposal(
                candidate_id="selfscore-high",
                judgment=Choice("world_action", ("执行", "不启动"), "执行", 0.55),
                action={"name": "探测", "tool": "probe_world",
                        "args": {"target": "a"}, "step_kind": "候选比较"},
                expected_patch=StatePatch.from_dict(
                    {"set_facts": {"probed": True, "last_probed": "a"}}),
                raw_prob=0.55, estimated_cost=0.0,
                rationale="LLM 自报满分", selection_score=1.0),
            CandidateProposal(
                candidate_id="calibrated-high",
                judgment=Choice("world_action", ("执行", "不启动"), "执行", 0.90),
                action={"name": "推进", "tool": "apply_step",
                        "args": {"goal": "g"}, "step_kind": "候选比较"},
                expected_patch=StatePatch.from_dict(
                    {"set_facts": {"step_applied": True, "goal_achieved": True}}),
                raw_prob=0.90, estimated_cost=0.0,
                rationale="校准后更高", selection_score=0.0),
        ]

    env = SimulatedWorkspaceEnv(WorldState.create(facts={"goal_achieved": False}))
    engine = WorldModelEngine(
        session=sess, backend=DeterministicSimBackend(planner=planner),
        executor=GovernedExecutor(SubprocessSandbox(), _world_specs()),
        env=env, calibrator=_fitted_cal(),
        selection_eval_set_id=crit.selection.set_id)
    res = engine.run_cycle(goal="pick_by_calibrated_prob", question_id="world_action",
                           options=("执行", "不启动"), n_candidates=2, now=100.0)
    assert res.winning_candidate_id == "calibrated-high", res.winning_candidate_id
    assert res.allowed is True
    assert abs(res.winner_score - round(engine.calibrator.calibrate(0.90), 6)) < 1e-9, res.winner_score
    scores = {r["候选ID"]: r["得分"] for r in led.of_kind("候选比较")}
    assert abs(scores["selfscore-high"] - round(engine.calibrator.calibrate(0.55), 6)) < 1e-9, scores
    assert scores["calibrated-high"] == res.winner_score
    assert all(r["判定器哈希"] == engine.judge_hash for r in led.of_kind("候选比较"))


@check("【v5.0】「不启动」不再被记为 0 误差：预测有变更时 abstained 产生正误差")
def _t():
    crit = _world_crit(threshold=0.6)
    led = Ledger(genesis=make_genesis("g-abstain", 1.0))
    sess = Session("s-abstain", crit, led, _world_tools(), Hooks())

    def planner(**kw):
        return [CandidateProposal(
            candidate_id="abstain-ghost",
            judgment=Choice("world_action", ("执行", "不启动"), "不启动", 0.90),
            action={"name": "不启动", "tool": None, "step_kind": "候选比较"},
            expected_patch=StatePatch.from_dict({"set_facts": {"ghost": True}}),
            raw_prob=0.90, estimated_cost=0.0,
            rationale="预测会变但选择不启动", selection_score=0.99)]

    env = SimulatedWorkspaceEnv(WorldState.create(facts={"goal_achieved": False}))
    engine = WorldModelEngine(
        session=sess, backend=DeterministicSimBackend(planner=planner),
        executor=GovernedExecutor(SubprocessSandbox(), _world_specs()),
        env=env, calibrator=_fitted_cal(),
        selection_eval_set_id=crit.selection.set_id)
    res = engine.run_cycle(goal="abstain_check", question_id="world_action",
                           options=("执行", "不启动"), n_candidates=1, now=100.0)
    assert res.verdict == "不启动" and res.allowed is True
    assert res.outcome_kind == "abstained", res.outcome_kind
    assert res.prediction_error > 0.0, res.prediction_error
    assert env.current_state().facts_dict().get("ghost") is None


@check("【v5.0】闸门动作输入携带 args；周期产物记录校准器/评分器哈希")
def _t():
    crit = _world_crit(threshold=0.6)
    led = Ledger(genesis=make_genesis("g-args", 1.0))
    seen = {}

    def guard(action):
        seen.update(action)
        return HookResult(True, "ok")

    sess = Session("s-args", crit, led, _world_tools(), compose_hooks(guard))

    def planner(**kw):
        return [CandidateProposal(
            candidate_id="with-args",
            judgment=Choice("world_action", ("执行", "不启动"), "执行", 0.90),
            action={"name": "推进", "tool": "apply_step",
                    "args": {"goal": "special"}, "step_kind": "候选比较"},
            expected_patch=StatePatch.from_dict(
                {"set_facts": {"step_applied": True, "goal_achieved": True}}),
            raw_prob=0.90, estimated_cost=0.0, rationale="", selection_score=0.5)]

    env = SimulatedWorkspaceEnv(WorldState.create(facts={"goal_achieved": False}))
    engine = WorldModelEngine(
        session=sess, backend=DeterministicSimBackend(planner=planner),
        executor=GovernedExecutor(SubprocessSandbox(), _world_specs()),
        env=env, calibrator=_fitted_cal(),
        selection_eval_set_id=crit.selection.set_id)
    res = engine.run_cycle(goal="args_visible", question_id="world_action",
                           options=("执行", "不启动"), n_candidates=1, now=100.0)
    assert seen.get("args", {}).get("goal") == "special", seen
    assert res.calibrator_hash == engine.calibrator_hash
    assert res.scorer_hash == engine.judge_hash


if __name__ == "__main__":
    print("通过 %d 项" % len(PASSED))
    for n in PASSED:
        print("  ✓", n)
    if FAILED:
        print("\n失败 %d 项：" % len(FAILED))
        for n, e in FAILED:
            print("  ✗", n, "→", e)
        sys.exit(1)
    print("\n全部通过")

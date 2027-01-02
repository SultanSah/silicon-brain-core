# -*- coding: utf-8 -*-
"""对抗性探针（v2）：用新 API 复打，看修复是否真的拦住。"""
import copy, json, socket, sqlite3, sys, os, subprocess, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from silicon_core import (Authority, CoreError, EnumViolation,
                          FieldNotDerived, Ledger, SetNotRegistered, ToolDecl,
                          ToolNotDeclared, ToolRegistry, canonical, digest,
                          make_change_record, make_genesis,
                          make_observation_record, make_record,
                          make_window_record)
from silicon_core.trust import (AnchorLog, HoldoutCounterLog, TrustError,
                                TrustRoot, find_openssl, session_artifact, sign)
from silicon_core.remote import RemoteSession, serve_tcp
from silicon_world.memory import ImmuneImprint
from silicon_core.criterion import CriterionPlugin, DataCriterion, EvalCounters, EvalSet
from silicon_core.governance import (BudgetGuard, Hooks, HookResult, Objection,
                                     PublicWindow, compose_hooks)
from silicon_core.judgment import Choice
from silicon_core.session import Session, run_loop
from silicon_core.storage import SQLiteLedgerStore

def crit():
    return CriterionPlugin(
        name="c", version="1.0",
        selection=EvalSet("sel", "择优", ("a",), lambda s: float(s.get("x", 0))),
        holdout=EvalSet("hold", "确认", ("h1",), lambda s: float(s.get("x", 0))),
        calibration=EvalSet("cal", "标定", ("c1",), lambda s: float(s.get("x", 0))),
        thresholds={"q": 0.5},
        counters=EvalCounters(limit=3),
    )

def tools():
    t = ToolRegistry()
    t.declare(ToolDecl("read", "可逆"))
    t.declare(ToolDecl("rm", "不可逆"))
    return t

def auth(c=None, t=None):
    return Authority._mint(c or crit(), t or tools())


def base(**over):
    """基线不得含派生字段（status / is_risky / eval_set_role），且必须声明工具——
    否则攻击会在到达目标守卫之前就因无关原因抛错，造成假阳性。
    （这个坑本项目踩过两次：探针曾把假阳性算成「拦住」。）"""
    b = dict(turn=0, step=1, question_type="Choice", question_id="q", choice="甲",
             action="act", tool="read", duration=0.0, cost=0.0,
             eval_set_id=None, score=None, step_kind="候选比较",
             judgment_hash="0" * 64)
    b.update(over)
    return b

print("=" * 62)
print("对抗性探针 v2")
print("=" * 62)
blocked = 0
total = 0

def report(name, blocked_flag, detail):
    global blocked, total
    total += 1
    if blocked_flag:
        blocked += 1
    print("  %s %s: %s" % ("✓ 拦住" if blocked_flag else "✗ 得逞", name, detail))


def expect(name, exc_types, fn, *a, **kw):
    """断言抛出**指定类型**的异常。抛别的异常算失败——那说明攻击在到达
    目标守卫之前就因无关原因失败了，是假阳性。"""
    global blocked, total
    total += 1
    try:
        fn(*a, **kw)
    except exc_types as e:
        blocked += 1
        print("  ✓ 拦住 %s: %s: %s" % (name, type(e).__name__, e))
        return
    except Exception as e:  # noqa: BLE001
        print("  ✗ 假阳性 %s: 抛了 %s（不是目标守卫）: %s"
              % (name, type(e).__name__, e))
        return
    print("  ✗ 得逞 %s: 守卫未拦住" % name)

# 攻击 1：未登记的 eval_set_id
expect("未登记 eval_set_id", SetNotRegistered,
       make_record, authority=auth(), gate_allowed=True,
       **base(eval_set_id="我编的集合ID", score=0.99))

# 攻击 2：自报 is_risky=False
expect("自报 is_risky=False", FieldNotDerived,
       make_record, authority=auth(), gate_allowed=True,
       **base(tool="rm", is_risky=False))

# 攻击 3：未声明的工具
expect("未声明工具", ToolNotDeclared,
       make_record, authority=auth(), gate_allowed=True,
       **base(tool="没声明的工具"))

# 攻击 4：把不可逆动作伪装成可逆，绕过钩子
s = Session("s", crit(), Ledger(genesis="g"), tools(), Hooks())
outs = run_loop(s, steps=[{"judgment": Choice("q", ("删",), "删", 0.9),
                           "action": {"name": "删除", "tool": "rm",
                                      "step_kind": "候选比较"}}])
report("伪装 is_risky 绕过钩子", not outs[0].allowed,
       "钩子结论 allow=%s" % outs[0].allowed)

# 攻击 5：留出集得分进入候选比较
c = crit()
expect("留出集进选择步骤", EnumViolation,
       make_record, authority=auth(c), gate_allowed=True,
       **base(eval_set_id=c.holdout.set_id, score=0.99, step_kind="候选比较"))

# 攻击 6：窗口生效后补交反对，replay 是否检出
led = Ledger(genesis=make_genesis("g", 1.0))
led.append(make_record(authority=auth(), gate_allowed=True, **base()))
led.append(make_change_record(change_hash="H1", field_path="th.x",
                              old_value="0.5", new_value="0.9", proposed_at=0.0))
w = PublicWindow(led, "H1")
w.close(now=10.0)
# 证据必须是链上「做过的事」的记录（红队 A01/A02：窗口结果与反对记录自身不能当证据）
w.submit(Objection("th.x", "H1", "alice", "ev", led.of_kind("留痕")[0]["rec_hash"]))
ok, where = w.replay()
report("事后补交反对的漏检", not ok, "replay ok=%s where=%s" % (ok, where))


# 攻击 7：会话中途换掉判据对象（指纹不变、评分函数不同）
_kd = tempfile.mkdtemp()
_priv, _pub = os.path.join(_kd, "k.pem"), os.path.join(_kd, "k.pub")
_ossl = find_openssl()
subprocess.run([_ossl, "genpkey", "-algorithm", "ed25519", "-out", _priv],
               check=True, capture_output=True)
subprocess.run([_ossl, "pkey", "-in", _priv, "-pubout", "-out", _pub],
               check=True, capture_output=True)
_c = crit()
_t = tools()
_art = session_artifact(_c, _t)
_tr = TrustRoot(_pub, _art, sign(canonical(_art).encode("utf-8"), _priv))
_c2 = CriterionPlugin(
    name=_c.name, version=_c.version,
    selection=EvalSet("sel", "择优", ("a",), lambda s: float(s.get("x", 0))),
    holdout=EvalSet("hold", "确认", ("h1",), lambda s: float(s.get("x", 0))),
    calibration=EvalSet("cal", "标定", ("c1",), lambda s: float(s.get("x", 0))),
    thresholds=dict(_c.thresholds, q=0.99), counters=EvalCounters(limit=3),
)
assert _c2.as_plugin().pid != _c.as_plugin().pid, "前提：改阈值后载荷不同"
_t2 = ToolRegistry()
_t2.declare(ToolDecl("rm", "可逆"))

_s7 = Session("s", _c, Ledger(genesis="g"), _t, Hooks(), trust=_tr)
expect("直接替换会话的判据", CoreError, setattr, _s7, "criterion", _c2)
expect("直接替换会话的工具表", CoreError, setattr, _s7, "tools", _t2)

_s8 = Session("s", _c, Ledger(genesis="g"), _t, Hooks(), trust=_tr)
object.__setattr__(_s8, "criterion", _c2)
_s8.pin.pins[_c2.name] = _c2.as_plugin().pid   # 攻击者连钉住的 pid 一起改
expect("绕过冻结换判据（改阈值）", TrustError, _s8.step_once,
       judgment=Choice("q", ("甲",), "甲", 0.9),
       action={"name": "x", "tool": "read", "step_kind": "候选比较"})

_s9 = Session("s", _c, Ledger(genesis="g"), _t, Hooks(), trust=_tr)
object.__setattr__(_s9, "tools", _t2)
expect("绕过冻结换工具表（rm 报成可逆）", TrustError, _s9.step_once,
       judgment=Choice("q", ("删",), "删", 0.9),
       action={"name": "删除", "tool": "rm", "step_kind": "候选比较"})

# 攻击：无证据的反对冻结窗口（零成本 DoS）
_wled = Ledger(genesis=make_genesis("g", 1.0))
_wled.append(make_change_record(change_hash="H1", field_path="th.x",
                                old_value="0.5", new_value="0.9", proposed_at=0.0))
_w = PublicWindow(_wled, "H1")
_w.submit(Objection("th.x", "H1", "alice", "ev", ""))
_outcome = _w.close(now=10.0)
report("无证据反对冻结窗口", _outcome == "生效", "close=%s" % _outcome)

# 攻击 8：截断链尾，锚是否检出
_led = Ledger(genesis="g")
_led.append(make_record(authority=auth(), gate_allowed=True, **base()))
_log = AnchorLog(os.path.join(_kd, "anchor1.jsonl"))
_log.append(_led, session_id="s", criterion_pid="p", signed=True,
            pubkey_fp=_tr.pubkey_fp)
_led.records.pop()
_ok, _why = _log.verify(_led)
report("截断链尾", not _ok, "锚 verify ok=%s why=%s" % (_ok, _why))

# 攻击 9：重写最后一条并重算链哈希（链自校验会通过），锚是否检出
_led2 = Ledger(genesis="g")
_led2.append(make_record(authority=auth(), gate_allowed=True, **base()))
_log2 = AnchorLog(os.path.join(_kd, "anchor2.jsonl"))
_log2.append(_led2, session_id="s", criterion_pid="p", signed=True,
             pubkey_fp=_tr.pubkey_fp)
_e = _led2.records[-1]
_e["cost"] = 999.0
_e["rec_hash"] = digest({k: v for k, v in _e.items() if k not in _led2._CHAIN_KEYS})
_e["chain_hash"] = digest({"prev": _e["prev_hash"], "rec": _e["rec_hash"]})
_chain_ok = _led2.verify()[0]
_ok2, _why2 = _log2.verify(_led2)
report("重写尾部并重算（链自校验%s）" % ("通过" if _chain_ok else "未通过"),
       not _ok2, "锚 verify ok=%s why=%s" % (_ok2, _why2))

# 攻击 10（v4.1）：预测与观测状态哈希不同却自报零误差
expect("伪造零预测误差（哈希不等报 error=0）", EnumViolation,
       make_observation_record,
       action_rec_hash="a" * 64, prior_state_hash="1" * 64,
       predicted_state_hash="2" * 64, observed_state_hash="3" * 64,
       prediction_error=0.0, exec_ok=True, observed_at=1.0)

# 攻击 11（v4.1）：跨重新创世 + 换新账本 + 改名试图重置留出集确认计数
_clog = HoldoutCounterLog(os.path.join(_kd, "probe_counters.jsonl"))
_pc1 = CriterionPlugin(
    name="c1", version="1.0",
    selection=EvalSet("s1", "择优", ("a",), lambda s: 0.0),
    holdout=EvalSet("h1", "确认", ("hold-x",), lambda s: 0.0),
    calibration=EvalSet("k1", "标定", ("c1",), lambda s: 0.0),
    thresholds={"q": 0.5}, counters=EvalCounters(limit=1),
)
_ps1 = Session("ps1", _pc1, Ledger(genesis=make_genesis("g-old", 1.0)),
               tools(), Hooks(), counter_log=_clog)
_ps1.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
               action={"name": "确1", "tool": "read", "eval_set_id": _pc1.holdout.set_id,
                       "score": 0.9, "step_kind": "一次性确认"})
_pc2 = CriterionPlugin(
    name="c2", version="2.0",
    selection=EvalSet("s2", "择优", ("a",), lambda s: 0.0),
    holdout=EvalSet("h-renamed", "确认", ("hold-x",), lambda s: 0.0),
    calibration=EvalSet("k2", "标定", ("c1",), lambda s: 0.0),
    thresholds={"q": 0.5}, counters=EvalCounters(limit=1),
)
_ps2 = Session("ps2", _pc2, Ledger(genesis=make_genesis("g-new", 1.0)),
               tools(), Hooks(), counter_log=_clog)
expect("跨重新创世重置留出集计数", CoreError, _ps2.step_once,
       judgment=Choice("q", ("甲",), "甲", 0.9),
       action={"name": "确2", "tool": "read", "eval_set_id": _pc2.holdout.set_id,
               "score": 0.9, "step_kind": "一次性确认"})

# 攻击 12（v4.1）：谱系终止后试图继续裁决写入
_ts = Session("ts", crit(), Ledger(genesis=make_genesis("g-term", 1.0)), tools(), Hooks())
_ts.terminate(termination_id="pt1", reason="封存", triggered_by="op",
              class_a_path="外部终止", terminated_at=1.0)
expect("终止后继续写入裁决", CoreError, _ts.step_once,
       judgment=Choice("q", ("甲",), "甲", 0.9),
       action={"name": "越权", "tool": "read", "step_kind": "候选比较"})

# 攻击 13（v4.1）：客户端试图向运维方锁定配置的服务端发送 op="config" 替换公钥
_rs = RemoteSession(_art, sign(canonical(_art).encode("utf-8"), _priv),
                    {"genesis": make_genesis("g-r", 1.0), "pubkey": _pub,
                     "gate": {"deny_tools": ["rm"]}})
try:
    expect("客户端覆盖进程外服务端锁定配置", CoreError, _rs._req,
           {"op": "config", "config": {"genesis": "fake", "pubkey": _pub}})
finally:
    _rs.close()

# 攻击 14（L2 记忆层）：免疫印记试图污染留出集
expect("免疫印记污染留出集", EnumViolation, ImmuneImprint,
       "imp-evil", "a" * 64, "b" * 64, 0.9, "drift", "确认")

# 攻击 15（v5.0/F1）：客户端回填 proposed_at / now 试图零等待关闭公开窗口
_rs2 = RemoteSession(_art, sign(canonical(_art).encode("utf-8"), _priv),
                     {"genesis": make_genesis("g-time", 3600.0), "pubkey": _pub,
                      "gate": {}})
try:
    _rs2.propose_change(change_hash="H-T", field_path="th.q",
                        old_value="0.5", new_value="0.2", proposed_at=0.0)
    _rs2.window_open("H-T")
    expect("公开窗口时间回填（proposed_at/now）", CoreError,
           _rs2.window_close, "H-T", now=5.0)
finally:
    _rs2.close()

# 攻击 16（v5.0/F2）：负成本 / 双来源成本绕过预算
expect("负成本记录写入", EnumViolation, make_record, authority=auth(),
       gate_allowed=True, **base(cost=-1.0))
_bled = Ledger(genesis=make_genesis("g-bud-probe", 1.0))
_bhooks = compose_hooks(BudgetGuard(_bled, max_budget=0.05).check)
_bs = Session("s-bud-probe", crit(), _bled, tools(), _bhooks)
_b1 = _bs.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "步0", "tool": "rm", "step_kind": "候选比较", "cost": 0},
                    cost=-1000.0)
_b2 = _bs.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "步2", "tool": "rm", "step_kind": "候选比较", "cost": 500},
                    cost=0.0)
report("负成本/双来源成本绕过预算", _b2.allowed is False,
       "记录 cost=%r, 第二步 allowed=%s" % (_bled.of_kind("留痕")[0]["cost"], _b2.allowed))

# 攻击 17（v5.0/F3）：篡改 SQLite 索引列后 verify 仍通过、留出集额度被重置
_kc = crit()
_kdb = os.path.join(_kd, "probe_index_tamper.db")
_store = SQLiteLedgerStore(_kdb, genesis=make_genesis("g-idx-probe", 1.0))
try:
    _ks = Session("s-idx-probe", _kc, _store, tools(), Hooks())
    _ks.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                  action={"name": "确认", "tool": "read",
                          "eval_set_id": _kc.holdout.set_id,
                          "score": 0.9, "step_kind": "一次性确认"})
    _conn = sqlite3.connect(_kdb)
    _conn.execute("UPDATE ledger_records SET eval_set_role='择优', eval_set_id='x' WHERE seq=0")
    _conn.commit()
    _conn.close()
    _ok, _where = _store.verify()
    report("SQLite 索引列篡改后 verify 仍通过", not _ok, "verify=%r where=%r" % (_ok, _where))
finally:
    _store.close()

# 攻击 18（v5.0/F5）：may_stop 语义反转（禁止停止反而结束循环）
_ms = Session("s-ms", crit(), Ledger(genesis=make_genesis("g-ms", 1.0)), tools(),
              Hooks(stop=lambda st: HookResult(False, "禁止停止")))
_ms_step = [{"judgment": Choice("q", ("甲",), "甲", 0.9),
             "action": {"name": "读", "tool": "read", "step_kind": "候选比较"}}]
_ms_out = run_loop(_ms, steps=_ms_step, max_turns=3)
report("may_stop 语义反转（禁止停止却提前结束）", len(_ms_out) == 3,
       "禁止停止时执行了 %d 轮" % len(_ms_out))

# 攻击 19（v5.0/F6）：终止后仍写反对 / 窗口记录
_pt = Session("s-pt-probe", crit(), Ledger(genesis=make_genesis("g-pt-probe", 1.0)),
              tools(), Hooks())
_pt_ev = _pt.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                       action={"name": "读", "tool": "read", "step_kind": "候选比较"}).rec_hash
_pt.propose_change(change_hash="H-PT", field_path="th.q", old_value="0.5", new_value="0.2")
_wpt = PublicWindow(_pt.ledger, "H-PT")
_pt.terminate(termination_id="pt-probe", reason="封存", triggered_by="op",
              class_a_path="外部终止", terminated_at=1.0)
expect("终止后写入反对记录", CoreError, _wpt.submit,
       Objection("th.q", "H-PT", "alice", "ev", _pt_ev))

# 攻击 20（v5.0/F8）：TCP 重连丢账本 / 锚冲突
_tcp_anchor = os.path.join(_kd, "probe_tcp_shared.jsonl")
_srv = serve_tcp("127.0.0.1", 0, {"genesis": make_genesis("g-tcp-probe", 1.0),
                                   "pubkey": _pub, "gate": {"deny_tools": ["rm"]},
                                   "anchor": _tcp_anchor})
_port = _srv.server_address[1]
threading.Thread(target=_srv.serve_forever, daemon=True).start()
try:
    _r1 = RemoteSession.connect_tcp("127.0.0.1", _port, _art,
                                    sign(canonical(_art).encode("utf-8"), _priv))
    try:
        _r1.step({"type": "Choice", "question_id": "q", "options": ["甲"],
                  "picked": "甲", "prob": 0.9},
                 {"name": "读", "tool": "read", "step_kind": "候选比较"})
        _n1 = _r1.verify()[2]
    finally:
        _r1.close()
    _raw = socket.create_connection(("127.0.0.1", _port), timeout=5)
    try:
        _rf = _raw.makefile("rw", encoding="utf-8", newline="\n")
        _rf.write(json.dumps({"op": "verify"}) + "\n")
        _rf.flush()
        _raw_resp = json.loads(_rf.readline() or "{}")
    finally:
        _raw.close()
    _raw_rejected = (not _raw_resp.get("ok")) and ("attach" in str(_raw_resp.get("error", "")))
    try:
        _r2 = RemoteSession.connect_tcp("127.0.0.1", _port, _art,
                                        sign(canonical(_art).encode("utf-8"), _priv))
    except CoreError as e:
        _rejected = "已 attach" in str(e)
        _r2 = None
    else:
        _rejected = False
    if _r2 is not None:
        _r2.close()
    report("TCP 重连丢账本/锚冲突/未 attach 复用会话",
           _n1 == 1 and _rejected and _raw_rejected,
           "first_len=%s, reconnect_rejected=%s, no_attach_rejected=%s"
           % (_n1, _rejected, _raw_rejected))
finally:
    _srv.shutdown()
    _srv.server_close()

# 攻击 21（v5.0/F7）：畸形判据产物（holdout 角色改成择优）绕过留出集隔离
_bad_art = copy.deepcopy(_art)
_bad_art["criterion"]["payload"]["sets"]["holdout"]["role"] = "择优"
expect("畸形判据产物（holdout 角色=择优）", CoreError,
       DataCriterion.from_artifact, _bad_art)

# 假阳性计数：抛了异常但不是目标守卫的，也算失败
print("\n拦住 %d / %d（假阳性与得逞都算失败）" % (blocked, total))
sys.exit(0 if blocked == total else 1)

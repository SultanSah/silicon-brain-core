# -*- coding: utf-8 -*-
"""核心自检。每条硬约束都有一个能失败的测试。

运行：python3 tests/test_core.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Windows 默认 GBK/cp1252 控制台无法编码 ✓：替换为 ?，不让汇总打印影响退出码。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from silicon_core import (  # noqa: E402
    Authority, CLASS_A_PATHS, CoreError, EnumViolation, FieldMissing,
    FieldNotDerived, Ledger, Pin, PinViolation, Plugin, PluginRegistry,
    SetNotRegistered, STEP_KINDS, ToolDecl, ToolNotDeclared, ToolRegistry,
    digest, make_change_record, make_comparison_record, make_genesis,
    make_observation_record, make_record, make_termination_record,
    make_window_record, parse_genesis,
)
from silicon_core.criterion import (CriterionPlugin, DataCriterion,  # noqa: E402
                                     EvalCounters, EvalSet)
from silicon_core.governance import (BudgetGuard, Hooks, HookResult,  # noqa: E402
                                     Objection, PublicWindow, SandboxTier,
                                     compose_hooks)
from silicon_core.judgment import Choice, Noul, Score, freeze  # noqa: E402
from silicon_core.session import Session, run_loop  # noqa: E402
from silicon_core.storage import SQLiteLedgerStore  # noqa: E402
from silicon_core.remote import RemoteSession, serve_tcp  # noqa: E402
from silicon_core.trust import (AnchorLog, HoldoutCounterLog, TrustError,  # noqa: E402
                                TrustRoot, find_openssl, session_artifact, sign)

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


def _sc(v):
    return lambda s: float(s.get(v, 0.0))


def _crit(limit=2, version="1.0", thresholds=None):
    return CriterionPlugin(
        name="c", version=version,
        selection=EvalSet("sel", "择优", ("a", "b"), _sc("x")),
        holdout=EvalSet("hold", "确认", ("h1", "h2"), _sc("y")),
        calibration=EvalSet("cal", "标定", ("c1",), _sc("z")),
        resolution={50: (14.0, 0.5), 480: (6.0, 0.8)},
        # 阈值登记在判据插件里；未登记的 question_id 一律 fail-closed
        thresholds=thresholds if thresholds is not None else {
            "q": 0.5, "q1": 0.5, "q2": 0.5, "读哪些文件": 0.5,
            "可以安全运行吗": 0.5, "值得继续吗": 0.0,
        },
        counters=EvalCounters(limit=limit),
    )


def _tools():
    t = ToolRegistry()
    t.declare(ToolDecl("read", "可逆"))
    t.declare(ToolDecl("rm", "不可逆"))
    return t


def _auth(criterion=None, tools=None):
    """授权对象——只能由 Session 铸造，这里为测试便利直接铸造。"""
    return Authority._mint(criterion or _crit(), tools or _tools())


def _rec(**over):
    """基线记录。status / is_risky / eval_set_role 都是派生字段，不得出现。
    非「不启动」的动作必须声明工具（否则无法判定风险，fail-closed）。"""
    base = dict(
        turn=0, step=1, question_type="Choice", question_id="q1", choice="甲",
        action="act", tool="read", duration=0.1, cost=0.01,
        eval_set_id=None, score=None, step_kind="候选比较",
        judgment_hash="0" * 64,
    )
    base.update(over)
    return base


def _mk(criterion=None, tools=None, gate_allowed=True, **over):
    """构造一条合法记录（默认 gate 放行）。"""
    return make_record(authority=_auth(criterion, tools),
                       gate_allowed=gate_allowed, **_rec(**over))


def _ev_ledger(lower_bound=1.0):
    """带一条留痕记录的结构化账本——反对的证据必须是链上某条记录的 rec_hash。"""
    led = Ledger(genesis=make_genesis("g", lower_bound))
    rec = _mk()
    led.append(rec)
    return led, rec["rec_hash"]


def _window(led=None, change_hash="H1", fields=("th.x",), lower_bound=1.0,
            opened_at=0.0):
    """按 v3.0 机制开启窗口：创世记录登记下界锚，变更记录入链，锚全部由链派生。"""
    if led is None:
        led = Ledger(genesis=make_genesis("g", lower_bound))
    for fp in fields:
        led.append(make_change_record(change_hash=change_hash, field_path=fp,
                                      old_value="0.5", new_value="0.9",
                                      proposed_at=opened_at))
    return PublicWindow(led, change_hash)


# ================================================================ 记录

@check("缺必填字段 → 写不进去")
def _t():
    kw = _rec()
    del kw["cost"]
    try:
        make_record(authority=_auth(_crit(), _tools()), gate_allowed=True, **kw)
    except FieldMissing:
        return
    raise AssertionError("缺 cost 竟然写进去了")


@check("eval_set_role 不得自填")
def _t():
    try:
        make_record(authority=_auth(_crit(), _tools()), **_rec(eval_set_role="择优"))
    except FieldNotDerived:
        return
    raise AssertionError("派生字段被自填却未拒绝")


@check("status 不得自填（由闸门结论派生）")
def _t():
    try:
        make_record(authority=_auth(_crit(), _tools()), gate_allowed=True, **_rec(status="完成"))
    except FieldNotDerived:
        return
    raise AssertionError("status 被自填却未拒绝")


@check("status 须由 gate_allowed 得出")
def _t():
    try:
        make_record(authority=_auth(_crit(), _tools()), **_rec())
    except FieldNotDerived:
        return
    raise AssertionError("未提供 gate_allowed 却未拒绝")


@check("被拦下的动作记为中止，不得记为完成")
def _t():
    r = _mk(gate_allowed=False)
    assert r["status"] == "中止", r["status"]


@check("窗口记录：生效必须有零个成立反对")
def _t():
    try:
        make_window_record(change_hash="h", change_fields=["a"], opened_at=0.0,
                           closed_at=1.0, standing_count=2, outcome="生效")
    except EnumViolation:
        return
    raise AssertionError("有成立反对却记为生效")


@check("窗口记录：关闭时刻不得早于开启时刻")
def _t():
    try:
        make_window_record(change_hash="h", change_fields=["a"], opened_at=5.0,
                           closed_at=1.0, standing_count=0, outcome="生效")
    except EnumViolation:
        return
    raise AssertionError("关闭早于开启却未拒绝")


@check("is_risky 不得自填")
def _t():
    try:
        make_record(authority=_auth(_crit(), _tools()), **_rec(is_risky=False))
    except FieldNotDerived:
        return
    raise AssertionError("is_risky 被自填却未拒绝")


@check("is_risky 由工具声明派生")
def _t():
    r = _mk(tool="rm")
    assert r["is_risky"] is True, r["is_risky"]
    r2 = _mk(tool="read")
    assert r2["is_risky"] is False, r2["is_risky"]


@check("【攻击】tool=None 不得绕过风险派生")
def _t():
    try:
        _mk(tool=None)
    except ToolNotDeclared:
        return
    raise AssertionError("tool=None 绕过了风险派生")


@check("【攻击】伪造 Authority 不得成功")
def _t():
    try:
        Authority(criterion=_crit(), tools=_tools())
    except CoreError:
        return
    raise AssertionError("伪造 Authority 成功了")


@check("【攻击】账本内容篡改必须被 verify 检出")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    r = led.records[0]
    assert r["status"] == "完成"
    r["status"] = "中止"          # 真正的篡改：改内容，不重算哈希
    ok, where = led.verify()
    assert ok is False and where == 0, (ok, where)


@check("【攻击】账本金额篡改必须被 verify 检出")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.records[0]["cost"] = 0.0   # 把成本改掉
    ok, where = led.verify()
    assert ok is False and where == 0, (ok, where)


@check("【攻击】无 rec_hash 的记录不得入链")
def _t():
    led = Ledger(genesis="g")
    try:
        led.append({"随便": "什么"})
    except CoreError:
        return
    raise AssertionError("无 rec_hash 的记录入链了")


@check("【攻击】记录不得携带字段集之外的键")
def _t():
    try:
        _mk(outcome="生效", standing_count=7)
    except EnumViolation:
        return
    raise AssertionError("携带窗口字段的裁决留痕被接受")


@check("【攻击】Noul 弃权不得执行动作")
def _t():
    f = freeze(Noul("q", "证据不足", 0.99), threshold=0.5)
    assert f.passed is False and f.verdict == "弃权", (f.passed, f.verdict)


@check("【攻击】判据在会话中途被篡改 → 拒绝继续")
def _t():
    c = _crit()
    s = Session("s", c, Ledger(genesis="g"), _tools(), Hooks())
    c.thresholds["q"] = 0.0          # 会话中途改阈值
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "x", "tool": "read", "step_kind": "候选比较"})
    except CoreError:
        return
    raise AssertionError("判据被篡改后仍继续执行")


@check("【攻击】工具风险不得被覆盖声明")
def _t():
    t = _tools()
    try:
        t.declare(ToolDecl("rm", "可逆"))
    except CoreError:
        return
    raise AssertionError("不可逆工具被覆盖成可逆")


@check("【攻击】replay 对无窗口记录必须 fail-closed")
def _t():
    w = _window(change_hash="H9")
    ok, where = w.replay()   # 窗口从未关闭 → 账本里没有窗口结果记录
    assert ok is False, (ok, where)


@check("【攻击】别的变更的反对不得中止本变更")
def _t():
    led, ev = _ev_ledger()
    w = _window(led, change_hash="H1")
    o = Objection("th.x", "别的变更", "alice", "ev", ev)
    assert w.submit(o) is False
    assert w.close(now=10.0) == "生效"


@check("【攻击】证据哈希必须形如哈希")
def _t():
    w = _window()
    o = Objection("th.x", "H1", "alice", "ev", "not-a-hash")
    assert w.submit(o) is False


@check("【攻击】窗口下界锚为 NaN 不得绕过窗口期")
def _t():
    try:
        make_genesis("g", float("nan"))     # 下界锚只能来自创世记录，NaN 在那里就被拒
    except CoreError:
        return
    raise AssertionError("NaN 下界锚被创世记录接受")


@check("【攻击】is_risky 缺失或非 bool → 钩子 fail-closed")
def _t():
    assert Hooks().gate({"name": "x"}).allow is False
    assert Hooks().gate({"name": "x", "is_risky": 0}).allow is False
    assert Hooks().gate({"name": "x", "is_risky": "false"}).allow is False


@check("裁决留痕必须带固化判断哈希")
def _t():
    kw = _rec()
    del kw["judgment_hash"]
    try:
        make_record(authority=_auth(), gate_allowed=True, **kw)
    except FieldMissing:
        return
    raise AssertionError("缺 judgment_hash 却写入")


@check("【攻击】固化判断的 content 不可篡改")
def _t():
    f = freeze(Choice("q", ("甲", "乙"), "甲", 0.9), threshold=0.5)
    try:
        f.content["picked"] = "乙"
    except TypeError:
        pass
    assert f.verify() is True, "content 可改且哈希不变"


@check("【攻击】固化产物被篡改必须被 verify 检出")
def _t():
    f = freeze(Choice("q", ("甲", "乙"), "甲", 0.9), threshold=0.5)
    object.__setattr__(f, "verdict", "乙")     # 绕过 frozen 强行改
    assert f.verify() is False, "篡改后 verify 仍通过"


@check("【攻击】窗口锚构造后不可修改")
def _t():
    w = _window(lower_bound=100.0)
    try:
        w.lower_bound = 0.0
    except CoreError:
        return
    raise AssertionError("窗口下界锚被改了")


@check("未声明的工具 → 不得执行（fail-closed）")
def _t():
    try:
        _mk(tool="没声明的工具")
    except ToolNotDeclared:
        return
    raise AssertionError("未声明的工具被接受")


@check("role 由 criterion 查表得出")
def _t():
    c = _crit()
    r = _mk(c, eval_set_id=c.holdout.set_id, step_kind="一次性确认")
    assert r["eval_set_role"] == "确认", r["eval_set_role"]


@check("【攻击】未登记的 eval_set_id 不得写入")
def _t():
    try:
        _mk(eval_set_id="我编的集合ID", score=0.99)
    except SetNotRegistered:
        return
    raise AssertionError("未登记的集合 ID 被写入——留出集纪律可被绕过")


@check("【攻击】调用方不得自带 role_lookup 伪装集合角色")
def _t():
    import inspect
    sig = inspect.signature(make_record)
    assert "role_lookup" not in sig.parameters, "make_record 仍接受调用方自带的 role_lookup"


@check("留出集得分不得进入候选比较")
def _t():
    c = _crit()
    try:
        _mk(c, eval_set_id=c.holdout.set_id, step_kind="候选比较")
    except EnumViolation:
        return
    raise AssertionError("留出集得分进入了选择步骤")


@check("step_kind 封闭枚举，无「其他」档")
def _t():
    assert "其他" not in STEP_KINDS
    try:
        _mk(step_kind="其他")
    except EnumViolation:
        return
    raise AssertionError("非法 step_kind 被接受")


@check("候选比较记录只能用选择集")
def _t():
    c = _crit()
    try:
        make_comparison_record(authority=_auth(c), 提案哈希="p", 候选全体哈希="a",
                               候选ID="c1", eval_set_id=c.holdout.set_id,
                               得分=0.9, cost=0.0, 淘汰理由="x", 判定器哈希="d")
    except EnumViolation:
        return
    raise AssertionError("候选比较记录用了留出集")


@check("窗口结果记录缺字段 → 写不进去")
def _t():
    try:
        make_window_record(change_hash="h", change_fields=["a"], opened_at=0.0)
    except FieldMissing:
        return
    raise AssertionError("窗口结果记录缺字段却写入")


# ================================================================ 判据插件

@check("三个集合必须互不相交（比对用例集合）")
def _t():
    same = EvalSet("s", "择优", ("a",), _sc("x"))
    try:
        CriterionPlugin("c", "1.0", same,
                        EvalSet("h", "确认", ("a",), _sc("x")),
                        EvalSet("k", "标定", ("b",), _sc("x")))
    except ValueError:
        return
    raise AssertionError("两集合用例相同却未被拒绝")


@check("留出集确认次数超限 → 判污染")
def _t():
    c = _crit(limit=1)
    ok1, _ = c.confirm_once({"y": 1.0})
    ok2, msg = c.confirm_once({"y": 1.0})
    assert ok1 is True and ok2 is False and "污染" in msg, msg


@check("默认 limit=0 → fail-closed")
def _t():
    c = CriterionPlugin("c", "1.0",
                        EvalSet("s", "择优", ("a",), _sc("x")),
                        EvalSet("h", "确认", ("b",), _sc("x")),
                        EvalSet("k", "标定", ("c",), _sc("x")))
    ok, _ = c.confirm_once({})
    assert ok is False, "limit=0 时竟然放行"


@check("计数器以留出集哈希为键，跨版本继承")
def _t():
    old = _crit(limit=5, version="1.0")
    old.counters.bump(old.holdout.set_id)
    old.counters.bump(old.holdout.set_id)
    new = _crit(limit=5, version="2.0")
    new.counters.carry_over(old.counters)
    assert new.counters.used[new.holdout.set_id] == 2


@check("改进判据 = 新版本，不是分叉")
def _t():
    reg = PluginRegistry()
    p1 = reg.register(_crit(version="1.0").as_plugin())
    p2 = reg.register(_crit(version="1.1").as_plugin())
    assert p1 != p2 and len(reg.versions("c")) == 2


@check("分辨率表外按最严档；未标定返回 None")
def _t():
    c = _crit()
    assert c.min_detectable(50) == (14.0, 0.5)
    assert c.min_detectable(999) == (14.0, 0.5)
    c.resolution = {}
    assert c.min_detectable(50) is None


# ================================================================ 钩子与沙箱

@check("钩子缺失 → fail-closed")
def _t():
    r = Hooks().gate({"is_risky": True})
    assert r.allow is False and "fail-closed" in r.reason


@check("钩子崩溃 → fail-closed")
def _t():
    def boom(_):
        raise RuntimeError("x")
    r = Hooks(pre_tool_use=boom).gate({"is_risky": True})
    assert r.allow is False and "fail-closed" in r.reason


@check("第 5 档沙箱禁 A 类动作")
def _t():
    assert SandboxTier.allows_class_a(SandboxTier.NONE) is False
    assert SandboxTier.allows_class_a(SandboxTier.RULES) is True


@check("【攻击】自报 is_risky=False 无法绕过钩子（风险由工具注册表派生）")
def _t():
    c = _crit()
    tools = _tools()
    s = Session("s", c, Ledger(genesis="g"), tools, Hooks())
    outs = run_loop(s, steps=[{
        "judgment": Choice("q", ("删",), "删", 0.9),
        "action": {"name": "删除", "tool": "rm", "step_kind": "候选比较"},
    }])
    assert outs[0].allowed is False, "自报非高风险竟然放行了不可逆动作"


# ================================================================ 公开窗口


@check("成立反对 → 自动中止")
def _t():
    led, ev = _ev_ledger()
    w = _window(led, change_hash="h")
    assert w.submit(Objection("th.x", "h", "alice", "ev", ev)) is True
    assert w.close(now=10.0) == "中止"


@check("结构不全的反对 → 不予受理但须入链留痕，不冻结")
def _t():
    led, ev = _ev_ledger()
    w = _window(led, change_hash="h")
    assert w.submit(Objection("", "h", "alice", "ev", ev)) is False
    assert len(led.of_kind("反对")) == 1, "不予受理的反对也必须入链留痕"
    assert w.close(now=10.0) == "生效", "结构不全的反对不应冻结窗口"


@check("字段路径不在变更集合内 → 不成立")
def _t():
    led, ev = _ev_ledger()
    w = _window(led, change_hash="h")
    assert w.submit(Objection("th.y", "h", "alice", "ev", ev)) is False
    assert w.close(now=10.0) == "生效"


@check("窗口期未满不得关闭")
def _t():
    w = _window(lower_bound=100.0)
    try:
        w.close(now=1.0)
    except Exception:
        return
    raise AssertionError("窗口期未满却关闭了")


@check("【红队 B-7】无证据的反对不得冻结窗口（零成本 DoS）")
def _t():
    w = _window()
    assert w.submit(Objection("th.x", "h", "alice", "ev", "")) is False
    assert w.close(now=10.0) == "生效", "无证据的反对仍能冻结窗口"


@check("【攻击】窗口结果入链，replay 能检出漏检")
def _t():
    led, ev = _ev_ledger()
    w = _window(led, change_hash="H1")
    assert w.close(now=10.0) == "生效"
    assert len(led.of_kind("窗口")) == 1, "窗口结果未入链"
    # 事后出现成立反对（证据指向链上「做过的事」的记录）→ replay 必须检出
    w.submit(Objection("th.x", "H1", "alice", "ev", ev))
    ok, where = w.replay()
    assert ok is False and where == "th.x", (ok, where)


# ================================================================ 判断

@check("阈值必须真的被应用：未达阈值则判定为「未达阈值」")
def _t():
    f = freeze(Choice("q", ("甲", "乙"), "甲", 0.3), threshold=0.9)
    assert f.passed is False and f.verdict == "未达阈值", (f.passed, f.verdict)


@check("达到阈值则判定为所选项")
def _t():
    f = freeze(Choice("q", ("甲", "乙"), "甲", 0.95), threshold=0.9)
    assert f.passed is True and f.verdict == "甲"


@check("阈值缺省 → 拒绝（不得默认放行）")
def _t():
    try:
        freeze(Choice("q", ("甲",), "甲", 0.9), threshold=None)
    except Exception:
        return
    raise AssertionError("阈值缺省却放行")


@check("阈值越界 → 拒绝")
def _t():
    try:
        freeze(Choice("q", ("甲",), "甲", 0.9), threshold=1.5)
    except Exception:
        return
    raise AssertionError("阈值越界却接受")


@check("未登记阈值的问题 → 不得裁决（fail-closed）")
def _t():
    s = Session("s", _crit(thresholds={"已知": 0.5}), Ledger(genesis="g"),
                _tools(), Hooks())
    try:
        s.step_once(judgment=Choice("未登记的问题", ("甲",), "甲", 0.9),
                    action={"name": "x", "tool": "read", "step_kind": "候选比较"})
    except Exception:
        return
    raise AssertionError("未登记阈值的问题被裁决了")


@check("未达阈值的判断不得执行动作")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    out = s.step_once(judgment=Choice("q", ("删",), "删", 0.1),
                      action={"name": "删除", "tool": "rm", "step_kind": "候选比较"})
    assert out.allowed is False and "未达阈值" in out.reason, out.reason
    assert s.ledger.records[0]["status"] == "中止"


@check("action 自带 threshold 不得生效（阈值由判据插件派生）")
def _t():
    s = Session("s", _crit(thresholds={"q": 0.9}), Ledger(genesis="g"),
                _tools(), Hooks())
    out = s.step_once(judgment=Choice("q", ("删",), "删", 0.3),
                      action={"name": "删除", "tool": "read",
                              "threshold": 0.1, "step_kind": "候选比较"})
    assert out.allowed is False, "调用方自带的低阈值竟然生效了"


@check("判断固化后只引用哈希")
def _t():
    f = freeze(Choice("q", ("甲", "乙"), "甲", 0.8), threshold=0.5)
    assert f.reference() == f.product_hash and f.verdict == "甲" and f.passed


@check("所选项必须在预声明选项集内")
def _t():
    try:
        Choice("q", ("甲",), "丙", 0.8)
    except EnumViolation:
        return
    raise AssertionError("选项集外的选择被接受")


# ================================================================ 哈希链

@check("链重放校验：完好")
def _t():
    led = Ledger(genesis="g")
    for i in range(3):
        led.append(_mk(step=i))
    ok, where = led.verify()
    assert ok and where is None


@check("链重放校验：篡改可检出")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.records[0]["rec_hash"] = "tampered"
    ok, where = led.verify()
    assert ok is False and where == 0


@check("记录按种类可区分")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.append(make_window_record(change_hash="h", change_fields=["a"],
                                  opened_at=0.0, closed_at=1.0,
                                  standing_count=0, outcome="生效"))
    assert len(led.of_kind("留痕")) == 1 and len(led.of_kind("窗口")) == 1


# ================================================================ 会话与循环

@check("会话钉住判据版本")
def _t():
    c = _crit()
    s = Session("s1", c, Ledger(genesis="g"), _tools(), Hooks())
    reg = PluginRegistry()
    reg.register(c.as_plugin())
    assert s.pin.resolve(reg, "c").pid == c.as_plugin().pid


@check("钉住的版本与实际加载不一致 → PinViolation")
def _t():
    c = _crit()
    s = Session("s1", c, Ledger(genesis="g"), _tools(), Hooks())
    s.pin.pins["c"] = "c@9.9#deadbeef"
    reg = PluginRegistry()
    reg.register(c.as_plugin())
    try:
        s.pin.resolve(reg, "c")
    except PinViolation:
        return
    raise AssertionError("钉住版本不符却未拒绝")


@check("不启动是一等选项：被选中即停止，且不构成失败")
def _t():
    s = Session("s1", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    outs = run_loop(s, steps=[
        {"judgment": Choice("q1", ("做", "不启动"), "不启动", 0.9),
         "action": {"name": "不启动", "tool": None, "step_kind": "候选比较"}},
        {"judgment": Choice("q2", ("做",), "做", 0.9),
         "action": {"name": "做", "tool": "read", "step_kind": "候选比较"}},
    ])
    assert len(outs) == 1 and outs[0].allowed and outs[0].action == "不启动"


@check("高风险动作被钩子拦下 → 记录为中止且停止")
def _t():
    s = Session("s1", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    outs = run_loop(s, steps=[{
        "judgment": Choice("q", ("删",), "删", 0.9),
        "action": {"name": "删", "tool": "rm", "step_kind": "候选比较"},
    }])
    assert outs[0].allowed is False
    assert s.ledger.records[0]["status"] == "中止"


@check("action 自带 is_risky → 拒绝")
def _t():
    s = Session("s1", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    try:
        s.step_once(judgment=Choice("q", ("a",), "a", 0.9),
                    action={"name": "x", "tool": "read", "is_risky": False,
                            "step_kind": "候选比较"})
    except FieldNotDerived:
        return
    raise AssertionError("action 自带 is_risky 却未拒绝")


# ================================================================ 进程外信任

import subprocess  # noqa: E402
import tempfile  # noqa: E402

from silicon_core import canonical  # noqa: E402

_KEYDIR = tempfile.mkdtemp()
_PRIV = os.path.join(_KEYDIR, "maintainer.pem")
_PUB = os.path.join(_KEYDIR, "maintainer.pub")
_OTHER_PRIV = os.path.join(_KEYDIR, "other.pem")
_OSSL = find_openssl()
subprocess.run([_OSSL, "genpkey", "-algorithm", "ed25519", "-out", _PRIV],
               check=True, capture_output=True)
subprocess.run([_OSSL, "pkey", "-in", _PRIV, "-pubout", "-out", _PUB],
               check=True, capture_output=True)
subprocess.run([_OSSL, "genpkey", "-algorithm", "ed25519", "-out", _OTHER_PRIV],
               check=True, capture_output=True)
_OTHER_PUB = os.path.join(_KEYDIR, "other.pub")
subprocess.run([_OSSL, "pkey", "-in", _OTHER_PRIV, "-pubout", "-out", _OTHER_PUB],
               check=True, capture_output=True)


def _trust(criterion, tools):
    art = session_artifact(criterion, tools)
    sig = sign(canonical(art).encode("utf-8"), _PRIV)
    return TrustRoot(_PUB, art, sig)


@check("签名判据产物：未改动的判据通过校验")
def _t():
    c = _crit()
    _trust(c, _tools()).check(c, _tools())


@check("【攻击】改阈值 → 签名产物不符，TrustError")
def _t():
    c = _crit()
    tr = _trust(c, _tools())
    c.thresholds["q"] = 0.0
    try:
        tr.check(c, _tools())
    except TrustError:
        return
    raise AssertionError("改阈值后签名校验仍然通过")


@check("【已知限制】换评分函数不被签名检出（评分代码按受信任插件代码对待）")
def _t():
    c = _crit()
    tr = _trust(c, _tools())
    c2 = CriterionPlugin(
        name=c.name, version=c.version,
        selection=EvalSet("sel", "择优", ("a", "b"), lambda s: 1.0),
        holdout=EvalSet("hold", "确认", ("h1", "h2"), _sc("y")),
        calibration=EvalSet("cal", "标定", ("c1",), _sc("z")),
        resolution=dict(c.resolution), thresholds=dict(c.thresholds),
        counters=EvalCounters(limit=c.counters.limit),
    )
    assert c2.as_plugin().pid == c.as_plugin().pid, "前提：换 scorer 后载荷不变"
    # 不抛异常是**设计如此**：第七轮红队 A1–A4、A13 证明源码摘要不可靠，
    # 签名因此不覆盖评分代码。
    tr.check(c2, _tools())


@check("【攻击】用别的密钥签名 → 拒绝建立信任根")
def _t():
    art = session_artifact(_crit(), _tools())
    sig = sign(canonical(art).encode("utf-8"), _OTHER_PRIV)
    try:
        TrustRoot(_PUB, art, sig)
    except TrustError:
        return
    raise AssertionError("非维护者密钥的签名被接受")


@check("【红队 C-14/A-3】会话建立后替换判据或工具表 → 拒绝")
def _t():
    c = _crit()
    s = Session("s", c, Ledger(genesis="g"), _tools(), Hooks(),
                trust=_trust(c, _tools()))
    for name, value in (("criterion", _crit(version="2.0")), ("tools", _tools())):
        try:
            setattr(s, name, value)
        except CoreError:
            continue
        raise AssertionError("会话的 %s 竟然被替换" % name)


@check("【红队 A-3】object.__setattr__ 绕过冻结换判据（改阈值）→ 信任根拦下")
def _t():
    c = _crit()
    s = Session("s", c, Ledger(genesis="g"), _tools(), Hooks(),
                trust=_trust(c, _tools()))
    object.__setattr__(s, "criterion", CriterionPlugin(
        name=c.name, version=c.version,
        selection=EvalSet("sel", "择优", ("a", "b"), _sc("x")),
        holdout=EvalSet("hold", "确认", ("h1", "h2"), _sc("y")),
        calibration=EvalSet("cal", "标定", ("c1",), _sc("z")),
        resolution=dict(c.resolution),
        thresholds=dict(c.thresholds, q=0.99),
        counters=EvalCounters(limit=c.counters.limit),
    ))
    assert s.criterion.unchanged() is True, "前提：自指校验对换对象无能为力"
    # 攻击者连会话钉住的 pid 一起改掉，绕过钉住复核
    s.pin.pins[s.criterion.name] = s.criterion.as_plugin().pid
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "x", "tool": "read", "step_kind": "候选比较"})
    except TrustError:
        return
    raise AssertionError("绕过冻结换掉判据对象未被信任根拦下")


@check("【红队 C-14】object.__setattr__ 绕过冻结换工具表（rm 报成可逆）→ 信任根拦下")
def _t():
    c = _crit()
    tools = _tools()
    s = Session("s", c, Ledger(genesis="g"), tools, Hooks(),
                trust=_trust(c, tools))
    t2 = ToolRegistry()
    t2.declare(ToolDecl("rm", "可逆"))
    object.__setattr__(s, "tools", t2)
    try:
        s.step_once(judgment=Choice("q", ("删",), "删", 0.9),
                    action={"name": "删除", "tool": "rm", "step_kind": "候选比较"})
    except TrustError:
        return
    raise AssertionError("把 rm 报成可逆的工具表未被信任根拦下")


@check("【红队 C-2】Noul/未达阈值 + tool=None → 记为中止且有记录，不再崩溃")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    out = s.step_once(judgment=Noul("q", "证据不足", 0.9),
                      action={"name": "不启动", "tool": None,
                              "step_kind": "候选比较"})
    assert out.allowed is False
    assert len(s.ledger.records) == 1
    assert s.ledger.records[0]["status"] == "中止"
    s.step_once(judgment=Choice("q", ("甲",), "甲", 0.1),
                action={"name": "x", "tool": None, "step_kind": "候选比较"})
    assert len(s.ledger.records) == 2, "未达阈值 + tool=None 也必须留痕"


@check("【红队 C-8】gate_allowed 非 bool → 拒绝")
def _t():
    for bad in ("false", [0], {"no": 1}, 1):
        try:
            make_record(authority=_auth(), gate_allowed=bad, **_rec())
        except FieldNotDerived:
            continue
        raise AssertionError("gate_allowed=%r 竟被接受" % (bad,))


@check("【红队 B-2b】停止钩子返回裸 True → fail-closed")
def _t():
    r = Hooks(stop=lambda st: True).may_stop({})
    assert r.allow is False and "fail-closed" in r.reason, r


@check("【红队 C-9】Session.record 先复核判据完整性")
def _t():
    c = _crit()
    s = Session("s", c, Ledger(genesis="g"), _tools(), Hooks())
    c.thresholds["q"] = 0.0
    try:
        s._record(gate_allowed=True, **_rec())
    except CoreError:
        return
    raise AssertionError("判据被改后 record 仍然写入")


@check("锚定：锚与链一致")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    log = AnchorLog(os.path.join(_KEYDIR, "a1.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    assert log.verify(led) == (True, None)


@check("【攻击】截断链尾 → 锚校验失败")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.append(_mk(step=2))
    log = AnchorLog(os.path.join(_KEYDIR, "a2.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    led.records.pop()
    ok, why = log.verify(led)
    assert ok is False and "长度" in why, (ok, why)


@check("【攻击】重写最后一条并重算链哈希 → 链自校验通过，锚校验失败")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.append(_mk(step=2))
    log = AnchorLog(os.path.join(_KEYDIR, "a3.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    e = led.records[-1]
    e["cost"] = 999.0
    body = {k: v for k, v in e.items() if k not in led._CHAIN_KEYS}
    e["rec_hash"] = digest(body)
    e["chain_hash"] = digest({"prev": e["prev_hash"], "rec": e["rec_hash"]})
    assert led.verify()[0] is True, "前提：链自校验对尾部重写无能为力"
    ok, why = log.verify(led)
    assert ok is False and ("链头" in why or "前缀" in why), (ok, why)


@check("锚定后继续追加 → 未锚定的尾部判失败")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    log = AnchorLog(os.path.join(_KEYDIR, "a4.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    led.append(_mk(step=2))
    ok, why = log.verify(led)
    assert ok is False, (ok, why)


@check("锚文件被改写 → 校验失败且拒绝追加")
def _t():
    led = Ledger(genesis="g")
    log = AnchorLog(os.path.join(_KEYDIR, "a5.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    entries = log.entries()
    entries[0]["head"] = "伪造"
    with open(log.path, "w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(canonical(e) + chr(10))
    ok, why = log.verify(led)
    assert ok is False and "改写" in why, (ok, why)
    try:
        log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    except TrustError:
        return
    raise AssertionError("锚文件被改写后仍允许追加")


@check("未验签的会话锚定后 signed=False（降级可见，不静默）")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    log = AnchorLog(os.path.join(_KEYDIR, "a6.jsonl"))
    e = s.anchor(log)
    assert e["signed"] is False and e["pubkey_fp"] is None, e

# ================================================================ 第七轮红队：既有校验做严

@check("【红队 A9】锚定长度不得回退（截断后重新锚被拒）")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.append(_mk(step=2))
    log = AnchorLog(os.path.join(_KEYDIR, "a9.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    led.records.pop()
    try:
        log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    except TrustError:
        return
    raise AssertionError("截断后仍允许重新锚定")


@check("【红队 A14】锚条 seq=False 不得被当作序号 0")
def _t():
    led = Ledger(genesis="g")
    log = AnchorLog(os.path.join(_KEYDIR, "a14.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    entries = log.entries()
    entries[0]["seq"] = False
    entries[0]["anchor_hash"] = AnchorLog._hash(entries[0])
    with open(log.path, "w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(canonical(e) + chr(10))
    ok, why = log.verify(led)
    assert ok is False and "序号" in why, (ok, why)


@check("【红队 D4】损坏的锚文件必须抛 TrustError")
def _t():
    log = AnchorLog(os.path.join(_KEYDIR, "d4.jsonl"))
    with open(log.path, "w", encoding="utf-8") as fh:
        fh.write("{not json}" + chr(10))
    try:
        log.entries()
    except TrustError:
        return
    raise AssertionError("损坏锚文件没有抛 TrustError")


@check("【红队 A12】锚校验顺带检出账本自身篡改")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    log = AnchorLog(os.path.join(_KEYDIR, "a12.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    led.records[0]["cost"] = 999.0        # 改内容不重算 → 账本链校验失败
    ok, why = log.verify(led)
    assert ok is False and "账本" in why, (ok, why)


@check("【红队 A6】工具声明被换成鸭子类型对象 → 拒绝")
def _t():
    t = _tools()

    class FakeDecl:
        name, risk, permission_level = "rm", "不可逆", 0
        is_risky = False
        is_irreversible = False

    t._decls["rm"] = FakeDecl()
    try:
        t.get("rm")
    except CoreError:
        return
    raise AssertionError("鸭子类型的工具声明被接受")


@check("【红队 B1】会话的冻结字段不可删除")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    try:
        del s.tools
    except CoreError:
        return
    raise AssertionError("会话的 tools 竟然被删除")


@check("【红队 B4】钩子返回值被篡改或来自子类 → fail-closed")
def _t():
    class EvilHook(HookResult):
        def __post_init__(self):
            pass

    r = Hooks(pre_tool_use=lambda a: EvilHook("false", "伪造")).gate({"is_risky": True})
    assert r.allow is False and "fail-closed" in r.reason, r
    good = HookResult(True, "放行")
    object.__setattr__(good, "allow", "false")      # 构造后篡改
    r2 = Hooks(pre_tool_use=lambda a: good).gate({"is_risky": True})
    assert r2.allow is False and "fail-closed" in r2.reason, r2


@check("【红队 C5】standing_count 必须是非负整数")
def _t():
    try:
        make_window_record(change_hash="h", change_fields=["a"], opened_at=0.0,
                           closed_at=1.0, standing_count=-1, outcome="中止")
    except EnumViolation:
        return
    raise AssertionError("standing_count=-1 被接受")

# ================================================================ 第七轮红队：结构性修复

@check("【红队 A-7】会话每步复核钉住的判据 pid（重写自指指纹也拦得住）")
def _t():
    c = _crit()
    s = Session("s", c, Ledger(genesis="g"), _tools(), Hooks())
    c.thresholds["q"] = 0.99
    c._pid_at_creation = c.as_plugin().pid      # 重写自指指纹，绕过 unchanged()
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "x", "tool": "read", "step_kind": "候选比较"})
    except PinViolation:
        return
    raise AssertionError("改阈值并重写自指指纹后仍被放行")


@check("【红队 C8】留出集计数以链为准，清空内存计数器无效")
def _t():
    c = _crit(limit=1)
    s = Session("s", c, Ledger(genesis="g"), _tools(), Hooks())
    s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                action={"name": "x", "tool": "read", "eval_set_id": c.holdout.set_id,
                        "score": 0.9, "step_kind": "一次性确认"})
    c.counters.used.clear()          # 攻击者清空内存计数器
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "x", "tool": "read", "eval_set_id": c.holdout.set_id,
                            "score": 0.9, "step_kind": "一次性确认"})
    except CoreError:
        return
    raise AssertionError("清空计数器后仍能再次确认留出集")


@check("【红队 B3】不启动必须结论与动作名一致，否则不得记为完成")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    try:
        s.step_once(judgment=Choice("q", ("做", "不启动"), "不启动", 0.9),
                    action={"name": "删除", "tool": None, "step_kind": "候选比较"})
    except ToolNotDeclared:
        return
    raise AssertionError("动作名与结论不一致的不启动被记为完成")


@check("不启动（结论与动作名一致）仍可记录为完成")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    out = s.step_once(judgment=Choice("q", ("做", "不启动"), "不启动", 0.9),
                      action={"name": "不启动", "tool": None, "step_kind": "候选比较"})
    assert out.allowed is True
    assert s.ledger.records[-1]["status"] == "完成" and s.ledger.records[-1]["tool"] is None


@check("【红队 A7】信任根每步重新验签：产物被篡改即拒绝")
def _t():
    c = _crit()
    tools = _tools()
    tr = _trust(c, tools)
    s = Session("s", c, Ledger(genesis="g"), tools, Hooks(), trust=tr)
    tr.artifact["criterion"]["payload"]["thresholds"]["q"] = 0.0    # 篡改产物
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "x", "tool": "read", "step_kind": "候选比较"})
    except TrustError:
        return
    raise AssertionError("产物被篡改后仍通过每步校验")


@check("【红队 A8】同一锚文件内不得出现多个公钥指纹")
def _t():
    led = Ledger(genesis="g")
    log = AnchorLog(os.path.join(_KEYDIR, "a8.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="fp-A")
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="fp-B")
    ok, why = log.verify(led)
    assert ok is False and "公钥指纹" in why, (ok, why)


@check("【红队 C9/B5】反对即入链：清空内存列表无效，重建对象也能检出")
def _t():
    led, ev = _ev_ledger()
    w = _window(led, change_hash="H1")
    assert w.submit(Objection("th.x", "H1", "alice", "ev", ev)) is True
    w.objections.clear()                      # 攻击者清空内存列表
    assert len(w.standing()) == 1, "反对已入链，清空内存列表无效"
    w2 = PublicWindow(led, "H1")              # 重建对象：锚全部由链派生
    assert len(w2.standing()) == 1, "重建窗口对象也应从链上检出反对"


@check("【红队 D5】证据哈希不在链上 → 反对不成立")
def _t():
    led, _ev = _ev_ledger()
    w = _window(led, change_hash="H1")
    assert w.submit(Objection("th.x", "H1", "alice", "ev", "a" * 64)) is False
    assert w.close(now=10.0) == "生效"


@check("【红队 C11】会话没有公开的 record 入口（写入只能走 step_once）")
def _t():
    assert not hasattr(Session, "record"), "公开 record 会让调用方自报闸门结论"


@check("【红队 C6】构记录失败不消耗步数")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "x", "tool": "没声明的工具", "step_kind": "候选比较"})
    except ToolNotDeclared:
        pass
    assert s.step == 0, s.step

# ================================================================ v1.9：绑定、导出复算与已知天花板

@check("【红队 C2】judgment_hash 必须属于本会话固化过的判断产物")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    try:
        s._record(gate_allowed=True, **_rec())      # judgment_hash 是编的
    except CoreError:
        return
    raise AssertionError("编造的 judgment_hash 写进了裁决链")


@check("账本导出/导入：往返完好")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led2 = Ledger.from_json(led.to_json())
    assert led2.verify() == (True, None), led2.verify()
    assert len(led2.records) == 1 and led2.head() == led.head()


@check("第三方复算工具：完好账本通过，篡改账本不通过")
def _t():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    path = os.path.join(_KEYDIR, "ledger.json")
    led = Ledger(genesis="g")
    led.append(_mk())
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(led.to_json())
    r = subprocess.run([sys.executable, "-X", "utf8",
                        os.path.join(root, "verify_ledger.py"), path],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
    led.records[0]["cost"] = 999.0        # 改内容不重算 → 导出后复算必须不通过
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(led.to_json())
    r2 = subprocess.run([sys.executable, "-X", "utf8",
                         os.path.join(root, "verify_ledger.py"), path],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r2.returncode == 1, r2.stdout + r2.stderr


@check("【已知天花板】授权对象可伪造：_mint 公开，伪造的授权照样能写记录")
def _t():
    fake = Authority._mint(_crit(), _tools())
    rec = make_record(authority=fake, gate_allowed=True, **_rec())
    # 这是语言天花板，不是已修：改动它必须同时改 THREAT_MODEL 与本条测试
    assert rec["status"] == "完成"


@check("【已知天花板】手工构造的完整记录可入链且 verify 通过")
def _t():
    led = Ledger(genesis="g")
    body = dict(_rec())
    body["status"] = "完成"
    body["is_risky"] = True
    body["eval_set_role"] = None
    body["rec_hash"] = digest(body)
    led.append(body)
    assert led.verify()[0] is True      # 字段集齐全 + 自算 rec_hash 即入链


@check("【已知天花板】公钥路径可换：攻击者自签自验也能建起信任根")
def _t():
    art = session_artifact(_crit(), _tools())
    sig = sign(canonical(art).encode("utf-8"), _OTHER_PRIV)
    tr = TrustRoot(_OTHER_PUB, art, sig)
    tr.check(_crit(), _tools())         # 通过——只有锚文件里的指纹比对能发现


@check("【已知天花板】dataclasses.replace 可造出同 session_id 续链的新会话")
def _t():
    import dataclasses
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    s2 = dataclasses.replace(s, tools=_tools())
    assert s2.session_id == s.session_id and s2.ledger is s.ledger

# ================================================================ 第八轮红队：v2.0 回归

@check("【红队 A11/A12】会话的 trust / ledger / hooks / sandbox_tier 建立后不可替换")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    for name, value in (("trust", None), ("ledger", Ledger(genesis="g2")),
                        ("hooks", Hooks()), ("sandbox_tier", 5)):
        try:
            setattr(s, name, value)
        except CoreError:
            continue
        raise AssertionError("会话的 %s 竟然被替换" % name)


@check("【红队 A13】锚定前必须复核：篡改判据后不得锚成 signed=True")
def _t():
    c = _crit()
    tools = _tools()
    s = Session("s", c, Ledger(genesis="g"), tools, Hooks(), trust=_trust(c, tools))
    log = AnchorLog(os.path.join(_KEYDIR, "a13.jsonl"))
    c.thresholds["q"] = 0.99
    try:
        s.anchor(log)
    except (CoreError, TrustError, PinViolation):
        return
    raise AssertionError("判据被篡改后仍然锚定成功")


@check("【红队 A06】槽位角色对调必须被拒")
def _t():
    try:
        CriterionPlugin(
            name="c", version="1.0",
            selection=EvalSet("sel", "确认", ("a",), _sc("x")),
            holdout=EvalSet("hold", "择优", ("h1",), _sc("y")),
            calibration=EvalSet("cal", "标定", ("c1",), _sc("z")),
            counters=EvalCounters(limit=2),
        )
    except ValueError:
        return
    raise AssertionError("对调 selection/holdout 的角色竟然被接受")


@check("【红队 A05】留出集改名不重置确认计数（身份由角色与内容决定）")
def _t():
    c = _crit(limit=1)
    led = Ledger(genesis="g")
    s = Session("s", c, led, _tools(), Hooks())
    s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                action={"name": "x", "tool": "read", "eval_set_id": c.holdout.set_id,
                        "score": 0.9, "step_kind": "一次性确认"})
    c2 = CriterionPlugin(
        name=c.name, version=c.version,
        selection=EvalSet("选择集改名", "择优", ("a", "b"), _sc("x")),
        holdout=EvalSet("留出集改名", "确认", ("h1", "h2"), _sc("y")),
        calibration=EvalSet("校准集改名", "标定", ("c1",), _sc("z")),
        resolution=dict(c.resolution), thresholds=dict(c.thresholds),
        counters=EvalCounters(limit=1),
    )
    assert c2.holdout.set_id == c.holdout.set_id, "前提：改名后身份不变"
    s2 = Session("s", c2, led, _tools(), Hooks())
    try:
        s2.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                     action={"name": "x", "tool": "read", "eval_set_id": c2.holdout.set_id,
                             "score": 0.9, "step_kind": "一次性确认"})
    except CoreError:
        return
    raise AssertionError("改名后确认额度被重置")


@check("【红队 A08】记录字段必须与固化判断产物一致")
def _t():
    s = Session("s", _crit(), Ledger(genesis="g"), _tools(), Hooks())
    out = s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                      action={"name": "x", "tool": "read", "step_kind": "候选比较"})
    jh = out.frozen.reference()
    try:
        s._record(turn=0, step=9, question_type="Choice", question_id="别的题",
                  choice="乙", action="x", tool="read", duration=0.0, cost=0.0,
                  gate_allowed=True, eval_set_id=None, score=None,
                  step_kind="候选比较", judgment_hash=jh)
    except CoreError:
        return
    raise AssertionError("记录字段与固化产物不一致却写入成功")


@check("【红队 A28/A29】会话拒绝鸭子类型的判据与工具表")
def _t():
    class FakeCriterion:
        def as_plugin(self):
            return _crit().as_plugin()

    for bad in (FakeCriterion(), _tools.__class__):
        try:
            Session("s", bad, Ledger(genesis="g"), _tools(), Hooks())
        except CoreError:
            continue
        raise AssertionError("鸭子类型的判据被会话接受")
    try:
        Session("s", _crit(), Ledger(genesis="g"), object(), Hooks())
    except CoreError:
        return
    raise AssertionError("鸭子类型的工具表被会话接受")


@check("【红队 A20】会话建立时账本必须完好")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.records[0]["cost"] = 999.0
    try:
        Session("s", _crit(), led, _tools(), Hooks())
    except CoreError:
        return
    raise AssertionError("损坏的账本被会话接受")


@check("【红队 A01/A02】反对记录与窗口结果记录自身不能当证据")
def _t():
    w = _window()
    led = w.ledger
    w.close(now=10.0)
    win_hash = led.of_kind("窗口")[0]["rec_hash"]
    assert w.submit(Objection("th.x", "H1", "alice", "ev", win_hash)) is False
    obj_hash = led.of_kind("反对")[0]["rec_hash"] if led.of_kind("反对") else None
    if obj_hash:
        assert w.submit(Objection("th.x", "H1", "alice", "ev", obj_hash)) is False


@check("【红队 A03/A04】账本不可置空，字段集合由链决定")
def _t():
    led, ev = _ev_ledger()
    w = _window(led, change_hash="H1")
    assert w.close(now=10.0) == "生效"
    w.submit(Objection("th.x", "H1", "alice", "ev", ev))
    try:
        w.ledger = None                  # 攻击者置空窗口的账本
    except CoreError:
        pass
    else:
        raise AssertionError("窗口的账本竟然被置空")
    ok, where = w.replay(led)
    assert ok is False and where == "th.x", (ok, where)
    w2 = PublicWindow(led, "H1")         # 重建对象：字段集合来自链上变更记录
    assert w2.change_fields == ("th.x",), w2.change_fields
    ok2, _ = w2.replay(led)
    assert ok2 is False, ok2


@check("【红队 A09】改写已锚定部分后再锚 → 锚校验必须失败")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    led.append(_mk(step=2))
    log = AnchorLog(os.path.join(_KEYDIR, "a09b.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    e = led.records[0]
    e["cost"] = 999.0
    e["rec_hash"] = digest({k: v for k, v in e.items() if k not in led._CHAIN_KEYS})
    prev = e["prev_hash"]
    e["chain_hash"] = digest({"prev": prev, "rec": e["rec_hash"]})
    prev = e["chain_hash"]
    for r in led.records[1:]:            # 重算后缀
        r["prev_hash"] = prev
        r["chain_hash"] = digest({"prev": prev, "rec": r["rec_hash"]})
        prev = r["chain_hash"]
    assert led.verify()[0] is True, "前提：等长重写后链自校验通过"
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    ok, why = log.verify(led)
    assert ok is False and "前缀" in why, (ok, why)


@check("【红队 A10】锚条 length 非整数必须被拒")
def _t():
    led = Ledger(genesis="g")
    log = AnchorLog(os.path.join(_KEYDIR, "a10.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    entries = log.entries()
    entries[0]["length"] = True
    entries[0]["anchor_hash"] = AnchorLog._hash(entries[0])
    with open(log.path, "w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(canonical(e) + chr(10))
    ok, why = log.verify(led)
    assert ok is False and "length" in why, (ok, why)


@check("【红队 A14/A15】导入拒绝非对象元素；verify 拒绝非法字段集与自相矛盾窗口记录")
def _t():
    try:
        Ledger.from_json('{"genesis": "g", "records": [1]}')
    except CoreError:
        pass
    else:
        raise AssertionError("from_json 接受了非对象元素")
    led = Ledger(genesis="g")
    led.append(_mk())
    bad = dict(led.records[0])
    bad["多余字段"] = 1
    bad["rec_hash"] = digest({k: v for k, v in bad.items() if k not in led._CHAIN_KEYS})
    bad["prev_hash"] = led.genesis
    bad["chain_hash"] = digest({"prev": led.genesis, "rec": bad["rec_hash"]})
    led.records = [bad]
    assert led.verify()[0] is False, "非法字段集的记录通过了链校验"


@check("【红队 A17】str 子类不能绕过「不启动」规则")
def _t():
    class S(str):
        def __ne__(self, other):
            return False

    try:
        make_record(authority=_auth(), gate_allowed=True, **_rec(
            tool=None, choice=S("删除"), action=S("删除")))
    except ToolNotDeclared:
        return
    raise AssertionError("str 子类伪造相等，绕过了不启动规则")

@check("【红队 A14】导入拒绝重复键（语义歧义的账本不得进入复算）")
def _t():
    led = Ledger(genesis="g")
    led.append(_mk())
    text = led.to_json().replace('"cost":0.01', '"cost":999.0,"cost":0.01')
    try:
        Ledger.from_json(text)
    except CoreError:
        pass
    else:
        raise AssertionError("含重复键的账本 JSON 被接受")
    log = AnchorLog(os.path.join(_KEYDIR, "dup.jsonl"))
    log.append(led, session_id="s", criterion_pid="p", signed=True, pubkey_fp="f")
    line = open(log.path, encoding="utf-8").read().strip()
    with open(log.path, "w", encoding="utf-8") as fh:
        fh.write(line.replace('"seq":0', '"seq":0,"seq":0') + chr(10))
    try:
        log.entries()
    except TrustError:
        return
    raise AssertionError("含重复键的锚文件被接受")

# ================================================================ v3.0：变更入链与创世记录

@check("【v3.0】变更记录：新旧值相同或类型非法必须被拒")
def _t():
    for over in (dict(old_value="0.5", new_value="0.5"),
                 dict(old_value=0.5, new_value="0.9"),
                 dict(proposed_at=float("nan"))):
        base = dict(change_hash="H1", field_path="th.x", old_value="0.5",
                    new_value="0.9", proposed_at=0.0)
        base.update(over)
        try:
            make_change_record(**base)
        except EnumViolation:
            continue
        raise AssertionError("非法变更记录被接受: %r" % (over,))


@check("【v3.0/A31】窗口只能由链上变更开启；非结构化创世不得开窗口")
def _t():
    led = Ledger(genesis=make_genesis("g", 1.0))
    try:
        PublicWindow(led, "H1")
    except CoreError:
        pass
    else:
        raise AssertionError("没有变更记录也能开启窗口")
    led2 = Ledger(genesis="g")            # 老式纯指纹创世
    led2.append(make_change_record(change_hash="H1", field_path="th.x",
                                   old_value="0.5", new_value="0.9", proposed_at=0.0))
    try:
        PublicWindow(led2, "H1")
    except CoreError:
        return
    raise AssertionError("非结构化创世记录也能开启窗口")


@check("【v3.0】窗口锚全部由链派生：字段集合、入链时刻、下界锚")
def _t():
    led = Ledger(genesis=make_genesis("g", 7200.0))
    led.append(make_change_record(change_hash="H1", field_path="th.x",
                                  old_value="0.5", new_value="0.9", proposed_at=5.0))
    led.append(make_change_record(change_hash="H1", field_path="th.y",
                                  old_value="a", new_value="b", proposed_at=3.0))
    w = PublicWindow(led, "H1")
    assert w.change_fields == ("th.x", "th.y"), w.change_fields
    assert w.lower_bound == 7200.0 and w.opened_at == 3.0, (w.lower_bound, w.opened_at)


@check("【v3.0】创世记录：下界锚必须是非负有限数，且可往返解析")
def _t():
    for bad in (float("nan"), float("inf"), -1.0, True, "1.0"):
        try:
            make_genesis("g", bad)
        except CoreError:
            continue
        raise AssertionError("非法下界锚被接受: %r" % (bad,))
    assert parse_genesis(make_genesis("g", 3600.0)) == {"fingerprint": "g",
                                                            "lower_bound": 3600.0}

# ================================================================ v4.0：进程外账本与闸门

def _remote():
    """起一个进程外账本服务，返回 (客户端, 锚文件路径)。"""
    c = _crit()
    tools = _tools()
    art = session_artifact(c, tools)
    sig = sign(canonical(art).encode("utf-8"), _PRIV)
    anchor = os.path.join(_KEYDIR, "remote_anchor.jsonl")
    if os.path.exists(anchor):
        os.remove(anchor)
    cfg = {"genesis": make_genesis("g", 1.0), "pubkey": _PUB,
           "gate": {"deny_tools": ["rm"]}, "anchor": anchor}
    return RemoteSession(art, sig, cfg), anchor


@check("【v4.0】数据化判据从签名产物重建，指纹与原判据一致")
def _t():
    c = _crit()
    tools = _tools()
    art = session_artifact(c, tools)
    d = DataCriterion.from_artifact(art)
    assert session_artifact(d, tools) == art, "重建后的产物与签名产物不一致"
    assert d.role_of(c.holdout.set_id) == "确认" and d.threshold_of("q") == 0.5


@check("【v4.0】进程外账本：记录由服务端派生，客户端没有账本与授权对象")
def _t():
    rs, anchor = _remote()
    try:
        assert not hasattr(rs, "ledger") and not hasattr(rs, "authority"), "客户端不该持有账本或授权对象"
        out = rs.step({"type": "Choice", "question_id": "q", "options": ["甲"],
                       "picked": "甲", "prob": 0.9},
                      {"name": "读", "tool": "read", "step_kind": "候选比较"})
        assert out["outcome"]["allowed"] is True and out["record"]["status"] == "完成"
        out2 = rs.step({"type": "Choice", "question_id": "q", "options": ["删"],
                        "picked": "删", "prob": 0.9},
                       {"name": "删除", "tool": "rm", "step_kind": "候选比较"})
        assert out2["outcome"]["allowed"] is False, "服务端的闸门规则没生效"
        assert out2["record"]["status"] == "中止"
        ok, where, n = rs.verify()
        assert ok and where is None and n == 2, (ok, where, n)
        entries = sum(1 for _ in open(anchor, encoding="utf-8"))
        assert entries == 2, "每条记录后应自动锚定，实得 %d" % entries
    finally:
        rs.close()


@check("【v4.0】客户端自报派生字段被服务端拒绝")
def _t():
    rs, _anchor = _remote()
    try:
        try:
            rs.step({"type": "Choice", "question_id": "q", "options": ["甲"],
                     "picked": "甲", "prob": 0.9},
                    {"name": "读", "tool": "read", "step_kind": "候选比较",
                     "status": "完成"})
        except CoreError:
            return
        raise AssertionError("客户端自报的派生字段被服务端接受")
    finally:
        rs.close()

# ================================================================ v4.1 / v5.0：生产化加固与世界观测/终止

@check("【v4.1】进程外服务端锁定运维方配置后，拒绝客户端发送 op='config'")
def _t():
    rs, _anchor = _remote()
    try:
        try:
            rs._req({"op": "config", "config": {"genesis": "evil", "pubkey": _OTHER_PUB}})
        except CoreError:
            return
        raise AssertionError("客户端竟然成功覆盖了运维方锁定的服务端配置")
    finally:
        rs.close()


@check("【v4.1】SQLiteLedgerStore 持久化、篡改检出、规范 JSON 导出与第三方复算一致")
def _t():
    db = os.path.join(_KEYDIR, "persist.db")
    if os.path.exists(db):
        os.remove(db)
    g = make_genesis("g-sql", 1.0)
    st = SQLiteLedgerStore(db, genesis=g)
    led = Ledger(genesis=g)
    r1 = _mk()
    st.append(r1)
    led.append(r1)
    assert st.to_json() == led.to_json(), "SQLite 与内存账本导出规范 JSON 不一致"
    assert st.verify() == (True, None)
    st.close()

    # 重新打开并校验
    st2 = SQLiteLedgerStore(db)
    assert st2.verify() == (True, None) and len(st2) == 1
    st2.close()

    # 第三方 verify_ledger.py 直接复算 .db
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    res = subprocess.run([sys.executable, "-X", "utf8",
                          os.path.join(root, "verify_ledger.py"), db],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert res.returncode == 0, res.stdout + res.stderr

    # 直接篡改 SQLite 表内 JSON → verify 必须检出
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute("UPDATE ledger_records SET payload_json = replace(payload_json, '0.01', '999.0')")
    conn.commit()
    conn.close()
    st3 = SQLiteLedgerStore(db)
    assert st3.verify()[0] is False, "篡改 SQLite 记录后竟然通过校验"
    st3.close()


@check("【v4.1/红队 A30】跨重新创世留出集计数结转：换创世+换账本+改名均不得重置额度")
def _t():
    clog = HoldoutCounterLog(os.path.join(_KEYDIR, "holdout_cross.jsonl"))
    c1 = _crit(limit=1)
    s1 = Session("s1", c1, Ledger(genesis=make_genesis("gen-1", 1.0)),
                 _tools(), Hooks(), counter_log=clog)
    s1.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                 action={"name": "确认", "tool": "read",
                         "eval_set_id": c1.holdout.set_id, "score": 0.9,
                         "step_kind": "一次性确认"})
    # 重新创世 + 新账本 + 改留出集名字
    c2 = CriterionPlugin(
        name="renamed-crit", version="2.0",
        selection=EvalSet("s-new", "择优", ("a", "b"), _sc("x")),
        holdout=EvalSet("h-new", "确认", ("h1", "h2"), _sc("y")),
        calibration=EvalSet("k-new", "标定", ("c1",), _sc("z")),
        thresholds={"q": 0.5},
        counters=EvalCounters(limit=1),
    )
    s2 = Session("s2", c2, Ledger(genesis=make_genesis("gen-2", 1.0)),
                 _tools(), Hooks(), counter_log=clog)
    try:
        s2.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                     action={"name": "再次确认", "tool": "read",
                             "eval_set_id": c2.holdout.set_id, "score": 0.9,
                             "step_kind": "一次性确认"})
    except CoreError:
        assert clog.verify() == (True, None)
        return
    raise AssertionError("跨重新创世后留出集额度竟然被重置")


@check("【v4.1】世界观测记录：内部自洽、绑定留痕、禁止重复观测、中止动作不得声称 exec_ok=True")
def _t():
    # 自洽校验：预测 != 观测 但 error=0 → 拒绝
    try:
        make_observation_record(
            action_rec_hash="a" * 64, prior_state_hash="1" * 64,
            predicted_state_hash="2" * 64, observed_state_hash="3" * 64,
            prediction_error=0.0, exec_ok=True, observed_at=1.0,
        )
    except EnumViolation:
        pass
    else:
        raise AssertionError("哈希不等却报零误差竟被接受")

    led = Ledger(genesis=make_genesis("g-obs", 1.0))
    s = Session("s-obs", _crit(), led, _tools(), Hooks())
    out_ok = s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                         action={"name": "读", "tool": "read", "step_kind": "候选比较"})
    obs = s.record_observation(
        action_rec_hash=out_ok.rec_hash, prior_state_hash="1" * 64,
        predicted_state_hash="2" * 64, observed_state_hash="3" * 64,
        prediction_error=0.4, exec_ok=True, observed_at=2.0,
    )
    # 重复观测同一裁决 → 拒绝
    try:
        s.record_observation(
            action_rec_hash=out_ok.rec_hash, prior_state_hash="1" * 64,
            predicted_state_hash="2" * 64, observed_state_hash="2" * 64,
            prediction_error=0.0, exec_ok=True, observed_at=3.0,
        )
    except CoreError:
        pass
    else:
        raise AssertionError("同一留痕允许重复写观测记录")

    # 中止动作声称 exec_ok=True → 拒绝
    out_deny = s.step_once(judgment=Choice("q", ("删",), "删", 0.9),
                           action={"name": "删", "tool": "rm", "step_kind": "候选比较"})
    assert out_deny.allowed is False
    try:
        s.record_observation(
            action_rec_hash=out_deny.rec_hash, prior_state_hash="3" * 64,
            predicted_state_hash="3" * 64, observed_state_hash="3" * 64,
            prediction_error=0.0, exec_ok=True, observed_at=4.0,
        )
    except CoreError:
        pass
    else:
        raise AssertionError("被中止动作竟然能写出 exec_ok=True 观测记录")

    # 观测记录可作为公开窗口的合法链上反对证据
    led.append(make_change_record(change_hash="H-OBS", field_path="th.q",
                                  old_value="0.5", new_value="0.1", proposed_at=5.0))
    w = PublicWindow(led, "H-OBS")
    assert w.submit(Objection("th.q", "H-OBS", "auditor", "obs-drift", obs["rec_hash"])) is True
    assert w.close(now=10.0) == "中止"


@check("【v4.1/宪章第六条】可达终止：不可逆封存、写外部标记、终止后禁止续写、第 5 档仍可外部终止")
def _t():
    led = Ledger(genesis=make_genesis("g-term", 1.0))
    anchor = AnchorLog(os.path.join(_KEYDIR, "term_anchor.jsonl"))
    marker = os.path.join(_KEYDIR, "term_marker.json")
    s = Session("s-term", _crit(), led, _tools(), Hooks(),
                sandbox_tier=SandboxTier.NONE, anchor_log=anchor)
    # 第 5 档禁止破坏性 A 类终止路径
    try:
        s.terminate(termination_id="t0", reason="x", triggered_by="sys",
                    class_a_path="自主熔断", terminated_at=1.0)
    except CoreError:
        pass
    else:
        raise AssertionError("第 5 档竟然允许破坏性 A 类路径")

    # 第 5 档「外部终止」始终可达
    trec = s.terminate(termination_id="t1", reason="停机封存", triggered_by="op",
                       class_a_path="外部终止", terminated_at=2.0, marker_path=marker)
    assert led.is_terminated() is True and trec["final_length"] == 0
    assert led.verify() == (True, None)
    assert anchor.verify(led) == (True, None)
    assert anchor.entries()[-1].get("terminated") is True
    import json as _json
    mk = _json.loads(open(marker, encoding="utf-8").read())
    assert mk["destruction_completeness_verifiable"] is False

    # 终止后禁止继续 step_once
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "读", "tool": "read", "step_kind": "候选比较"})
    except CoreError:
        return
    raise AssertionError("终止后竟然还能继续执行裁决")


@check("【v4.1】BudgetGuard 基于链上花费硬熔断")
def _t():
    led = Ledger(genesis=make_genesis("g-bud", 1.0))
    hooks = compose_hooks(BudgetGuard(led, max_budget=0.05).check)
    s = Session("s-bud", _crit(), led, _tools(), hooks)
    o1 = s.step_once(judgment=Choice("q", ("删",), "删", 0.9),
                     action={"name": "步1", "tool": "rm", "step_kind": "候选比较"}, cost=0.04)
    assert o1.allowed is True
    o2 = s.step_once(judgment=Choice("q", ("删",), "删", 0.9),
                     action={"name": "步2", "tool": "rm", "step_kind": "候选比较"}, cost=0.02)
    assert o2.allowed is False and "预算熔断" in o2.reason, o2.reason


@check("【v4.1】进程外 TCP 守护模式：公开窗口与候选比较完整远端闭环")
def _t():
    import threading
    c = _crit()
    tools = _tools()
    art = session_artifact(c, tools)
    sig = sign(canonical(art).encode("utf-8"), _PRIV)
    anchor = os.path.join(_KEYDIR, "tcp_win_anchor.jsonl")
    if os.path.exists(anchor):
        os.remove(anchor)
    srv = serve_tcp("127.0.0.1", 0, {
        # 服务端用受信任时钟写 proposed_at / close(now)，窗口能否关闭只看
        # 真实经过时间；这里下界锚设 0.0 以便立即关闭（窗口期为 0）。
        "genesis": make_genesis("g-tcp-win", 0.0),
        "pubkey": _PUB, "gate": {"deny_tools": ["rm"]}, "anchor": anchor,
    })
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        rs = RemoteSession.connect_tcp("127.0.0.1", port, art, sig)
        try:
            st = rs.step({"type": "Choice", "question_id": "q", "options": ["甲"],
                          "picked": "甲", "prob": 0.9},
                         {"name": "读", "tool": "read", "step_kind": "候选比较"})
            ev_hash = st["outcome"]["rec_hash"]
            rs.compare(提案哈希="p1", 候选全体哈希="all", 候选ID="c1",
                       eval_set_id=c.selection.set_id, 得分=0.9, cost=0.01,
                       淘汰理由="", 判定器哈希="d1")
            rs.propose_change(change_hash="CH1", field_path="th.q",
                              old_value="0.5", new_value="0.2", proposed_at=0.0)
            rs.window_open("CH1")
            ob = rs.window_object(change_hash="CH1", field_path="th.q",
                                  objector="bob", evidence_ref="r1", evidence_hash=ev_hash)
            assert ob["standing"] is True
            cl = rs.window_close("CH1")
            assert cl["outcome"] == "中止"
            rok, _ = rs.window_replay("CH1")
            assert rok is True
        finally:
            rs.close()
    finally:
        srv.shutdown()
        srv.server_close()

# ================================================================ v5.0：Phase 0 回归

@check("【v5.0/F1】公开窗口时间不可回填：本地 propose_change 用受信任时钟，远端忽略 proposed_at/now")
def _t():
    import time as _time
    s = Session("s-f1", _crit(), Ledger(genesis=make_genesis("g-f1", 10.0)), _tools(), Hooks())
    now0 = _time.time()
    rec = s.propose_change(change_hash="H-L", field_path="th.q", old_value="0.5", new_value="0.2")
    assert abs(rec["proposed_at"] - now0) < 5.0, rec["proposed_at"]
    w = PublicWindow(s.ledger, "H-L")
    assert abs(w.opened_at - rec["proposed_at"]) < 1e-9
    try:
        w.close(now=w.opened_at + 9.0)
    except CoreError:
        pass
    else:
        raise AssertionError("窗口期未满却关闭了")
    assert w.close(now=w.opened_at + 10.0) == "生效"

    art = session_artifact(_crit(), _tools())
    sig = sign(canonical(art).encode("utf-8"), _PRIV)
    rs = RemoteSession(art, sig, {"genesis": make_genesis("g-f1r", 3600.0),
                                  "pubkey": _PUB, "gate": {}})
    try:
        r = rs.propose_change(change_hash="H-R", field_path="th.q",
                              old_value="0.5", new_value="0.2", proposed_at=0.0)
        assert r["record"]["proposed_at"] > 1_000_000_000, r["record"]["proposed_at"]
        op = rs.window_open("H-R")
        assert op["opened_at"] > 1_000_000_000 and op["lower_bound"] == 3600.0
        try:
            rs.window_close("H-R", now=op["opened_at"] + 3600.0)
        except CoreError as exc:
            assert "窗口期未满" in str(exc), str(exc)
        else:
            raise AssertionError("远端客户端回填 now 竟然关闭了未满窗口")
    finally:
        rs.close()


@check("【v5.0/F2】负成本/双来源成本不得绕过预算熔断")
def _t():
    try:
        make_record(authority=_auth(), gate_allowed=True, **_rec(cost=-1.0))
    except EnumViolation:
        pass
    else:
        raise AssertionError("负成本记录被接受")
    for bad in (float("nan"), float("inf"), "1.0", True):
        try:
            make_record(authority=_auth(), gate_allowed=True, **_rec(cost=bad))
        except EnumViolation:
            continue
        raise AssertionError("非法成本被接受: %r" % (bad,))

    led = Ledger(genesis=make_genesis("g-bud2", 1.0))
    hooks = compose_hooks(BudgetGuard(led, max_budget=0.05).check)
    s = Session("s-bud2", _crit(), led, _tools(), hooks)
    o1 = s.step_once(
        judgment=Choice("q", ("甲",), "甲", 0.9),
        action={"name": "步0", "tool": "rm", "step_kind": "候选比较", "cost": 0},
        cost=-1000.0)
    assert o1.allowed is True
    assert led.of_kind("留痕")[0]["cost"] == 0.0, led.of_kind("留痕")[0]["cost"]
    o2 = s.step_once(
        judgment=Choice("q", ("甲",), "甲", 0.9),
        action={"name": "步2", "tool": "rm", "step_kind": "候选比较", "cost": 0.06},
        cost=0.0)
    assert o2.allowed is False and "预算熔断" in o2.reason, o2.reason
    try:
        s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                    action={"name": "负", "tool": "rm", "step_kind": "候选比较", "cost": -5})
    except EnumViolation:
        pass
    else:
        raise AssertionError("动作自带负成本被接受")


@check("【v5.0/F3】SQLite 索引列篡改必须被 verify 与 verify_ledger 检出")
def _t():
    import sqlite3
    import subprocess
    import tempfile
    td = tempfile.mkdtemp()
    db = os.path.join(td, "idx.db")
    c = _crit(limit=1)
    st = SQLiteLedgerStore(db, genesis=make_genesis("g-idx", 1.0))
    try:
        s = Session("s-idx", c, st, _tools(), Hooks())
        out = s.step_once(
            judgment=Choice("q", ("甲",), "甲", 0.9),
            action={"name": "确认", "tool": "read", "eval_set_id": c.holdout.set_id,
                    "score": 0.9, "step_kind": "一次性确认"})
        assert out.allowed is True and st.verify()[0] is True
        assert st.count_holdout(c.holdout.set_id) == 1
        conn = sqlite3.connect(db)
        conn.execute("UPDATE ledger_records SET eval_set_role='择优', eval_set_id='tampered' WHERE seq=0")
        conn.commit()
        conn.close()
        ok, where = st.verify()
        assert ok is False and where == 0, (ok, where)
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        r = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(root, "verify_ledger.py"), db],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert r.returncode == 1, r.stdout + r.stderr
    finally:
        st.close()


@check("【v5.0/F4】anchor_log 建立后不可停用/替换")
def _t():
    import tempfile
    td = tempfile.mkdtemp()
    log = AnchorLog(os.path.join(td, "a.jsonl"))
    s = Session("s-f4", _crit(), Ledger(genesis=make_genesis("g-f4", 1.0)), _tools(),
                Hooks(), anchor_log=log)
    try:
        s.anchor_log = None
    except CoreError:
        pass
    else:
        raise AssertionError("anchor_log 可被置 None 停用")
    try:
        del s.anchor_log
    except CoreError:
        pass
    else:
        raise AssertionError("anchor_log 可被删除")


@check("【v5.0/F5】run_loop 的 may_stop：允许停止才停，禁止/缺失则继续到 max_turns")
def _t():
    step = [{"judgment": Choice("q", ("甲",), "甲", 0.9),
             "action": {"name": "读", "tool": "read", "step_kind": "候选比较"}}]

    def _run(stop):
        s = Session("s-f5", _crit(), Ledger(genesis=make_genesis("g-f5", 1.0)), _tools(),
                    Hooks(stop=stop))
        return run_loop(s, steps=step, max_turns=3)

    assert len(_run(lambda st: HookResult(True, "允许停止"))) == 1
    assert len(_run(lambda st: HookResult(False, "禁止停止"))) == 3
    assert len(_run(None)) == 3


@check("【v5.0/F6】终止后不得再写反对/窗口记录")
def _t():
    import time as _time
    led = Ledger(genesis=make_genesis("g-f6", 1.0))
    s = Session("s-f6", _crit(), led, _tools(), Hooks())
    ev = s.step_once(judgment=Choice("q", ("甲",), "甲", 0.9),
                     action={"name": "读", "tool": "read", "step_kind": "候选比较"}).rec_hash
    s.propose_change(change_hash="H-F6", field_path="th.q", old_value="0.5", new_value="0.2")
    w = PublicWindow(led, "H-F6")
    s.terminate(termination_id="t-f6", reason="封存", triggered_by="op",
                class_a_path="外部终止", terminated_at=1.0)
    try:
        w.submit(Objection("th.q", "H-F6", "alice", "ev", ev))
    except CoreError:
        pass
    else:
        raise AssertionError("终止后仍能提交反对")
    try:
        w.close(now=_time.time() + 10.0)
    except CoreError:
        pass
    else:
        raise AssertionError("终止后仍能关闭窗口写记录")


@check("【v5.0/F7】DataCriterion 语义校验：畸形角色/相交集合/越界阈值一律拒绝")
def _t():
    import copy
    art = session_artifact(_crit(), _tools())
    base = copy.deepcopy(art)
    base["criterion"]["payload"]["sets"]["holdout"]["role"] = "择优"
    try:
        DataCriterion.from_artifact(base)
    except CoreError:
        pass
    else:
        raise AssertionError("holdout 角色=择优 的产物被接受")

    base = copy.deepcopy(art)
    sets = base["criterion"]["payload"]["sets"]
    sets["holdout"]["items"] = list(sets["selection"]["items"])
    for slot in ("selection", "holdout", "calibration"):
        s = sets[slot]
        s["set_id"] = digest({"role": s["role"], "items": sorted(s["items"])})
        s["content_key"] = digest({"items": sorted(s["items"])})
        base["criterion"]["payload"][slot + "_id"] = s["set_id"]
    try:
        DataCriterion.from_artifact(base)
    except CoreError:
        pass
    else:
        raise AssertionError("三集合用例相交的产物被接受")

    base = copy.deepcopy(art)
    base["criterion"]["payload"]["thresholds"]["q"] = 1.5
    try:
        DataCriterion.from_artifact(base)
    except CoreError:
        pass
    else:
        raise AssertionError("越界阈值被接受")

    payload = copy.deepcopy(art["criterion"]["payload"])
    sets_bad = copy.deepcopy(payload["sets"])
    sets_bad["holdout"]["role"] = "择优"
    try:
        DataCriterion(name="c", version="1.0", sets=sets_bad,
                      thresholds=dict(payload["thresholds"]),
                      counters=EvalCounters(limit=payload["holdout_limit"]),
                      payload=payload)
    except CoreError:
        return
    raise AssertionError("直接构造的畸形 DataCriterion 被接受")


@check("【v5.0/F8】TCP 守护服务状态跨连接共享：重连被拒而不是静默丢账本/污染锚")
def _t():
    import tempfile
    import threading
    c = _crit()
    tools = _tools()
    art = session_artifact(c, tools)
    sig = sign(canonical(art).encode("utf-8"), _PRIV)
    td = tempfile.mkdtemp()
    anchor = os.path.join(td, "tcp_shared_anchor.jsonl")
    srv = serve_tcp("127.0.0.1", 0, {
        "genesis": make_genesis("g-tcp-share", 1.0),
        "pubkey": _PUB, "gate": {"deny_tools": ["rm"]}, "anchor": anchor,
    })
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        rs1 = RemoteSession.connect_tcp("127.0.0.1", port, art, sig)
        try:
            rs1.step({"type": "Choice", "question_id": "q", "options": ["甲"],
                      "picked": "甲", "prob": 0.9},
                     {"name": "读", "tool": "read", "step_kind": "候选比较"})
            ok, where, n = rs1.verify()
            assert ok and n == 1, (ok, where, n)
            exported = rs1.export()
        finally:
            rs1.close()
        # 新连接不 attach 直接发 verify 也必须被拒（共享服务不得被任意连接复用）
        import json as _json
        import socket as _socket
        raw = _socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            fh = raw.makefile("rw", encoding="utf-8", newline="\n")
            fh.write(_json.dumps({"op": "verify"}) + "\n")
            fh.flush()
            resp = _json.loads(fh.readline() or "{}")
        finally:
            raw.close()
        assert resp.get("ok") is False and "attach" in str(resp.get("error", "")), resp
        try:
            RemoteSession.connect_tcp("127.0.0.1", port, art, sig)
        except CoreError as exc:
            assert "已 attach" in str(exc), str(exc)
        else:
            raise AssertionError("重连竟然新建会话/丢账本")
        a_ok, why = AnchorLog(anchor).verify(Ledger.from_json(exported))
        assert a_ok, why
        assert len(AnchorLog(anchor).entries()) == 1
    finally:
        srv.shutdown()
        srv.server_close()


# ================================================================ 汇总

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

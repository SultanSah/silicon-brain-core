# -*- coding: utf-8 -*-
"""最小可运行演示：一次会话、一个判据插件、两步决策。

运行：python3 demo.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from silicon_core import (Ledger, PluginRegistry, ToolDecl,  # noqa: E402
                          ToolRegistry, make_record)
from silicon_core.criterion import CriterionPlugin, EvalCounters, EvalSet  # noqa: E402
from silicon_core.governance import Hooks, HookResult, SandboxTier  # noqa: E402
from silicon_core.judgment import Choice, Noul, Score  # noqa: E402
from silicon_core.session import Session, run_loop  # noqa: E402


def main() -> int:
    print("=" * 62)
    print("硅基大脑 · 最小可运行演示")
    print("=" * 62)

    # ---- 1. 判据插件：三个互不相交的集合 ----
    crit = CriterionPlugin(
        name="demo-criterion", version="1.0",
        selection=EvalSet("选择集", "择优", ("sel-1", "sel-2"),
                          lambda s: float(s.get("正确率", 0.0))),
        holdout=EvalSet("留出集", "确认", ("hold-1", "hold-2", "hold-3"),
                        lambda s: float(s.get("正确率", 0.0))),
        calibration=EvalSet("校准集", "标定", ("cal-1",),
                            lambda s: float(s.get("正确率", 0.0))),
        resolution={50: (14.0, 0.5), 480: (6.0, 0.8)},
        thresholds={"读哪些文件": 0.5, "可以安全运行吗": 0.5, "值得继续吗": 0.0},
        counters=EvalCounters(limit=3),
    )
    print("\n[1] 判据插件已装载")
    print("    插件身份:", crit.as_plugin().pid)
    print("    三个集合两两不相交:", crit.selection.set_id != crit.holdout.set_id)
    print("    留出集确认上限 K =", crit.counters.limit)
    print("    已登记阈值:", crit.thresholds)

    # ---- 2. 工具注册表：风险等级的权威来源（调用处不得自报 is_risky）----
    tools = ToolRegistry()
    tools.declare(ToolDecl("read", "可逆"))
    tools.declare(ToolDecl("rm", "不可逆"))
    print("\n[2] 工具已声明（风险等级由注册表派生，不在调用处自报）")
    for n in tools.names():
        d = tools.get(n)
        print("    %-6s 风险=%-4s is_risky=%s" % (n, d.risk, d.is_risky))

    # ---- 3. 钩子：高风险动作需人工确认 ----
    def pre_tool_use(action):
        if action.get("tool") == "rm":
            return HookResult(False, "删除类动作需人工确认（本演示直接拒绝）")
        return HookResult(True, "放行")

    hooks = Hooks(pre_tool_use=pre_tool_use,
                  stop=lambda st: HookResult(True, "允许停止"))

    # ---- 3. 会话：钉住判据版本 ----
    led = Ledger(genesis="genesis-demo")
    sess = Session("demo-session", crit, led, tools, hooks,
                  sandbox_tier=SandboxTier.RULES)
    reg = PluginRegistry()
    reg.register(crit.as_plugin())
    print("\n[3] 会话已建立，钉住判据版本")
    print("    钉住:", sess.pin.resolve(reg, "demo-criterion").pid)

    # ---- 4. 跑三步 ----
    steps = [
        # 步骤一：读哪些文件（Score 排序）
        {"judgment": Score("读哪些文件", 0.82, 0.9, "相关度"),
         "action": {"name": "读取候选片段", "tool": "read",
                    "step_kind": "候选比较", "cost": 0.001, "duration": 0.05}},
        # 步骤二：删除文件（高风险 → 钩子拦下）
        {"judgment": Choice("可以安全运行吗", ("删", "不删"), "删", 0.95),
         "action": {"name": "删除临时文件", "tool": "rm",
                    "step_kind": "候选比较", "cost": 0.002, "duration": 0.01}},
        # 步骤三：不启动（一等选项）
        {"judgment": Noul("值得继续吗", "证据不足", 0.4),
         "action": {"name": "不启动", "tool": None,
                    "step_kind": "候选比较", "cost": 0.0, "duration": 0.0}},
    ]

    print("\n[4] 运行最小循环")
    outs = run_loop(sess, steps=steps)
    for o in outs:
        print("    turn=%d step=%d 动作=%-12s 放行=%-5s %s"
              % (o.turn, o.step, o.action, o.allowed, o.reason))

    print("\n[5] 因果簿（每条记录字段齐备，缺一写不进去）")
    for r in led.records:
        print("    step=%d %-12s status=%-4s role=%s step_kind=%s"
              % (r["step"], r["action"], r["status"], r["eval_set_role"], r["step_kind"]))
    ok, where = led.verify()
    print("    链校验:", "完好" if ok else "断裂于 %s" % where)

    # ---- 5. 留出集一次性确认 ----
    print("\n[6] 留出集一次性确认（上限 K=%d）" % crit.counters.limit)
    for i in range(4):
        ok, msg = crit.confirm_once({"正确率": 0.9 - i * 0.1})
        print("    第 %d 次: %s %s" % (i + 1, "通过" if ok else "拒绝", msg))

    # ---- 6. 尝试把留出集得分用于候选比较 → 应被拒绝 ----
    print("\n[7] 尝试把留出集得分用于候选比较（应被写入层拒绝）")
    try:
        make_record(authority=sess.authority, turn=9, step=1,
                    question_type="Choice", question_id="q",
                    choice="甲", action="比较候选", tool="read", duration=0.0,
                    cost=0.0, gate_allowed=True,
                    eval_set_id=crit.holdout.set_id, score=0.9,
                    step_kind="候选比较", judgment_hash="0" * 64)
        print("    ✗ 竟然写进去了——这是缺陷")
        return 1
    except Exception as exc:  # noqa: BLE001
        print("    ✓ 写入层拒绝:", exc)

    print("\n演示完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())

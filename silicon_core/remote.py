# -*- coding: utf-8 -*-
"""进程外账本与闸门：把信任边界移出进程。

为什么需要它：授权对象可伪造、手工伪造记录入链、`_record` 可直接调用、
会话冻结可被 `__dict__`/copy/pickle 绕过——这四条在同一个 Python 进程里
**修不了**（没有能力安全）。把账本、判据载荷、工具表与钩子放进独立进程后，
客户端手里没有账本也没有授权对象，只能请求；记录由服务端派生并入链。

诚实边界：
- 同用户的进程仍可 ptrace 或杀掉服务——这是「独立进程」而非「独立机器」。
- 客户端可以自己起一个假服务，那等于**另一条谱系**：靠创世指纹与锚文件副本发现。
- 钩子规则由运维方的配置给出，不接受客户端代码。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any, Dict, Optional, Tuple

from . import CoreError, Ledger, ToolDecl, ToolRegistry, canonical
from .criterion import DataCriterion
from .governance import HookResult, Hooks
from .judgment import Choice, Noul, Score
from .session import Session
from .trust import AnchorLog, TrustRoot

__all__ = ["serve_stdio", "RemoteSession", "hooks_from_spec", "build_judgment"]


def hooks_from_spec(spec: Dict[str, Any]) -> Hooks:
    """由运维方配置构造钩子。**不接受客户端代码**——闸门规则是数据。"""
    deny = set(spec.get("deny_tools", ())) if isinstance(spec, dict) else set()

    def pre_tool_use(action: Dict[str, Any]) -> HookResult:
        tool = action.get("tool")
        if tool in deny:
            return HookResult(False, "工具 %s 被闸门规则拒绝" % tool)
        return HookResult(True, "放行")

    return Hooks(pre_tool_use=pre_tool_use,
                 stop=lambda st: HookResult(True, "允许停止"))


def build_judgment(data: Dict[str, Any]) -> Any:
    """把客户端传来的判断数据还原成类型化判断——固化在服务端做。"""
    if not isinstance(data, dict):
        raise CoreError("判断必须是对象")
    kind = data.get("type")
    if kind == "Choice":
        if not isinstance(data.get("options"), (list, tuple)):
            raise CoreError("Choice 的 options 必须是数组")
        return Choice(question_id=data["question_id"], options=tuple(data["options"]),
                      picked=data["picked"], prob=data["prob"])
    if kind == "Score":
        return Score(question_id=data["question_id"], value=data["value"],
                     prob=data["prob"], unit=data.get("unit", "1"))
    if kind == "Noul":
        return Noul(question_id=data["question_id"], reason=data["reason"],
                    prob=data["prob"])
    raise CoreError("未知判断类型: %r" % (kind,))


def _tools_from_artifact(artifact: Dict[str, Any]) -> ToolRegistry:
    tools = artifact.get("tools") if isinstance(artifact, dict) else None
    decls = tools.get("tools") if isinstance(tools, dict) else None
    if not isinstance(decls, list):
        raise CoreError("会话产物缺工具表")
    reg = ToolRegistry()
    for d in decls:
        if not isinstance(d, list) or len(d) != 3:
            raise CoreError("工具声明格式非法")
        reg.declare(ToolDecl(name=d[0], risk=d[1], permission_level=d[2]))
    return reg


class _Server:
    """服务端：持有账本、判据载荷、工具表、钩子与信任根。"""

    def __init__(self) -> None:
        self.cfg: Dict[str, Any] = {}
        self.session: Optional[Session] = None

    def handle(self, req: Dict[str, Any]) -> Dict[str, Any]:
        op = req.get("op")
        if op == "config":
            cfg = req.get("config")
            if not isinstance(cfg, dict) or "pubkey" not in cfg or "genesis" not in cfg:
                raise CoreError("配置必须含 genesis 与 pubkey")
            self.cfg = cfg
            return {"ok": True}
        if op == "attach":
            artifact, sig = req.get("artifact"), req.get("sig")
            trust = TrustRoot(self.cfg["pubkey"], artifact, sig)      # 服务端用自己的公钥
            criterion = DataCriterion.from_artifact(artifact)
            tools = _tools_from_artifact(artifact)
            ledger = Ledger(genesis=self.cfg["genesis"])
            anchor = self.cfg.get("anchor")
            self.session = Session("remote", criterion, ledger, tools,
                                   hooks_from_spec(self.cfg.get("gate", {})),
                                   trust=trust,
                                   anchor_log=AnchorLog(anchor) if anchor else None)
            return {"ok": True, "criterion_pid": criterion.as_plugin().pid}
        if self.session is None:
            raise CoreError("尚未 attach")
        if op == "step":
            judgment = build_judgment(req.get("judgment"))
            action = req.get("action")
            if not isinstance(action, dict):
                raise CoreError("action 必须是对象")
            out = self.session.step_once(judgment=judgment, action=action,
                                         cost=req.get("cost", 0.0),
                                         duration=req.get("duration", 0.0))
            rec = self.session.ledger.records[-1]
            return {"ok": True,
                    "outcome": {"turn": out.turn, "step": out.step, "action": out.action,
                                "allowed": out.allowed, "reason": out.reason},
                    "record": {k: v for k, v in rec.items()
                               if k not in ("prev_hash", "chain_hash")}}
        if op == "verify":
            ok, where = self.session.ledger.verify()
            return {"ok": True, "chain_ok": ok, "where": where,
                    "length": len(self.session.ledger.records)}
        if op == "export":
            return {"ok": True, "ledger": self.session.ledger.to_json()}
        if op == "anchor":
            if self.session.anchor_log is None:
                raise CoreError("服务端未配置锚文件")
            return {"ok": True, "entry": self.session.anchor(self.session.anchor_log)}
        raise CoreError("未知操作: %r" % (op,))


def serve_stdio(stdin, stdout) -> int:
    """服务端主循环：每行一个 JSON 请求，每行一个 JSON 响应。

    第一条请求必须是 `{"op": "config", "config": {...}}`——配置由运维方给出。
    """
    server = _Server()
    for line in stdin:
        if not line.strip():
            continue
        try:
            resp = server.handle(json.loads(line))
        except Exception as exc:  # noqa: BLE001
            resp = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
        stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        stdout.flush()
    return 0


class RemoteSession:
    """瘦客户端：**没有账本、没有授权对象、没有钩子**，只能请求。

    签名产物由调用方提供（通常来自 `session_artifact` + `sign`）；
    服务端用**运维方配置里的公钥**验签，客户端换不了。
    """

    def __init__(self, artifact: Dict[str, Any], sig: str, config: Dict[str, Any],
                 python: Optional[str] = None) -> None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self._proc = subprocess.Popen(
            [python or sys.executable, os.path.join(root, "remote_server.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self._req({"op": "config", "config": config})
        self._req({"op": "attach", "artifact": artifact, "sig": sig})

    def _req(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            raise CoreError("账本服务已退出")
        resp = json.loads(line)
        if not resp.get("ok"):
            raise CoreError("账本服务拒绝: %s" % resp.get("error"))
        return resp

    def step(self, judgment: Dict[str, Any], action: Dict[str, Any],
             cost: float = 0.0, duration: float = 0.0) -> Dict[str, Any]:
        return self._req({"op": "step", "judgment": judgment, "action": action,
                          "cost": cost, "duration": duration})

    def verify(self) -> Tuple[bool, Optional[int], int]:
        r = self._req({"op": "verify"})
        return r["chain_ok"], r["where"], r["length"]

    def export(self) -> str:
        return self._req({"op": "export"})["ledger"]

    def close(self) -> None:
        try:
            self._proc.stdin.close()
        finally:
            self._proc.wait(timeout=10)

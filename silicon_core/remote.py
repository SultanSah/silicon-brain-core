# -*- coding: utf-8 -*-
"""进程外账本与闸门：把信任边界真正移出进程。

v4.1 加固：
1. **配置信道与客户端彻底分离**：服务端启动时由运维方通过 `--config <file>` 注入并锁定配置，
   锁定后拒绝客户端协议发来的任何 `{"op": "config"}` 请求。
2. **支持独立 TCP 本地守护进程**（`serve_tcp` / `RemoteSession.connect_tcp`），客户端不拉起
   服务端、接触不到配置文件、账本、授权对象、公钥或钩子。
3. **补齐完整治理与世界模型协议**：除 `step / verify / export / anchor` 外，新增
   `observe / compare / propose_change / window_open / window_object / window_close /
   window_replay / terminate / may_stop`，并支持 `sandbox_tier`、`ledger_db`（SQLite WAL）、
   `counter_log`（跨重新创世留出集计数）与 `gate.max_budget`（链上预算熔断）。
"""
from __future__ import annotations

import json
import os
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from . import (
    CoreError, Ledger, ToolDecl, ToolRegistry, canonical, make_change_record,
)
from .criterion import DataCriterion
from .governance import (
    BudgetGuard, HookResult, Hooks, Objection, PublicWindow, SandboxTier,
    compose_hooks,
)
from .judgment import Choice, Noul, Score
from .session import Session
from .storage import SQLiteLedgerStore
from .trust import AnchorLog, HoldoutCounterLog, TrustRoot

__all__ = [
    "serve_stdio", "serve_tcp", "RemoteSession", "hooks_from_spec",
    "build_judgment",
]


def hooks_from_spec(spec: Dict[str, Any], ledger: Any = None) -> Hooks:
    """由运维方配置构造钩子。**不接受客户端代码**——闸门规则是数据。"""
    deny = set(spec.get("deny_tools", ())) if isinstance(spec, dict) else set()
    max_budget = spec.get("max_budget") if isinstance(spec, dict) else None

    def deny_guard(action: Dict[str, Any]) -> HookResult:
        tool = action.get("tool")
        if tool in deny:
            return HookResult(False, "工具 %s 被闸门规则拒绝" % tool)
        return HookResult(True, "放行")

    guards = [deny_guard]
    if max_budget is not None and ledger is not None:
        bg = BudgetGuard(ledger, max_budget)
        guards.append(bg.check)

    return compose_hooks(*guards, stop=lambda st: HookResult(True, "允许停止"))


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


def _validate_config(cfg: Any) -> Dict[str, Any]:
    if not isinstance(cfg, dict) or "pubkey" not in cfg or "genesis" not in cfg:
        raise CoreError("配置必须含 genesis 与 pubkey")
    return dict(cfg)


class _Server:
    """服务端：持有账本、判据载荷、工具表、钩子、信任根、跨创世计数日志与公开窗口。"""

    def __init__(self, operator_config: Optional[Dict[str, Any]] = None) -> None:
        self.cfg: Dict[str, Any] = {}
        self._config_locked: bool = False
        self.session: Optional[Session] = None
        self._owner: Any = None          # 拥有已 attach 会话的连接令牌（stdio 模式为 None）
        self._windows: Dict[str, PublicWindow] = {}
        if operator_config is not None:
            self.cfg = _validate_config(operator_config)
            self._config_locked = True

    def close(self) -> None:
        if self.session is not None and isinstance(self.session.ledger, SQLiteLedgerStore):
            self.session.ledger.close()

    def _strip_chain(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in rec.items() if k not in ("prev_hash", "chain_hash")}

    def handle(self, req: Dict[str, Any], owner: Any = None) -> Dict[str, Any]:
        if not isinstance(req, dict):
            raise CoreError("请求必须是对象")
        op = req.get("op")
        if op == "config":
            if self._config_locked:
                raise CoreError("服务端配置已由运维方锁定，拒绝客户端修改配置")
            self.cfg = _validate_config(req.get("config"))
            self._config_locked = True
            return {"ok": True}
        if op == "attach":
            if not self.cfg:
                raise CoreError("服务端尚未配置")
            if self.session is not None:
                raise CoreError("会话已 attach，升级请开新会话")
            artifact, sig = req.get("artifact"), req.get("sig")
            trust = TrustRoot(self.cfg["pubkey"], artifact, sig)
            criterion = DataCriterion.from_artifact(artifact)
            tools = _tools_from_artifact(artifact)
            ledger_db = self.cfg.get("ledger_db")
            if ledger_db:
                ledger: Any = SQLiteLedgerStore(ledger_db, genesis=self.cfg["genesis"])
            else:
                ledger = Ledger(genesis=self.cfg["genesis"])
            anchor = self.cfg.get("anchor")
            counter_log_path = self.cfg.get("counter_log")
            tier = self.cfg.get("sandbox_tier", SandboxTier.RULES)
            session_id = req.get("session_id")
            if type(session_id) is not str or not session_id:
                session_id = "remote"
            self.session = Session(
                session_id, criterion, ledger, tools,
                hooks_from_spec(self.cfg.get("gate", {}), ledger=ledger),
                sandbox_tier=tier,
                trust=trust,
                anchor_log=AnchorLog(anchor) if anchor else None,
                counter_log=HoldoutCounterLog(counter_log_path) if counter_log_path else None,
            )
            self._owner = owner
            return {"ok": True, "criterion_pid": criterion.as_plugin().pid,
                    "sandbox_tier": tier}
        if self.session is None:
            raise CoreError("尚未 attach")
        # 共享服务只允许 attach 的那条连接操作会话：新连接即使不 attach 直接发
        # step/verify/export 也必须被拒绝（否则会话可被任意重连复用）。
        if owner is not None and self._owner is not None and owner is not self._owner:
            raise CoreError("该连接未 attach 本会话（会话属于另一连接），拒绝复用")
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
                                "allowed": out.allowed, "reason": out.reason,
                                "rec_hash": out.rec_hash},
                    "record": self._strip_chain(rec)}
        if op == "observe":
            rec = self.session.record_observation(
                action_rec_hash=req.get("action_rec_hash"),
                prior_state_hash=req.get("prior_state_hash"),
                predicted_state_hash=req.get("predicted_state_hash"),
                observed_state_hash=req.get("observed_state_hash"),
                prediction_error=req.get("prediction_error"),
                exec_ok=req.get("exec_ok"),
                observed_at=req.get("observed_at"),
            )
            return {"ok": True, "record": self._strip_chain(rec)}
        if op == "compare":
            fields = req.get("fields")
            if not isinstance(fields, dict):
                raise CoreError("compare 的 fields 必须是对象")
            rec = self.session.record_comparison(**fields)
            return {"ok": True, "record": self._strip_chain(rec)}
        if op == "propose_change":
            self.session._assert_active()
            # 时间戳由服务端受信任时钟写入：客户端传来的 proposed_at 一律忽略，
            # 否则提案方回填时间即可零等待关闭公开窗口（F1）。
            rec = make_change_record(
                change_hash=req.get("change_hash"),
                field_path=req.get("field_path"),
                old_value=req.get("old_value"),
                new_value=req.get("new_value"),
                proposed_at=time.time(),
            )
            self.session.ledger.append(rec)
            self.session._auto_anchor()
            return {"ok": True, "record": self._strip_chain(rec)}
        if op == "window_open":
            self.session._assert_active()
            ch = req.get("change_hash")
            w = PublicWindow(self.session.ledger, ch)
            self._windows[ch] = w
            return {"ok": True, "change_hash": ch,
                    "change_fields": list(w.change_fields),
                    "opened_at": w.opened_at, "lower_bound": w.lower_bound}
        if op == "window_object":
            self.session._assert_active()
            ch = req.get("change_hash")
            w = self._windows.get(ch) or PublicWindow(self.session.ledger, ch)
            self._windows[ch] = w
            standing = w.submit(Objection(
                field_path=req.get("field_path", ""),
                change_hash=req.get("obj_change_hash", ch),
                objector=req.get("objector", ""),
                evidence_ref=req.get("evidence_ref", ""),
                evidence_hash=req.get("evidence_hash", ""),
            ))
            self.session._auto_anchor()
            return {"ok": True, "standing": standing}
        if op == "window_close":
            self.session._assert_active()
            ch = req.get("change_hash")
            w = self._windows.get(ch) or PublicWindow(self.session.ledger, ch)
            self._windows[ch] = w
            # 关闭时刻同样取服务端受信任时钟，忽略客户端 now（F1）。
            outcome = w.close(now=time.time())
            self.session._auto_anchor()
            return {"ok": True, "outcome": outcome}
        if op == "window_replay":
            ch = req.get("change_hash")
            w = self._windows.get(ch) or PublicWindow(self.session.ledger, ch)
            ok, where = w.replay()
            return {"ok": True, "replay_ok": ok, "where": where}
        if op == "terminate":
            rec = self.session.terminate(
                termination_id=req.get("termination_id"),
                reason=req.get("reason"),
                triggered_by=req.get("triggered_by"),
                class_a_path=req.get("class_a_path"),
                terminated_at=req.get("terminated_at"),
                marker_path=self.cfg.get("termination_marker"),
            )
            return {"ok": True, "record": self._strip_chain(rec)}
        if op == "may_stop":
            st = req.get("state", {})
            if not isinstance(st, dict):
                raise CoreError("state 必须是对象")
            return {"ok": True, "allow": self.session.may_stop(st)}
        if op == "verify":
            ok, where = self.session.ledger.verify()
            length = (len(self.session.ledger)
                      if isinstance(self.session.ledger, SQLiteLedgerStore)
                      else len(self.session.ledger.records))
            return {"ok": True, "chain_ok": ok, "where": where, "length": length,
                    "terminated": self.session.ledger.is_terminated()}
        if op == "export":
            return {"ok": True, "ledger": self.session.ledger.to_json()}
        if op == "anchor":
            if self.session.anchor_log is None:
                raise CoreError("服务端未配置锚文件")
            return {"ok": True, "entry": self.session.anchor(self.session.anchor_log)}
        raise CoreError("未知操作: %r" % (op,))


def serve_stdio(stdin, stdout,
                operator_config: Optional[Dict[str, Any]] = None) -> int:
    """服务端主循环：每行一个 JSON 请求，每行一个 JSON 响应。

    传入 `operator_config` 时配置立即锁定，拒绝客户端发送 `op="config"`。
    """
    server = _Server(operator_config=operator_config)
    try:
        for line in stdin:
            if not line.strip():
                continue
            try:
                resp = server.handle(json.loads(line))
            except Exception as exc:  # noqa: BLE001
                resp = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
    finally:
        server.close()
    return 0


class _TCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr: Tuple[str, int], operator_config: Dict[str, Any]) -> None:
        self.operator_config = _validate_config(operator_config)
        # 服务端状态在连接间共享：重连/多客户端看到同一个账本、会话与窗口（F8）。
        self.state = _Server(operator_config=self.operator_config)
        self.state_lock = threading.Lock()
        super().__init__(addr, _TCPHandler)

    def server_close(self) -> None:
        try:
            self.state.close()
        finally:
            super().server_close()


class _TCPHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        srv = self.server  # type: ignore[assignment]
        owner = object()   # 每个 TCP 连接一个独立令牌
        try:
            for raw in self.rfile:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                    with srv.state_lock:  # type: ignore[attr-defined]
                        resp = srv.state.handle(req, owner=owner)  # type: ignore[attr-defined]
                except Exception as exc:  # noqa: BLE001
                    resp = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
                self.wfile.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()
        finally:
            pass


def serve_tcp(host: str, port: int, operator_config: Dict[str, Any]) -> _TCPServer:
    """创建运维方配置的 TCP 守护服务（调用方再调用 serve_forever）。"""
    return _TCPServer((host, port), operator_config)


class RemoteSession:
    """瘦客户端：**没有账本、没有授权对象、没有钩子**，只能请求。

    两种建立方式：
    1. `RemoteSession(artifact, sig, config)`：由运维方配置文件（`--config`）拉起子进程，
       配置不经过客户端协议信道；
    2. `RemoteSession.connect_tcp(host, port, artifact, sig)`：连接运维方已独立启动的
       TCP 守护服务，客户端全程无权接触或修改任何服务端配置。
    """

    def __init__(self, artifact: Dict[str, Any], sig: str,
                 config: Optional[Dict[str, Any]] = None,
                 python: Optional[str] = None,
                 session_id: str = "remote",
                 _sock: Optional[socket.socket] = None) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._sock: Optional[socket.socket] = _sock
        self._rfile: Any = None
        self._wfile: Any = None
        self._tmp_cfg: Optional[str] = None
        if _sock is not None:
            self._rfile = _sock.makefile("r", encoding="utf-8")
            self._wfile = _sock.makefile("w", encoding="utf-8")
        else:
            if config is None:
                raise CoreError("未指定 TCP 连接时必须提供运维方 config")
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            fd, cfg_path = tempfile.mkstemp(prefix="silicon_op_cfg_", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(config, fh, ensure_ascii=False)
            self._tmp_cfg = cfg_path
            self._proc = subprocess.Popen(
                [python or sys.executable, "-X", "utf8",
                 os.path.join(root, "remote_server.py"),
                 "--config", cfg_path],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
                encoding="utf-8", errors="replace",
            )
            self._rfile = self._proc.stdout
            self._wfile = self._proc.stdin
        try:
            self._req({"op": "attach", "artifact": artifact, "sig": sig,
                       "session_id": session_id})
        except Exception:
            self.close()
            raise

    @classmethod
    def connect_tcp(cls, host: str, port: int, artifact: Dict[str, Any],
                    sig: str, session_id: str = "remote",
                    timeout: float = 10.0) -> "RemoteSession":
        """连接运维方独立启动的 TCP 守护进程。"""
        sock = socket.create_connection((host, port), timeout=timeout)
        return cls(artifact=artifact, sig=sig, config=None,
                   session_id=session_id, _sock=sock)

    def _req(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._wfile.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._wfile.flush()
        line = self._rfile.readline()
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

    def observe(self, *, action_rec_hash: str, prior_state_hash: str,
                predicted_state_hash: str, observed_state_hash: str,
                prediction_error: float, exec_ok: bool,
                observed_at: float) -> Dict[str, Any]:
        return self._req({
            "op": "observe",
            "action_rec_hash": action_rec_hash,
            "prior_state_hash": prior_state_hash,
            "predicted_state_hash": predicted_state_hash,
            "observed_state_hash": observed_state_hash,
            "prediction_error": prediction_error,
            "exec_ok": exec_ok,
            "observed_at": observed_at,
        })

    def compare(self, **fields: Any) -> Dict[str, Any]:
        return self._req({"op": "compare", "fields": fields})

    def propose_change(self, *, change_hash: str, field_path: str,
                       old_value: str, new_value: str,
                       proposed_at: float) -> Dict[str, Any]:
        return self._req({
            "op": "propose_change", "change_hash": change_hash,
            "field_path": field_path, "old_value": old_value,
            "new_value": new_value, "proposed_at": proposed_at,
        })

    def window_open(self, change_hash: str) -> Dict[str, Any]:
        return self._req({"op": "window_open", "change_hash": change_hash})

    def window_object(self, *, change_hash: str, field_path: str,
                      objector: str, evidence_ref: str,
                      evidence_hash: str,
                      obj_change_hash: Optional[str] = None) -> Dict[str, Any]:
        return self._req({
            "op": "window_object", "change_hash": change_hash,
            "obj_change_hash": obj_change_hash if obj_change_hash is not None else change_hash,
            "field_path": field_path, "objector": objector,
            "evidence_ref": evidence_ref, "evidence_hash": evidence_hash,
        })

    def window_close(self, change_hash: str, now: Optional[float] = None) -> Dict[str, Any]:
        # 兼容旧签名；服务端忽略 now，使用自己的受信任时钟。
        return self._req({"op": "window_close", "change_hash": change_hash})

    def window_replay(self, change_hash: str) -> Tuple[bool, Optional[str]]:
        r = self._req({"op": "window_replay", "change_hash": change_hash})
        return r["replay_ok"], r["where"]

    def terminate(self, *, termination_id: str, reason: str, triggered_by: str,
                  class_a_path: str, terminated_at: float) -> Dict[str, Any]:
        return self._req({
            "op": "terminate", "termination_id": termination_id,
            "reason": reason, "triggered_by": triggered_by,
            "class_a_path": class_a_path, "terminated_at": terminated_at,
        })

    def may_stop(self, state: Dict[str, Any]) -> bool:
        return bool(self._req({"op": "may_stop", "state": state})["allow"])

    def verify(self) -> Tuple[bool, Optional[int], int]:
        r = self._req({"op": "verify"})
        return r["chain_ok"], r["where"], r["length"]

    def export(self) -> str:
        return self._req({"op": "export"})["ledger"]

    def close(self) -> None:
        try:
            if self._wfile is not None:
                try:
                    self._wfile.close()
                except Exception:
                    pass
            if self._rfile is not None:
                try:
                    self._rfile.close()
                except Exception:
                    pass
            if self._sock is not None:
                try:
                    self._sock.close()
                except Exception:
                    pass
            if self._proc is not None:
                self._proc.wait(timeout=10)
        finally:
            if self._tmp_cfg and os.path.exists(self._tmp_cfg):
                try:
                    os.remove(self._tmp_cfg)
                except OSError:
                    pass

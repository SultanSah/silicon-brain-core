# -*- coding: utf-8 -*-
"""可插拔隔离沙箱执行器与超时 fail-closed HITL 钩子。

设计契约：
1. 本机零依赖开箱即用：`SubprocessSandbox`（独立子进程 + 脱敏环境 + 临时工作目录 +
   超时强杀 + stdin/stdout JSON IPC，绝不在主进程内 `exec()`），对应 `SandboxTier.RULES`；
2. 容器原生隔离：`DockerSandbox`（检测到可用 Docker 时自动启用 `--network=none`、
   `--cap-drop=ALL`、`--security-opt=no-new-privileges:true`、`--user=nobody`、
   `--read-only` + 内存/CPU 限额 + stdin JSON 传参，零字符串注入），对应 `SandboxTier.NATIVE`；
3. `GovernedExecutor` 强制所有工具执行必须经过 L0 `Session`/`RemoteSession` 闸门——
   未放行或结论为「不启动」时，沙箱**绝不启动**。
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from silicon_core import CoreError, ToolDecl
from silicon_core.governance import HookResult, SandboxTier

from .state import StatePatch

__all__ = [
    "ToolSpec", "ExecutionResult", "SandboxExecutor", "SubprocessSandbox",
    "DockerSandbox", "GovernedExecutor", "detect_best_sandbox", "make_hitl_guard",
]

#: 子进程与容器通用的隔离运行包装器：通过 stdin 读取 JSON，零字符串拼接防注入
_ISOLATED_RUNNER = """\
import json, sys, traceback

payload = json.loads(sys.stdin.read())
code = payload["script"]
args = payload["args"]
ns = {"__name__": "__sandbox__"}
try:
    exec(compile(code, "<sandbox_tool>", "exec"), ns, ns)
    fn = ns.get("run")
    if not callable(fn):
        raise RuntimeError("工具脚本必须定义可调用的 run(args) 函数")
    res = fn(args)
    if not isinstance(res, dict):
        res = {"output": res}
    sys.stdout.write(json.dumps({"ok": True, "result": res}, ensure_ascii=False))
except Exception:
    sys.stdout.write(json.dumps({
        "ok": False,
        "error": traceback.format_exc(),
    }, ensure_ascii=False))
    sys.exit(1)
"""

#: 剥离敏感凭据的环境变量白名单（绝不把 LLM API Key / GitHub Token 漏给工具子进程）
_SAFE_ENV_KEYS = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "LANG", "LC_ALL",
                  "TMP", "TEMP", "TMPDIR")


def _clean_env() -> Dict[str, str]:
    env: Dict[str, str] = {}
    for k in _SAFE_ENV_KEYS:
        if k in os.environ:
            env[k] = os.environ[k]
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONUTF8"] = "1"
    return env


@dataclass(frozen=True)
class ToolSpec:
    """工具执行规约：绑定 L0 ToolDecl 风险声明与隔离脚本。"""

    decl: ToolDecl
    script: str
    timeout_s: float = 5.0
    description: str = ""

    def __post_init__(self) -> None:
        if type(self.decl) is not ToolDecl:
            raise CoreError("ToolSpec.decl 必须是 ToolDecl 本体")
        if type(self.script) is not str or not self.script.strip():
            raise CoreError("ToolSpec.script 必须是非空 Python 脚本字符串")
        if isinstance(self.timeout_s, bool) or self.timeout_s <= 0:
            raise CoreError("ToolSpec.timeout_s 必须是正数")


@dataclass(frozen=True)
class ExecutionResult:
    """隔离沙箱执行结果。"""

    ok: bool
    output: Any
    error: str
    exit_code: int
    duration_s: float
    sandbox_tier: int
    observed_patch: Optional[StatePatch] = None


class SandboxExecutor:
    """隔离沙箱抽象接口。"""

    tier: int = SandboxTier.NONE

    def execute(self, spec: ToolSpec, args: Dict[str, Any]) -> ExecutionResult:
        raise NotImplementedError


def _parse_runner_output(stdout: str, stderr: str, returncode: int,
                         duration_s: float, tier: int) -> ExecutionResult:
    text = stdout.strip()
    if not text:
        return ExecutionResult(
            ok=False, output=None,
            error=stderr.strip() or ("沙箱无输出（exit=%d）" % returncode),
            exit_code=returncode, duration_s=duration_s, sandbox_tier=tier,
        )
    try:
        data = json.loads(text)
    except ValueError:
        return ExecutionResult(
            ok=False, output=None,
            error="沙箱输出非合法 JSON: %s" % text[:200],
            exit_code=returncode, duration_s=duration_s, sandbox_tier=tier,
        )
    if data.get("ok") is True and returncode == 0:
        res = data.get("result") or {}
        patch = None
        if isinstance(res, dict) and isinstance(res.get("observed_patch"), dict):
            patch = StatePatch.from_dict(res["observed_patch"])
        return ExecutionResult(
            ok=True, output=res.get("output", res), error="",
            exit_code=0, duration_s=duration_s, sandbox_tier=tier,
            observed_patch=patch,
        )
    return ExecutionResult(
        ok=False, output=None,
        error=str(data.get("error") or stderr.strip() or "未知执行失败"),
        exit_code=returncode if returncode != 0 else 1,
        duration_s=duration_s, sandbox_tier=tier,
    )


class SubprocessSandbox(SandboxExecutor):
    """零依赖 OS 子进程隔离沙箱（脱敏环境 + 临时工作目录 + 超时强杀）。

    对应 `SandboxTier.RULES`（第 3 档）：隔离主进程内存与环境变量，但不提供内核级网络/命名空间隔离。
    """

    tier: int = SandboxTier.RULES

    def __init__(self, python: Optional[str] = None) -> None:
        self._python = python or sys.executable

    def execute(self, spec: ToolSpec, args: Dict[str, Any]) -> ExecutionResult:
        if not isinstance(args, dict):
            raise CoreError("工具参数 args 必须是 dict")
        payload = json.dumps({"script": spec.script, "args": args}, ensure_ascii=False)
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="silicon_sbx_") as td:
            proc = subprocess.Popen(
                [self._python, "-I", "-c", _ISOLATED_RUNNER],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                cwd=td, env=_clean_env(), text=True, encoding="utf-8",
            )
            try:
                stdout, stderr = proc.communicate(input=payload, timeout=spec.timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                return ExecutionResult(
                    ok=False, output=None,
                    error="沙箱执行超时（%.2fs），已强杀子进程" % spec.timeout_s,
                    exit_code=-1, duration_s=round(time.monotonic() - t0, 6),
                    sandbox_tier=self.tier,
                )
        return _parse_runner_output(
            stdout, stderr, proc.returncode,
            round(time.monotonic() - t0, 6), self.tier,
        )


class DockerSandbox(SandboxExecutor):
    """原生容器隔离沙箱（无网、去特权、只读根文件系统、内存与 CPU 硬限额）。

    对应 `SandboxTier.NATIVE`（第 1 档）。仅在宿主机 Docker 守护进程可用时启用。
    """

    tier: int = SandboxTier.NATIVE

    def __init__(self, image: str = "python:3.11-alpine",
                 mem_limit: str = "128m", cpus: str = "0.5") -> None:
        self.image = image
        self.mem_limit = mem_limit
        self.cpus = cpus

    @staticmethod
    def is_available() -> bool:
        docker_bin = shutil.which("docker")
        if not docker_bin:
            return False
        try:
            r = subprocess.run([docker_bin, "info"], capture_output=True, timeout=3)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def execute(self, spec: ToolSpec, args: Dict[str, Any]) -> ExecutionResult:
        if not self.is_available():
            return ExecutionResult(
                ok=False, output=None,
                error="Docker 不可用 → fail-closed，拒绝在无原生沙箱下执行",
                exit_code=-2, duration_s=0.0, sandbox_tier=self.tier,
            )
        payload = json.dumps({"script": spec.script, "args": args}, ensure_ascii=False)
        cmd = [
            "docker", "run", "--rm", "-i",
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges:true",
            "--user=nobody",
            "--read-only",
            "--memory=%s" % self.mem_limit,
            "--cpus=%s" % self.cpus,
            self.image,
            "python", "-I", "-c", _ISOLATED_RUNNER,
        ]
        t0 = time.monotonic()
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        try:
            stdout, stderr = proc.communicate(input=payload, timeout=spec.timeout_s + 5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return ExecutionResult(
                ok=False, output=None,
                error="Docker 沙箱执行超时（%.2fs），已终止容器进程" % spec.timeout_s,
                exit_code=-1, duration_s=round(time.monotonic() - t0, 6),
                sandbox_tier=self.tier,
            )
        return _parse_runner_output(
            stdout, stderr, proc.returncode,
            round(time.monotonic() - t0, 6), self.tier,
        )


def detect_best_sandbox() -> SandboxExecutor:
    """自动探测当前宿主机的最强可用沙箱：有 Docker 用第 1 档，否则降级第 3 档隔离子进程。"""
    if DockerSandbox.is_available():
        return DockerSandbox()
    return SubprocessSandbox()


def make_hitl_guard(
    approver: Callable[[Dict[str, Any]], bool],
    *,
    timeout_s: float = 30.0,
) -> Callable[[Dict[str, Any]], HookResult]:
    """构造带超时自动否决的人机确认（HITL）机械钩子（fail-closed）。

    审批回调超时、抛异常或返回非真 bool，一律返回 `HookResult(False, ...)`。
    """
    if isinstance(timeout_s, bool) or timeout_s <= 0:
        raise CoreError("HITL timeout_s 必须是正数")

    def _guard(action: Dict[str, Any]) -> HookResult:
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(approver, dict(action))
        try:
            approved = fut.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError:
            ex.shutdown(wait=False, cancel_futures=True)
            return HookResult(False, "HITL 审批超时（%.2fs）→ fail-closed 自动否决" % timeout_s)
        except Exception as exc:  # noqa: BLE001
            ex.shutdown(wait=False, cancel_futures=True)
            return HookResult(False, "HITL 审批异常 → fail-closed: %s" % exc)
        ex.shutdown(wait=False)
        if type(approved) is not bool:
            return HookResult(False, "HITL 返回值非 bool → fail-closed")
        if not approved:
            return HookResult(False, "HITL 人工否决该高风险动作")
        return HookResult(True, "HITL 人工批准放行")

    return _guard


class GovernedExecutor:
    """受 L0 治理的执行器：只执行已声明且已获 L0 闸门放行的工具。"""

    def __init__(self, sandbox: SandboxExecutor, specs: Dict[str, ToolSpec]) -> None:
        self.sandbox = sandbox
        self._specs: Dict[str, ToolSpec] = dict(specs)

    def spec_of(self, tool_name: str) -> Optional[ToolSpec]:
        return self._specs.get(tool_name)

    def tool_names(self) -> list:
        return sorted(self._specs)

    def execute_if_allowed(
        self, *, allowed: bool, verdict: str, tool_name: Optional[str],
        args: Optional[Dict[str, Any]] = None,
    ) -> ExecutionResult:
        """只有 L0 明确放行且非「不启动」时才调用沙箱执行，否则零副作用短路。"""
        if not allowed:
            return ExecutionResult(
                ok=False, output=None, error="L0 闸门拒绝，未执行任何工具",
                exit_code=0, duration_s=0.0, sandbox_tier=self.sandbox.tier,
            )
        if verdict == "不启动" or tool_name is None:
            return ExecutionResult(
                ok=True, output="不启动", error="",
                exit_code=0, duration_s=0.0, sandbox_tier=self.sandbox.tier,
            )
        spec = self._specs.get(tool_name)
        if spec is None:
            return ExecutionResult(
                ok=False, output=None,
                error="未注册可执行 ToolSpec: %s → fail-closed" % tool_name,
                exit_code=-1, duration_s=0.0, sandbox_tier=self.sandbox.tier,
            )
        return self.sandbox.execute(spec, args or {})

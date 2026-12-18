# -*- coding: utf-8 -*-
"""进程外信任：判据产物签名 + 链头与长度锚定。

THREAT_MODEL 第 4 节：进程内的守卫只能防误用，要防对手，边界必须移出进程。
本模块给出其中两项的最小实现：

1. **判据产物签名**——签名覆盖 as_plugin() 载荷**与评分代码本身**。
   只签载荷等于没签：载荷不含 scorer，改 scorer 后指纹不变（THREAT_MODEL 3.3）。
2. **链头与长度锚定**——把 (链头, 长度) 追加到进程外的只追加文件。
   尾部重写与截断会让锚与链不符（THREAT_MODEL 3.5）。

诚实边界：两者都只能让「替换 / 重写」变成**可被第三方检出**，
不能阻止掌握写权限的一方把锚文件整体重写。锚文件必须入版本库或由第三方持有副本。
签名用 openssl 命令行（ed25519），不引入第三方 Python 依赖。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import inspect
import json
import os
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from . import CoreError, canonical, digest

__all__ = ["TrustError", "criterion_artifact", "tools_artifact", "session_artifact",
           "sign", "verify_signature", "TrustRoot", "AnchorLog"]


class TrustError(CoreError):
    """签名或锚定失败——判据被替换、评分代码已变、锚与链不符。"""


# ---------------------------------------------------------------- 判据产物

def _code_digest(obj: Any) -> str:
    """对象所在源文件与对象源码的联合摘要。取不到即拒绝（fail-closed）。"""
    path = inspect.getsourcefile(obj) or inspect.getsourcefile(type(obj))
    if not path or not os.path.isfile(path):
        raise TrustError("取不到 %r 的源文件，无法纳入签名范围" % (obj,))
    with open(path, "rb") as fh:
        file_sha = hashlib.sha256(fh.read()).hexdigest()
    try:
        body = inspect.getsource(obj)
    except (OSError, TypeError) as exc:
        raise TrustError("取不到 %r 的源码，无法纳入签名范围: %s" % (obj, exc))
    return digest({"file": file_sha, "source": body})


def criterion_artifact(criterion: Any) -> Dict[str, Any]:
    """判据产物：插件指纹 + 载荷 + 判据类与三个评分函数的代码摘要。"""
    plugin = criterion.as_plugin()
    return {
        "pid": plugin.pid,
        "payload": plugin.payload,
        "code": {
            "criterion": _code_digest(type(criterion)),
            "selection": _code_digest(criterion.selection.scorer),
            "holdout": _code_digest(criterion.holdout.scorer),
            "calibration": _code_digest(criterion.calibration.scorer),
        },
    }


def tools_artifact(tools: Any) -> Dict[str, Any]:
    """工具表产物：每个工具的（名称, 风险等级, 权限级别）。

    风险等级是 is_risky 的派生依据——不签工具表，签名就管不到闸门（红队 C-14）。
    """
    return {"tools": [[d.name, d.risk, d.permission_level]
                      for d in (tools.get(n) for n in tools.names())]}


def session_artifact(criterion: Any, tools: Any) -> Dict[str, Any]:
    """会话产物：判据 + 工具表。""" 
    return {"criterion": criterion_artifact(criterion), "tools": tools_artifact(tools)}


# ---------------------------------------------------------------- 签名

def sign(data: bytes, privkey: str) -> str:
    """用维护者私钥签名（ed25519），返回 base64。"""
    with tempfile.TemporaryDirectory() as td:
        msg = os.path.join(td, "msg")
        out = os.path.join(td, "sig")
        with open(msg, "wb") as fh:
            fh.write(data)
        r = subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", privkey,
                            "-rawin", "-in", msg, "-out", out], capture_output=True)
        if r.returncode != 0:
            raise TrustError("签名失败: %s"
                             % r.stderr.decode("utf-8", "replace").strip())
        with open(out, "rb") as fh:
            return base64.b64encode(fh.read()).decode("ascii")


def verify_signature(data: bytes, sig_b64: str, pubkey: str) -> bool:
    """用公钥验签。签名畸形或验签失败一律判 False（fail-closed）。"""
    try:
        raw = base64.b64decode(sig_b64, validate=True)
    except (binascii.Error, ValueError):
        return False
    with tempfile.TemporaryDirectory() as td:
        msg = os.path.join(td, "msg")
        sig = os.path.join(td, "sig")
        with open(msg, "wb") as fh:
            fh.write(data)
        with open(sig, "wb") as fh:
            fh.write(raw)
        try:
            r = subprocess.run(
                ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", pubkey,
                 "-rawin", "-in", msg, "-sigfile", sig], capture_output=True)
        except OSError as exc:
            raise TrustError("openssl 不可用，无法验签: %s" % exc)
        return r.returncode == 0


class TrustRoot:
    """信任根：维护者公钥 + 已签名的判据产物。

    构造时验签一次；此后每次 check 只比对实时判据与签名产物是否一致——
    换掉判据对象、改掉评分函数、改掉阈值，都会让比对失败。
    """

    def __init__(self, pubkey: str, artifact: Dict[str, Any], sig_b64: str) -> None:
        if not verify_signature(canonical(artifact).encode("utf-8"), sig_b64, pubkey):
            raise TrustError("判据产物签名校验失败，拒绝建立信任根")
        self.pubkey = pubkey
        self.artifact = artifact
        self.sig_b64 = sig_b64
        with open(pubkey, "rb") as fh:
            self.pubkey_fp = hashlib.sha256(fh.read()).hexdigest()

    def check(self, criterion: Any, tools: Any) -> None:
        """实时判据与工具表必须与签名产物逐字一致。"""
        if canonical(session_artifact(criterion, tools)) != canonical(self.artifact):
            raise TrustError("判据或工具表与签名产物不一致"
                             "（被替换，或阈值、评分代码、风险声明已变）")


# ---------------------------------------------------------------- 锚定

class AnchorLog:
    """只追加的锚文件。每行一条 JSON：链头 + 长度 + 会话信任状态。

    锚自身也成链（prev 指向前一条的 anchor_hash，首条指向创世指纹），
    所以改写中间任意一条都会断链。
    """

    def __init__(self, path: str) -> None:
        self.path = path

    def entries(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    @staticmethod
    def _hash(entry: Dict[str, Any]) -> str:
        return digest({k: v for k, v in entry.items() if k != "anchor_hash"})

    def _broken(self, entries: List[Dict[str, Any]], genesis: str) -> Optional[str]:
        """锚链自身是否完好。返回第一个断裂处，完好返回 None。"""
        prev = genesis
        for i, e in enumerate(entries):
            if e.get("anchor_hash") != self._hash(e):
                return "锚文件第 %d 条被改写" % i
            if e.get("prev") != prev:
                return "锚链在第 %d 条断裂" % i
            if e.get("seq") != i:
                return "锚序号不连续（第 %d 条）" % i
            prev = e["anchor_hash"]
        return None

    def append(self, ledger: Any, *, session_id: str, criterion_pid: str,
               signed: bool, pubkey_fp: Optional[str]) -> Dict[str, Any]:
        """把当前链头与长度锚到文件末尾。锚链已断则拒绝追加。"""
        entries = self.entries()
        bad = self._broken(entries, ledger.genesis)
        if bad is not None:
            raise TrustError("%s，拒绝追加" % bad)
        if entries:
            prev, seq = entries[-1]["anchor_hash"], entries[-1]["seq"] + 1
        else:
            prev, seq = ledger.genesis, 0
        entry = {"seq": seq, "prev": prev, "head": ledger.head(),
                 "length": len(ledger.records), "session_id": session_id,
                 "criterion_pid": criterion_pid, "signed": bool(signed),
                 "pubkey_fp": pubkey_fp}
        entry["anchor_hash"] = self._hash(entry)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(canonical(entry) + chr(10))
        return entry

    def verify(self, ledger: Any) -> Tuple[bool, Optional[str]]:
        """锚与链是否一致。返回 (是否完好, 第一个不符处)。

        判据：锚链自身完好 ∧ 末条锚定的长度与链头等于当前链。
        未锚定的尾部、截断的尾部、被重写的尾部都会在这里暴露。
        """
        entries = self.entries()
        if not entries:
            return False, "无锚记录（链尾从未锚定）"
        bad = self._broken(entries, ledger.genesis)
        if bad is not None:
            return False, bad
        last = entries[-1]
        if last["length"] != len(ledger.records):
            return False, ("链长度 %d 与锚定长度 %d 不符（尾部被截断或未锚定）"
                           % (len(ledger.records), last["length"]))
        if last["head"] != ledger.head():
            return False, "链头与锚不符（尾部被重写）"
        return True, None

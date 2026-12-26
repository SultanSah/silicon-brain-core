# -*- coding: utf-8 -*-
"""进程外信任：判据与工具表产物签名 + 链头与长度锚定。

THREAT_MODEL 第 4 节：进程内的守卫只能防误用，要防对手，边界必须移出进程。
本模块给出其中两项的最小实现：

1. **产物签名**——覆盖判据载荷（as_plugin()）与工具表的（名称, 风险, 权限）。
   **不覆盖评分代码**：第七轮红队证明源码摘要是评分行为的不可靠代理
   （A1–A4、A13 五种绕过），所以评分代码按受信任的插件代码对待。
2. **链头与长度锚定**——把 (链头, 长度) 追加到进程外的只追加文件。

诚实边界：签名只能防「整体换掉判据 / 工具表」，防不住评分行为变更；
锚定防不住「截断后重新锚」（A9）。锚文件必须入版本库或由第三方持有副本。
签名用 openssl 命令行（ed25519），不引入第三方 Python 依赖。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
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

def criterion_artifact(criterion: Any) -> Dict[str, Any]:
    """判据产物：插件指纹 + 载荷。

    **不覆盖评分代码**：第七轮红队证明源码摘要是评分行为的不可靠代理
    （A1–A4、A13 五种方式都能改行为而不改摘要），所以评分代码按受信任的
    插件代码对待——与钩子不隔离插件代码是同一条限制。
    """
    plugin = criterion.as_plugin()
    # name/version 必须随产物走：进程外的服务端要凭它重建出同一个插件指纹
    return {"pid": plugin.pid, "name": plugin.name, "version": plugin.version,
            "payload": plugin.payload}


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
    """信任根：维护者公钥 + 已签名的会话产物（判据载荷 + 工具表）。

    构造时验签一次；此后每次 check 只比对实时产物与签名产物是否一致——
    换掉判据对象、改阈值、换工具表都会让比对失败；**改评分函数不会**，
    评分代码不在签名范围内。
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
        """实时判据与工具表必须与签名产物逐字一致。

        **每步重新验签**：`artifact` 与 `sig` 是普通属性，构造后可能被改
        （红队 A7）；只比对不验签，等于把签名降级成哈希可见。
        代价是每步一次 openssl 子进程。
        """
        if not verify_signature(canonical(self.artifact).encode("utf-8"),
                                self.sig_b64, self.pubkey):
            raise TrustError("判据产物签名校验失败（产物或签名被篡改）")
        if canonical(session_artifact(criterion, tools)) != canonical(self.artifact):
            raise TrustError("判据载荷或工具表与签名产物不一致"
                             "（判据被替换，或阈值、风险声明已变）")


def _no_dup_pairs(pairs):
    """锚文件同样拒绝重复键——语义歧义的锚不能作为第三方比对依据。"""
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise TrustError("锚文件含重复键，语义歧义，拒绝解析")
    return dict(pairs)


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
        out: List[Dict[str, Any]] = []
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    e = json.loads(line, object_pairs_hook=_no_dup_pairs)
                except ValueError as exc:
                    # 损坏的锚文件必须 fail-closed，且异常类型可预期（红队 D4）
                    raise TrustError("锚文件损坏，无法解析: %s" % exc)
                if not isinstance(e, dict):
                    raise TrustError("锚文件第 %d 条不是对象" % len(out))
                out.append(e)
        return out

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
            seq = e.get("seq")
            # False == 0 会被当成合法序号（红队 A14）
            if type(seq) is not int or seq != i:
                return "锚序号不连续（第 %d 条）" % i
            if type(e.get("length")) is not int:
                return "锚条 %d 的 length 不是整数（红队 A10）" % i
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
            last = entries[-1]
            last_len = last.get("length")
            if not isinstance(last_len, int) or isinstance(last_len, bool):
                raise TrustError("锚文件末条缺合法 length，拒绝锚定")
            # 锚定长度必须单调不减：截断链尾后重新锚会掩盖截断（红队 A9）
            if len(ledger.records) < last_len:
                raise TrustError("链长度 %d 少于已锚定的 %d，拒绝锚定（尾部可能被截断）"
                                 % (len(ledger.records), last_len))
            prev, seq = last["anchor_hash"], last["seq"] + 1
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
        # 同一锚文件里不得出现多个公钥指纹——换密钥必须重新创世（红队 A8）
        if len({e.get("pubkey_fp") for e in entries}) > 1:
            return False, "锚文件内出现多个公钥指纹（密钥被替换）"
        # 锚与链都要完好：只查锚会漏掉账本自身的篡改（红队 A12）
        chain_ok, where = ledger.verify()
        if not chain_ok:
            return False, "账本链校验失败（第 %s 条）" % where
        # 每条锚都要与链的前缀对得上——只比末条会漏掉「改写已锚定部分后再锚」（红队 A09）
        for e in entries:
            n = e["length"]
            if n > len(ledger.records):
                return False, ("锚定长度 %d 超过当前链长 %d（尾部被截断）"
                               % (n, len(ledger.records)))
            prefix_head = ledger.records[n - 1]["chain_hash"] if n else ledger.genesis
            if prefix_head != e["head"]:
                return False, ("锚条 seq=%s 与链前缀不符（已锚定部分被改写）" % e["seq"])
        last = entries[-1]
        if last["length"] != len(ledger.records):
            return False, ("链长度 %d 与锚定长度 %d 不符（尾部被截断或未锚定）"
                           % (len(ledger.records), last["length"]))
        if last["head"] != ledger.head():
            return False, "链头与锚不符（尾部被重写）"
        return True, None

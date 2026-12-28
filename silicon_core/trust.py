# -*- coding: utf-8 -*-
"""进程外信任：判据与工具表产物签名 + 链头/长度锚定 + 跨创世留出集计数日志 + 外部终止标记。

THREAT_MODEL 第 4 节：进程内的守卫只能防误用，要防对手，边界必须移出进程。
本模块给出四项进程外信任原语的最小实现：

1. **产物签名**（`TrustRoot`）——覆盖判据载荷（as_plugin()）与工具表的（名称, 风险, 权限）。
   **不覆盖评分代码**：第七轮红队证明源码摘要是评分行为的不可靠代理。
2. **链头与长度锚定**（`AnchorLog`）——把 (链头, 长度) 追加到进程外的只追加哈希链文件。
3. **跨重新创世留出集计数日志**（`HoldoutCounterLog`）——按留出集内容哈希（content_key）
   单调记录已确认次数，换创世指纹、换账本、改名称均不得重置额度（补齐宪章第二条缺口）。
4. **外部终止标记**（`write_termination_marker`）——宪章第六条的进程外可验证终止存证。

签名用 openssl 命令行（ed25519），不引入第三方 Python 依赖；自动探测 PATH 与 Windows Git
内附的 openssl.exe（也可通过环境变量 SILICON_OPENSSL_BIN 指定）。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from . import CoreError, canonical, digest

__all__ = [
    "TrustError", "find_openssl", "criterion_artifact", "tools_artifact",
    "session_artifact", "sign", "verify_signature", "TrustRoot",
    "AnchorLog", "HoldoutCounterLog", "write_termination_marker",
]


class TrustError(CoreError):
    """签名、锚定或外部计数日志失败——判据被替换、锚与链不符或计数日志损坏。"""


# ---------------------------------------------------------------- OpenSSL 探测

_WINDOWS_OPENSSL_CANDIDATES = (
    r"C:\Program Files\Git\usr\bin\openssl.exe",
    r"C:\Program Files (x86)\Git\usr\bin\openssl.exe",
    r"C:\Program Files\OpenSSL-Win64\bin\openssl.exe",
    r"C:\Program Files\OpenSSL\bin\openssl.exe",
)


def find_openssl() -> str:
    """跨平台探测 openssl 可执行文件（不引入第三方加密依赖）。"""
    env_bin = os.environ.get("SILICON_OPENSSL_BIN")
    if env_bin:
        if os.path.isfile(env_bin):
            return env_bin
        raise TrustError("SILICON_OPENSSL_BIN 指向的文件不存在: %s" % env_bin)
    found = shutil.which("openssl")
    if found:
        return found
    if os.name == "nt":
        for cand in _WINDOWS_OPENSSL_CANDIDATES:
            if os.path.isfile(cand):
                return cand
    raise TrustError("openssl 不可用（PATH 及常见安装路径均未找到），无法签名或验签")


# ---------------------------------------------------------------- 判据产物

def criterion_artifact(criterion: Any) -> Dict[str, Any]:
    """判据产物：插件指纹 + 载荷（不含评分代码）。"""
    plugin = criterion.as_plugin()
    return {"pid": plugin.pid, "name": plugin.name, "version": plugin.version,
            "payload": plugin.payload}


def tools_artifact(tools: Any) -> Dict[str, Any]:
    """工具表产物：每个工具的（名称, 风险等级, 权限级别）。"""
    return {"tools": [[d.name, d.risk, d.permission_level]
                      for d in (tools.get(n) for n in tools.names())]}


def session_artifact(criterion: Any, tools: Any) -> Dict[str, Any]:
    """会话产物：判据 + 工具表。"""
    return {"criterion": criterion_artifact(criterion), "tools": tools_artifact(tools)}


# ---------------------------------------------------------------- 签名

def sign(data: bytes, privkey: str) -> str:
    """用维护者私钥签名（ed25519），返回 base64。"""
    openssl_bin = find_openssl()
    with tempfile.TemporaryDirectory() as td:
        msg = os.path.join(td, "msg")
        out = os.path.join(td, "sig")
        with open(msg, "wb") as fh:
            fh.write(data)
        try:
            r = subprocess.run([openssl_bin, "pkeyutl", "-sign", "-inkey", privkey,
                                "-rawin", "-in", msg, "-out", out], capture_output=True)
        except OSError as exc:
            raise TrustError("openssl 不可用，无法签名: %s" % exc)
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
    openssl_bin = find_openssl()
    with tempfile.TemporaryDirectory() as td:
        msg = os.path.join(td, "msg")
        sig = os.path.join(td, "sig")
        with open(msg, "wb") as fh:
            fh.write(data)
        with open(sig, "wb") as fh:
            fh.write(raw)
        try:
            r = subprocess.run(
                [openssl_bin, "pkeyutl", "-verify", "-pubin", "-inkey", pubkey,
                 "-rawin", "-in", msg, "-sigfile", sig], capture_output=True)
        except OSError as exc:
            raise TrustError("openssl 不可用，无法验签: %s" % exc)
        return r.returncode == 0


class TrustRoot:
    """信任根：维护者公钥 + 已签名的会话产物（判据载荷 + 工具表）。

    构造时验签一次；此后每次 check 重新验签并逐字比对实时产物——
    换掉判据对象、改阈值、换工具表或篡改产物都会失败；评分代码不在签名范围内。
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
        """实时判据与工具表必须与签名产物逐字一致，且签名仍有效。"""
        if not verify_signature(canonical(self.artifact).encode("utf-8"),
                                self.sig_b64, self.pubkey):
            raise TrustError("判据产物签名校验失败（产物或签名被篡改）")
        if canonical(session_artifact(criterion, tools)) != canonical(self.artifact):
            raise TrustError("判据载荷或工具表与签名产物不一致"
                             "（判据被替换，或阈值、风险声明已变）")


def _no_dup_pairs(pairs):
    """锚文件与外部计数日志同样拒绝重复键——语义歧义的文件不能作为第三方比对依据。"""
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise TrustError("外部信任文件含重复键，语义歧义，拒绝解析")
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
            if type(seq) is not int or seq != i:
                return "锚序号不连续（第 %d 条）" % i
            if type(e.get("length")) is not int:
                return "锚条 %d 的 length 不是整数（红队 A10）" % i
            prev = e["anchor_hash"]
        return None

    def append(self, ledger: Any, *, session_id: str, criterion_pid: str,
               signed: bool, pubkey_fp: Optional[str],
               terminated: bool = False) -> Dict[str, Any]:
        """把当前链头与长度锚到文件末尾。锚链已断则拒绝追加。"""
        entries = self.entries()
        bad = self._broken(entries, ledger.genesis)
        if bad is not None:
            raise TrustError("%s，拒绝追加" % bad)
        recs = ledger.records
        if entries:
            last = entries[-1]
            last_len = last.get("length")
            if not isinstance(last_len, int) or isinstance(last_len, bool):
                raise TrustError("锚文件末条缺合法 length，拒绝锚定")
            if len(recs) < last_len:
                raise TrustError("链长度 %d 少于已锚定的 %d，拒绝锚定（尾部可能被截断）"
                                 % (len(recs), last_len))
            prev, seq = last["anchor_hash"], last["seq"] + 1
        else:
            prev, seq = ledger.genesis, 0
        entry: Dict[str, Any] = {
            "seq": seq, "prev": prev, "head": ledger.head(),
            "length": len(recs), "session_id": session_id,
            "criterion_pid": criterion_pid, "signed": bool(signed),
            "pubkey_fp": pubkey_fp,
        }
        if terminated:
            entry["terminated"] = True
        entry["anchor_hash"] = self._hash(entry)
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(canonical(entry) + "\n")
        return entry

    def verify(self, ledger: Any) -> Tuple[bool, Optional[str]]:
        """锚与链是否一致。返回 (是否完好, 第一个不符处)。"""
        entries = self.entries()
        if not entries:
            return False, "无锚记录（链尾从未锚定）"
        bad = self._broken(entries, ledger.genesis)
        if bad is not None:
            return False, bad
        if len({e.get("pubkey_fp") for e in entries}) > 1:
            return False, "锚文件内出现多个公钥指纹（密钥被替换）"
        chain_ok, where = ledger.verify()
        if not chain_ok:
            return False, "账本链校验失败（第 %s 条）" % where
        recs = ledger.records
        for e in entries:
            n = e["length"]
            if n > len(recs):
                return False, ("锚定长度 %d 超过当前链长 %d（尾部被截断）"
                               % (n, len(recs)))
            prefix_head = recs[n - 1]["chain_hash"] if n else ledger.genesis
            if prefix_head != e["head"]:
                return False, ("锚条 seq=%s 与链前缀不符（已锚定部分被改写）" % e["seq"])
        last = entries[-1]
        if last["length"] != len(recs):
            return False, ("链长度 %d 与锚定长度 %d 不符（尾部被截断或未锚定）"
                           % (len(recs), last["length"]))
        if last["head"] != ledger.head():
            return False, "链头与锚不符（尾部被重写）"
        return True, None


# ---------------------------------------------------------------- 跨创世留出集计数日志

class HoldoutCounterLog:
    """进程外只追加留出集确认计数日志（补齐宪章第二条跨重新创世结转缺口）。

    键是**留出集内容哈希（content_key）**——不含名称、角色、版本、创世指纹。
    即使重新创世并更换新账本，只要留出集用例集合不变，已用次数强制结转、只增不减。

    诚实边界：与 AnchorLog 相同，本文件须由运维方或第三方持有副本，
    否则持有文件系统写权限的一方仍可整体删除该文件。
    """

    _GENESIS = "holdout-counter-log-v1"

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
                    raise TrustError("留出集计数日志损坏，无法解析: %s" % exc)
                if not isinstance(e, dict):
                    raise TrustError("留出集计数日志第 %d 条不是对象" % len(out))
                out.append(e)
        return out

    @staticmethod
    def _hash(entry: Dict[str, Any]) -> str:
        return digest({k: v for k, v in entry.items() if k != "entry_hash"})

    def verify(self) -> Tuple[bool, Optional[str]]:
        """校验计数日志的哈希链、序号连续性与单调递增性。"""
        entries = self.entries()
        prev = self._GENESIS
        seen_max: Dict[str, int] = {}
        for i, e in enumerate(entries):
            if e.get("entry_hash") != self._hash(e):
                return False, "留出集计数日志第 %d 条被改写" % i
            if e.get("prev") != prev:
                return False, "留出集计数日志在第 %d 条断链" % i
            seq = e.get("seq")
            if type(seq) is not int or seq != i:
                return False, "留出集计数日志序号不连续（第 %d 条）" % i
            ck = e.get("content_key")
            cnt = e.get("count")
            if type(ck) is not str or len(ck) != 64:
                return False, "留出集计数日志第 %d 条 content_key 非法" % i
            if type(cnt) is not int or cnt <= 0:
                return False, "留出集计数日志第 %d 条 count 非正整数" % i
            if cnt <= seen_max.get(ck, 0):
                return False, "留出集计数日志第 %d 条计数回退（%d <= %d）" % (i, cnt, seen_max.get(ck, 0))
            seen_max[ck] = cnt
            prev = e["entry_hash"]
        return True, None

    def count_of(self, content_key: str) -> int:
        """读取某留出集内容哈希的跨创世累计确认次数（校验失败即 fail-closed）。"""
        ok, why = self.verify()
        if not ok:
            raise TrustError("留出集计数日志校验失败: %s" % why)
        best = 0
        for e in self.entries():
            if e["content_key"] == content_key and e["count"] > best:
                best = e["count"]
        return best

    def record(self, content_key: str, new_count: int, *,
               genesis: str, session_id: str) -> Dict[str, Any]:
        """追加新的确认计数。必须严格大于已记录值。"""
        if type(content_key) is not str or len(content_key) != 64:
            raise TrustError("content_key 必须是 64 位内容哈希")
        if type(new_count) is not int or new_count <= 0:
            raise TrustError("new_count 必须是正整数")
        ok, why = self.verify()
        if not ok:
            raise TrustError("留出集计数日志校验失败，拒绝追加: %s" % why)
        entries = self.entries()
        cur = 0
        for e in entries:
            if e["content_key"] == content_key and e["count"] > cur:
                cur = e["count"]
        if new_count <= cur:
            raise TrustError("留出集计数不得回退（%d <= %d）" % (new_count, cur))
        prev = entries[-1]["entry_hash"] if entries else self._GENESIS
        entry = {
            "seq": len(entries),
            "prev": prev,
            "content_key": content_key,
            "count": new_count,
            "genesis_hash": digest(genesis),
            "session_id": session_id,
        }
        entry["entry_hash"] = self._hash(entry)
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(canonical(entry) + "\n")
        return entry


# ---------------------------------------------------------------- 外部终止标记

def write_termination_marker(path: str, term_record: Dict[str, Any], *,
                             genesis: str,
                             pubkey_fp: Optional[str] = None) -> Dict[str, Any]:
    """写入进程外终止标记文件（宪章第六条）。

    诚实边界：明确声明 `destruction_completeness_verifiable=False`——
    外部终止标记只证明谱系已公开停机并锚定，不声称数据与密钥已被彻底物理销毁。
    """
    marker: Dict[str, Any] = {
        "genesis_hash": digest(genesis),
        "termination_id": term_record["termination_id"],
        "class_a_path": term_record["class_a_path"],
        "reason": term_record["reason"],
        "triggered_by": term_record["triggered_by"],
        "final_head": term_record["final_head"],
        "final_length": term_record["final_length"],
        "terminated_at": term_record["terminated_at"],
        "term_rec_hash": term_record["rec_hash"],
        "pubkey_fp": pubkey_fp,
        "destruction_completeness_verifiable": False,
    }
    marker["marker_hash"] = digest(marker)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(canonical(marker) + "\n")
    return marker

# -*- coding: utf-8 -*-
"""纯标准库 SQLite WAL 持久化账本（零第三方依赖）。

解决内存 Ledger 在长期世界模型运行中的两项规模瓶颈：
1. 内存占用随步数线性膨胀；
2. 证据查找与留出集计数每步 O(N) 全量扫描。

安全与复算契约：
- 写入入口与内存 Ledger 完全一致（封闭字段集 + 终止后禁止续写 + 终止头长校验）；
- WAL 模式 + BEGIN IMMEDIATE + 抖动重试，防并发锁竞争；
- `to_json()` 输出与 `Ledger.to_json()` 逐字一致，直接兼容第三方 `verify_ledger.py`；
- `records` 属性返回拷贝列表，外部修改列表元素不影响数据库本体。
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from . import (
    CHANGE_FIELDS, COMPARISON_FIELDS, CoreError, Ledger, OBJECTION_FIELDS,
    OBSERVATION_FIELDS, RECORD_FIELDS, TERMINATION_FIELDS, WINDOW_FIELDS,
    _POST_TERM_FORBIDDEN, _no_dup_pairs, canonical, digest,
    make_change_record, make_observation_record, make_termination_record,
    make_window_record,
)

__all__ = ["SQLiteLedgerStore"]

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ledger_records (
    seq INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    rec_hash TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    chain_hash TEXT NOT NULL,
    eval_set_id TEXT,
    eval_set_role TEXT,
    change_hash TEXT,
    action_rec_hash TEXT,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ledger_kind ON ledger_records(kind);
CREATE INDEX IF NOT EXISTS idx_ledger_rec_hash ON ledger_records(rec_hash);
CREATE INDEX IF NOT EXISTS idx_ledger_change_hash ON ledger_records(change_hash);
CREATE INDEX IF NOT EXISTS idx_ledger_holdout ON ledger_records(kind, eval_set_role, eval_set_id);
CREATE INDEX IF NOT EXISTS idx_ledger_action_obs ON ledger_records(kind, action_rec_hash);
"""


class SQLiteLedgerStore:
    """追加式 SQLite WAL 持久化账本。接口与 Ledger 对齐。"""

    _CHAIN_KEYS = Ledger._CHAIN_KEYS
    _KINDS = Ledger._KINDS
    _KIND_MAP = Ledger._KIND_MAP
    _WRITE_MAX_RETRIES = 10

    def __init__(self, db_path: str, genesis: Optional[str] = None) -> None:
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent and db_path != ":memory:":
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            db_path, check_same_thread=False, timeout=2.0, isolation_level=None,
        )
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema(genesis)

    def _init_schema(self, genesis: Optional[str]) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA_SQL)
            row = self._conn.execute(
                "SELECT v FROM meta WHERE k = 'genesis'"
            ).fetchone()
            if row is None:
                if type(genesis) is not str or not genesis:
                    raise CoreError("新建 SQLite 账本必须给出非空 genesis 字符串")
                self._conn.execute("BEGIN IMMEDIATE")
                self._conn.execute(
                    "INSERT INTO meta (k, v) VALUES ('genesis', ?)", (genesis,)
                )
                self._conn.commit()
                self._genesis = genesis
            else:
                if genesis is not None and row[0] != genesis:
                    raise CoreError("打开已有 SQLite 账本时 genesis 不一致")
                self._genesis = row[0]

    @property
    def genesis(self) -> str:
        return self._genesis

    def _run_write(self, fn):
        last_err = None
        for attempt in range(self._WRITE_MAX_RETRIES):
            try:
                with self._lock:
                    self._conn.execute("BEGIN IMMEDIATE")
                    try:
                        res = fn(self._conn)
                        self._conn.commit()
                        return res
                    except BaseException:
                        try:
                            self._conn.rollback()
                        except Exception:
                            pass
                        raise
            except sqlite3.OperationalError as exc:
                msg = str(exc).lower()
                if "locked" in msg or "busy" in msg:
                    last_err = exc
                    if attempt < self._WRITE_MAX_RETRIES - 1:
                        time.sleep(random.uniform(0.01, 0.08))
                        continue
                raise
        raise CoreError("SQLite 写入锁超时: %s" % last_err)

    def _parse_row(self, payload_json: str) -> Dict[str, Any]:
        try:
            obj = json.loads(payload_json, object_pairs_hook=_no_dup_pairs)
        except ValueError as exc:
            raise CoreError("账本记录 JSON 损坏: %s" % exc)
        if not isinstance(obj, dict):
            raise CoreError("账本记录不是对象")
        return obj

    @property
    def records(self) -> List[Dict[str, Any]]:
        """返回全量记录的副本列表（修改返回列表不影响持久化账本）。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM ledger_records ORDER BY seq ASC"
            ).fetchall()
        return [self._parse_row(r[0]) for r in rows]

    def __len__(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM ledger_records").fetchone()
        return int(row[0])

    def head(self) -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT chain_hash FROM ledger_records ORDER BY seq DESC LIMIT 1"
            ).fetchone()
        return row[0] if row else self._genesis

    def is_terminated(self) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM ledger_records WHERE kind = '终止' LIMIT 1"
            ).fetchone()
        return row is not None

    def find_rec_hash(self, rec_hash: str) -> Optional[Dict[str, Any]]:
        if type(rec_hash) is not str:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM ledger_records WHERE rec_hash = ? LIMIT 1",
                (rec_hash,),
            ).fetchone()
        return self._parse_row(row[0]) if row else None

    def has_observation_for(self, action_rec_hash: str) -> bool:
        if type(action_rec_hash) is not str:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM ledger_records WHERE kind = '观测' AND action_rec_hash = ? LIMIT 1",
                (action_rec_hash,),
            ).fetchone()
        return row is not None

    def count_holdout(self, eval_set_id: str) -> int:
        """O(1) 索引查询留出集确认记录条数。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM ledger_records "
                "WHERE kind = '留痕' AND eval_set_role = '确认' AND eval_set_id = ?",
                (eval_set_id,),
            ).fetchone()
        return int(row[0])

    def of_kind(self, kind: str) -> List[Dict[str, Any]]:
        if kind not in self._KIND_MAP:
            raise KeyError(kind)
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM ledger_records WHERE kind = ? ORDER BY seq ASC",
                (kind,),
            ).fetchall()
        return [self._parse_row(r[0]) for r in rows]

    def append(self, record: Dict[str, Any]) -> str:
        if "rec_hash" not in record:
            raise CoreError("记录缺 rec_hash，不得入链")
        body_keys = {k for k in record if k not in self._CHAIN_KEYS}
        matched = [name for name, fields in self._KINDS if body_keys == set(fields)]
        if not matched:
            raise CoreError("记录字段集不匹配任何一类封闭记录，拒绝入链: %s"
                            % sorted(body_keys))
        kind = matched[0]

        def _do(conn: sqlite3.Connection) -> str:
            term = conn.execute(
                "SELECT 1 FROM ledger_records WHERE kind = '终止' LIMIT 1"
            ).fetchone()
            if term is not None and kind in _POST_TERM_FORBIDDEN:
                raise CoreError("谱系已终止，不得继续写入 %s 记录" % kind)
            last = conn.execute(
                "SELECT seq, chain_hash FROM ledger_records ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq = (last[0] + 1) if last is not None else 0
            prev = last[1] if last is not None else self._genesis
            if kind == "终止":
                if record.get("final_length") != seq or record.get("final_head") != prev:
                    raise CoreError("终止记录的 final_head / final_length 与当前链状态不符")
            entry = dict(record)
            entry["prev_hash"] = prev
            entry["chain_hash"] = digest({"prev": prev, "rec": entry["rec_hash"]})
            conn.execute(
                "INSERT INTO ledger_records "
                "(seq, kind, rec_hash, prev_hash, chain_hash, "
                " eval_set_id, eval_set_role, change_hash, action_rec_hash, payload_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    seq, kind, entry["rec_hash"], prev, entry["chain_hash"],
                    entry.get("eval_set_id"), entry.get("eval_set_role"),
                    entry.get("change_hash"), entry.get("action_rec_hash"),
                    canonical(entry),
                ),
            )
            return entry["chain_hash"]

        return self._run_write(_do)

    def verify(self) -> Tuple[bool, Optional[int]]:
        """逐条重算内容哈希、链哈希、序号连续性、列一致性与终止约束。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, kind, rec_hash, prev_hash, chain_hash, "
                "       eval_set_id, eval_set_role, change_hash, action_rec_hash, "
                "       payload_json "
                "FROM ledger_records ORDER BY seq ASC"
            ).fetchall()
        prev = self._genesis
        terminated = False
        for i, (seq, stored_kind, col_rec, col_prev, col_chain,
                col_eval_id, col_eval_role, col_change, col_action,
                payload_json) in enumerate(rows):
            if seq != i:
                return False, i
            try:
                e = self._parse_row(payload_json)
            except CoreError:
                return False, i
            if e.get("prev_hash") != prev or col_prev != prev:
                return False, i
            body = {k: v for k, v in e.items() if k not in self._CHAIN_KEYS}
            matched = [n for n, f in self._KINDS if set(body) == set(f)]
            if not matched or matched[0] != stored_kind:
                return False, i
            kind = matched[0]
            if terminated and kind in _POST_TERM_FORBIDDEN:
                return False, i
            try:
                if kind == "窗口":
                    make_window_record(**body)
                elif kind == "变更":
                    make_change_record(**body)
                elif kind == "观测":
                    make_observation_record(**body)
                elif kind == "终止":
                    make_termination_record(**body)
                    if body.get("final_length") != i or body.get("final_head") != prev:
                        return False, i
                    terminated = True
            except CoreError:
                return False, i
            rec_h = digest(body)
            if rec_h != e.get("rec_hash") or rec_h != col_rec:
                return False, i
            # 索引列必须与 payload 派生值逐项一致——否则篡改索引列即可绕过
            # 留出集计数/重复观测检查，而本函数与 verify_ledger.py 却仍报「通过」（F3）。
            for col_val, key in ((col_eval_id, "eval_set_id"),
                                 (col_eval_role, "eval_set_role"),
                                 (col_change, "change_hash"),
                                 (col_action, "action_rec_hash")):
                if col_val != e.get(key):
                    return False, i
            expect = digest({"prev": prev, "rec": rec_h})
            if e.get("chain_hash") != expect or col_chain != expect:
                return False, i
            prev = expect
        return True, None

    def to_ledger(self) -> Ledger:
        return Ledger(genesis=self._genesis, records=self.records)

    def to_json(self) -> str:
        return canonical({"genesis": self._genesis, "records": self.records})

    @classmethod
    def from_json(cls, db_path: str, text: str) -> "SQLiteLedgerStore":
        """导入规范 JSON 到新建 SQLite 账本（不重算链哈希，保留原始篡改痕迹供 verify 检出）。"""
        led = Ledger.from_json(text)
        store = cls(db_path=db_path, genesis=led.genesis)
        if len(store) != 0:
            raise CoreError("目标 SQLite 账本非空，拒绝导入覆盖")

        def _do(conn: sqlite3.Connection) -> None:
            for i, e in enumerate(led.records):
                body_keys = {k for k in e if k not in cls._CHAIN_KEYS}
                matched = [n for n, f in cls._KINDS if body_keys == set(f)]
                kind = matched[0] if matched else "未知"
                conn.execute(
                    "INSERT INTO ledger_records "
                    "(seq, kind, rec_hash, prev_hash, chain_hash, "
                    " eval_set_id, eval_set_role, change_hash, action_rec_hash, payload_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        i, kind, str(e.get("rec_hash", "")),
                        str(e.get("prev_hash", "")), str(e.get("chain_hash", "")),
                        e.get("eval_set_id"), e.get("eval_set_role"),
                        e.get("change_hash"), e.get("action_rec_hash"),
                        canonical(e),
                    ),
                )

        store._run_write(_do)
        return store

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                except Exception:
                    pass
                self._conn.close()
                self._conn = None

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第三方复算：读入导出的账本（JSON 或 SQLite .db）、锚文件与可选跨创世计数日志，输出结论。

    python3 verify_ledger.py <ledger.json|ledger.db> [anchor.jsonl] [--counter-log counters.jsonl]

退出码 0 = 全部完好；1 = 有问题（fail-closed）。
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

from silicon_core import CoreError, Ledger  # noqa: E402
from silicon_core.storage import SQLiteLedgerStore  # noqa: E402
from silicon_core.trust import AnchorLog, HoldoutCounterLog  # noqa: E402


def _load_ledger(path: str):
    if path.endswith(".db") or path.endswith(".sqlite") or path.endswith(".sqlite3"):
        return SQLiteLedgerStore(path), True
    with open(path, encoding="utf-8") as fh:
        return Ledger.from_json(fh.read()), False


def main(argv):
    args = list(argv[1:])
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    counter_path = None
    if "--counter-log" in args:
        idx = args.index("--counter-log")
        if idx + 1 >= len(args):
            print(__doc__)
            return 1
        counter_path = args[idx + 1]
        del args[idx:idx + 2]

    if not 1 <= len(args) <= 2:
        print(__doc__)
        return 1

    led, is_db = _load_ledger(args[0])
    try:
        ok, where = led.verify()
        length = len(led) if is_db else len(led.records)
        print("账本链校验:", ("完好（%d 条记录，已终止=%s）" % (length, led.is_terminated())) if ok
              else ("断裂于第 %s 条" % where))
        good = ok
        if len(args) == 2:
            a_ok, why = AnchorLog(args[1]).verify(led)
            print("锚校验:", "完好" if a_ok else ("不符：%s" % why))
            good = good and a_ok
        if counter_path is not None:
            c_ok, c_why = HoldoutCounterLog(counter_path).verify()
            print("跨创世计数日志校验:", "完好" if c_ok else ("不符：%s" % c_why))
            good = good and c_ok
        print("结论:", "通过" if good else "不通过")
        return 0 if good else 1
    finally:
        if is_db:
            led.close()


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except (OSError, CoreError) as exc:
        print("无法复算：%s" % exc)
        sys.exit(1)

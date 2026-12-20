#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第三方复算：读入导出的账本 JSON 与锚文件，输出结论。

    python3 verify_ledger.py <ledger.json> [anchor.jsonl]

导出账本：把 session.ledger.to_json() 写入文件。
退出码 0 = 全部完好；1 = 有问题（fail-closed）。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from silicon_core import CoreError, Ledger  # noqa: E402
from silicon_core.trust import AnchorLog  # noqa: E402


def main(argv):
    if not 2 <= len(argv) <= 3:
        print(__doc__)
        return 1
    with open(argv[1], encoding="utf-8") as fh:
        led = Ledger.from_json(fh.read())
    ok, where = led.verify()
    print("账本链校验:", ("完好（%d 条记录）" % len(led.records)) if ok
          else ("断裂于第 %s 条" % where))
    good = ok
    if len(argv) == 3:
        a_ok, why = AnchorLog(argv[2]).verify(led)
        print("锚校验:", "完好" if a_ok else ("不符：%s" % why))
        good = good and a_ok
    print("结论:", "通过" if good else "不通过")
    return 0 if good else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except (OSError, CoreError) as exc:
        print("无法复算：%s" % exc)
        sys.exit(1)

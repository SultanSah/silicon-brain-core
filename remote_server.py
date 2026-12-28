#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""账本与闸门服务（进程外边界）。**由运维方启动**，客户端只能请求、不能写记录。

用法：
    python3 remote_server.py --config server.json
    python3 remote_server.py --config server.json --tcp 127.0.0.1:8765

`--config` 锁定运维方配置后，客户端协议不得发送 `op="config"` 修改任何参数。
配置示例：
    {
      "genesis": "<make_genesis 输出字符串>",
      "pubkey": "/path/to/maintainer.pub",
      "sandbox_tier": 3,
      "gate": {"deny_tools": ["rm"], "max_budget": 10.0},
      "ledger_db": "/path/to/ledger.db",
      "anchor": "/path/to/anchors.jsonl",
      "counter_log": "/path/to/holdout_counters.jsonl",
      "termination_marker": "/path/to/terminated.json"
    }
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from silicon_core.remote import serve_stdio, serve_tcp  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="硅基大脑进程外账本与闸门服务")
    parser.add_argument("--config", help="运维方 JSON 配置文件路径（启动后锁定，客户端不可修改）")
    parser.add_argument("--tcp", help="以独立本地守护进程监听 host:port（须配合 --config）")
    args = parser.parse_args(argv)

    op_cfg = None
    if args.config:
        with open(args.config, encoding="utf-8") as fh:
            op_cfg = json.load(fh)

    if args.tcp:
        if op_cfg is None:
            sys.stderr.write("错误：--tcp 守护模式必须指定 --config\n")
            return 2
        host, port_s = args.tcp.rsplit(":", 1)
        srv = serve_tcp(host, int(port_s), op_cfg)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return 0

    return serve_stdio(sys.stdin, sys.stdout, operator_config=op_cfg)


if __name__ == "__main__":
    sys.exit(main())

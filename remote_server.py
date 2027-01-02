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

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from silicon_core.remote import serve_stdio, serve_tcp  # noqa: E402


def main(argv=None) -> int:
    # 客户端（RemoteSession）固定按 UTF-8 收发 JSON；服务端 stdio 也固定 UTF-8，
    # 避免 Windows 默认码页（GBK/cp1252）下父子进程编码错位。
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="硅基大脑进程外账本与闸门服务")
    parser.add_argument("--config", help="运维方 JSON 配置文件路径（启动后锁定，客户端不可修改）")
    parser.add_argument("--tcp", help="以独立本地守护进程监听 host:port（须配合 --config）")
    args = parser.parse_args(argv)

    op_cfg = None
    if not args.config:
        # 不再支持「首条客户端请求给出配置」的裸启模式：客户端会因此拿到设置公钥/路径的权力。
        sys.stderr.write("错误：必须先以 --config 注入并锁定运维方配置（创世/公钥/闸门/账本与锚路径）\n")
        return 2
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

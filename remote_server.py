#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""账本与闸门服务（进程外边界）。**由运维方启动**，客户端只能请求、不能写记录。

    python3 remote_server.py

第一条请求必须是配置（由运维方给出）：
    {"op": "config", "config": {"genesis": <创世记录字符串>, "pubkey": <公钥路径>,
                               "gate": {"deny_tools": ["rm"]}, "anchor": <可选锚文件路径>}}

之后每行一个请求：attach / step / verify / export / anchor。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from silicon_core.remote import serve_stdio  # noqa: E402


def main() -> int:
    # 第一行必须是配置；serve_stdio 会消费它
    return serve_stdio(sys.stdin, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())

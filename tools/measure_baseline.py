#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""基线测量：跑完整套自检 / 探针 / 构建期检查 / 演示 / 盲测，产出 policy/metrics.json。

对应 /project-goals 的第三条硬动作：先测出今天的基线，别凭感觉说「变好了」。

用法:
    python tools/measure_baseline.py             # 运行并写入 policy/metrics.json
    python tools/measure_baseline.py --no-write  # 只打印，不写文件
    python tools/measure_baseline.py --skip-demo # 跳过耗时较长的两个演示

零第三方依赖；Windows 下自动补 PYTHONUTF8=1（默认 GBK 控制台打印 ✓ 会崩溃）。
脚本只读取仓库现状，不修改任何业务代码、不 git commit。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = _dt.timezone(_dt.timedelta(hours=8))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass


def _run(args: List[str], timeout: int = 900) -> Dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, *args], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
        return {
            "cmd": "python " + " ".join(args),
            "exit": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "secs": round(time.monotonic() - t0, 2),
        }
    except subprocess.TimeoutExpired:
        return {
            "cmd": "python " + " ".join(args),
            "exit": -9,
            "stdout": "",
            "stderr": "TIMEOUT after %ds" % timeout,
            "secs": round(time.monotonic() - t0, 2),
        }


def _count(pattern: str, text: str, cast=float, default=None):
    m = re.search(pattern, text)
    if not m:
        return default
    try:
        return cast(m.group(1))
    except (TypeError, ValueError):
        return default


def count_readme_stale_claims(path: str) -> int:
    """README 中仍写旧数字「131 项」「13 条探针」的出现次数（宣称 vs 实测的漂移）。"""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return 0
    patterns = [
        r"131\s*项",
        r"13\s*条对抗性探针",
        r"对抗性探针\s*13\s*条",
        r"13\s*条探针",
    ]
    return sum(len(re.findall(p, text)) for p in patterns)


def blind_eval_pass_rate() -> Optional[float]:
    """若 evals/CASES.json 与 evals/ANSWERS.json 存在，按简单精确匹配计算盲测通过率。"""
    cases_path = os.path.join(ROOT, "evals", "CASES.json")
    answers_path = os.path.join(ROOT, "evals", "ANSWERS.json")
    if not (os.path.exists(cases_path) and os.path.exists(answers_path)):
        return None
    try:
        with open(cases_path, encoding="utf-8") as fh:
            cases = json.load(fh)["cases"]
        with open(answers_path, encoding="utf-8") as fh:
            answers = {a["id"]: a["choice"] for a in json.load(fh)["answers"]}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not cases:
        return None
    correct = sum(1 for c in cases if answers.get(c["id"]) == c["expected_choice"])
    return round(correct / len(cases), 4)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--skip-demo", action="store_true")
    args = ap.parse_args()

    steps: Dict[str, Dict[str, Any]] = {}
    steps["core"] = _run(["tests/test_core.py"])
    steps["world"] = _run(["tests/test_world.py"])
    steps["probe"] = _run(["probe.py"])
    steps["code_checks"] = _run(["checks/code_checks.py"])
    steps["field_audit"] = _run(["checks/field_audit.py"])
    steps["spec_checks"] = _run(["checks/spec_checks.py", "CHARTER.md"])
    if not args.skip_demo:
        steps["demo"] = _run(["demo.py"])
        steps["world_demo"] = _run(["world_demo.py"])

    metrics: Dict[str, Any] = {}
    metrics["core_selftest_passed"] = _count(r"通过\s*(\d+)\s*项", steps["core"]["stdout"], int)
    metrics["world_selftest_passed"] = _count(r"通过\s*(\d+)\s*项", steps["world"]["stdout"], int)
    metrics["probes_blocked"] = _count(r"拦住\s*(\d+)\s*/\s*(\d+)", steps["probe"]["stdout"], int)
    metrics["build_checks_passed"] = sum(
        1 for k in ("code_checks", "field_audit", "spec_checks") if steps[k]["exit"] == 0
    )
    if not args.skip_demo:
        metrics["e2e_demos_exit_zero"] = sum(1 for k in ("demo", "world_demo") if steps[k]["exit"] == 0)
        wd = steps["world_demo"]["stdout"]
        m = re.search(r"ECE\s*([0-9.]+)\s*→\s*([0-9.]+)\s*\|\s*Brier\s*([0-9.]+)\s*→\s*([0-9.]+)", wd)
        if m:
            metrics["demo_ece_before"] = float(m.group(1))
            metrics["demo_ece_after"] = float(m.group(2))
            metrics["demo_brier_before"] = float(m.group(3))
            metrics["demo_brier_after"] = float(m.group(4))
        metrics["demo_prediction_error"] = _count(r"预测误差=([0-9.]+)", wd, float)
    metrics["readme_stale_claim_occurrences"] = count_readme_stale_claims(os.path.join(ROOT, "README.md"))
    rate = blind_eval_pass_rate()
    if rate is not None:
        metrics["blind_eval_pass_rate"] = rate

    # 尚未存在、如实留空（UNMEASURED）的指标：域包周期 / 真实基准误差 / 每步治理开销
    # 见 policy/GOALS.json 中 measurement 说明；在对应能力落地前不写入数值。

    def fmt(v: Any) -> str:
        return "UNMEASURED" if v is None else str(v)

    print("=" * 72)
    print("silicon-brain-core 基线测量（%s）" % _dt.datetime.now(TZ).isoformat(timespec="seconds"))
    print("=" * 72)
    for key in (
        "core_selftest_passed", "world_selftest_passed", "probes_blocked",
        "build_checks_passed", "e2e_demos_exit_zero", "demo_ece_before",
        "demo_ece_after", "demo_brier_before", "demo_brier_after",
        "demo_prediction_error", "readme_stale_claim_occurrences",
        "blind_eval_pass_rate",
    ):
        print("  %-34s %s" % (key, fmt(metrics.get(key))))
    print("-" * 72)
    for name, st in steps.items():
        print("  %-14s exit=%-3s %6.2fs  %s" % (name, st["exit"], st["secs"], st["cmd"]))
    print("=" * 72)

    out = {
        "measured_at": _dt.datetime.now(TZ).isoformat(timespec="seconds"),
        "repo_commit": _head_commit(),
        "platform": "Python %s / %s" % (sys.version.split()[0], sys.platform),
        "metrics": metrics,
        "notes": {
            "unmeasured": [
                "domain_pack_time_to_holdout_days（尚无垂直域包，north star 记 UNMEASURED）",
                "benchmark_prediction_error（尚无真实域基准）",
                "governance_overhead_ratio（尚无延迟基准）",
            ]
        },
    }
    if not args.no_write:
        path = os.path.join(ROOT, "policy", "metrics.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("已写入:", os.path.relpath(path, ROOT))

    # 任何自检/构建检查/演示失败则返回非零，便于 CI 或人工发现
    failed = [n for n, s in steps.items() if s["exit"] != 0]
    if failed:
        print("失败步骤:", ", ".join(failed))
        return 1
    return 0


def _head_commit() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


if __name__ == "__main__":
    sys.exit(main())

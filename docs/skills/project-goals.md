# 项目目标与硬验收尺（/project-goals）

> 对 AI 说「把世界模型做强一点」只能靠猜；写死成数字它才能自己改、自己测、自己跑到过关。
> 单一事实源：`policy/GOALS.json`（目标与脚本化测量命令）＋ `policy/metrics.json`（最近一次实测基线，由 `tools/measure_baseline.py` 生成）。

## 三个硬动作（本仓库已落实）

1. **1 个北极星数字**：`domain_pack_time_to_holdout_days` —— 首个垂直域包从数据接入到**一次性通过留出集验收**的工作日数，目标 **≤ 10 天**。所有局部改动都要回答「是否缩短这个数字、是否拉动下面任一条红线」。
2. **把总目标拆到每个子模块**（每条线一条红线，见 `policy/GOALS.json` 的 `subsystems`）：
   - S1 L0 自检 ≥138；S2 世界模型自检 ≥15；S3 对抗探针 ≥18；S4 构建检查 3/3；S5 E2E 演示 2/2
   - S6 演示校准后 ECE ≤0.10；S7 README 旧数字 0 处；S8 盲测通过率 =1.0
   - S9 真实域基准预测误差 ≤0.05；S10 治理开销占比 ≤0.10
3. **先测出今天基线，别凭感觉说「变好了」**：
   ```bash
   python tools/measure_baseline.py
   python <skill>/scripts/covenant.py goals-check --goals policy/GOALS.json --metrics policy/metrics.json
   ```

## 当前基线（2027-01-03 04:17，HEAD `131af4d` + Phase 0 工作树，Windows / Python 3.13.14，UTF-8 环境）

| 指标 | 基线 | 目标 | 判决 |
|---|---:|---:|---|
| 北极星 `domain_pack_time_to_holdout_days` | 未测（尚无域包） | ≤10 | UNMEASURED |
| S1 `core_selftest_passed` | 146 | ≥146 | PASS |
| S2 `world_selftest_passed` | 19 | ≥19 | PASS |
| S3 `probes_blocked` | 26 | ≥26 | PASS |
| S4 `build_checks_passed` | 3 | ==3 | PASS |
| S5 `e2e_demos_exit_zero` | 2 | ==2 | PASS |
| S6 `demo_ece_after` | 0.1249 | ≤0.10 | **FAIL（NEEDS_WORK）** |
| S7 `readme_stale_claim_occurrences` | 0 | ==0 | PASS |
| S8 `blind_eval_pass_rate` | 1.0（6/6） | ==1.0 | PASS |
| S9 `benchmark_prediction_error` | 未测（无基准） | ≤0.05 | UNMEASURED |
| S10 `governance_overhead_ratio` | 未测（未插桩） | ≤0.10 | UNMEASURED |

**诚实结论**：Phase 0 已把规则级缺陷（F1–F9 + 世界模型 4 个 P0）、Windows 编码与文档漂移清零（详见 `docs/PHASE0-REPORT.md`）；但「真正的世界模型能力」两条基线（真实域预测误差、域包交付周期）**尚未开测**，校准后在 8 样本演示集上的 ECE 仍高于红线。**当前整体判决 = NEEDS_WORK，不是达标。**

## 使用纪律

- 没有基线就没有对比；没有对比就没有验收。新增指标必须先写「怎么自动测」再写目标。
- 缺失指标一律 `UNMEASURED`，不得口头补齐；不达标是 `NEEDS_WORK`；只有全部通过才 `PASS`。
- 改目标或改测量口径必须走 `policy/PRINCIPLES.md`（对外口径变更须人拍板）。
- 测量脚本 `tools/measure_baseline.py` 只读运行、不改源码；它自动设 `PYTHONUTF8=1` 规避 Windows GBK 控制台崩溃（见 `docs/research/03-verify.md`）。
- 每次合并前重跑并在 PR 里贴 `metrics.json` 差异；数字变差必须有解释或回滚。

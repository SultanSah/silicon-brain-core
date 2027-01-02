# 更新日志（Changelog）

本项目遵循「先写能跑的代码，再从代码长出宪章；证据不足就收缩声称」的规范。所有数字以 [`policy/metrics.json`](policy/metrics.json) 与 [`tools/measure_baseline.py`](tools/measure_baseline.py) 的实测为准。

## v5.0 Phase 0 — 2027-01-03

> 主题：**可信基线**。修复 L0 规则级缺陷（F1–F9）+ 世界模型 4 个 P0，补齐回归测试、对抗探针、Windows 可移植性与 CI 矩阵，锁定首份可复算基线。完整证据见 [`docs/PHASE0-REPORT.md`](docs/PHASE0-REPORT.md) 与 [`THREAT_MODEL.md`](THREAT_MODEL.md) 第 11 节。

### 定位与对外内容

- 首页重写为「L0 可验证治理微内核 + L1/L2 神经-符号世界模型运行时 + v5.0 垂直世界模型工厂」三层叙事，并明确「当前还不是学习型世界模型」。
- 封面图 [`docs/hero.svg`](docs/hero.svg) 更新为 v5.0 Phase 0 视觉与数字；补充 CAC-Lab 发起与推进信息。
- 新增战略规划 [`docs/STRATEGY-2027.md`](docs/STRATEGY-2027.md)、三份深度研究 [`docs/research/`](docs/research/)、三套方法论文档 [`policy/PRINCIPLES.md`](policy/PRINCIPLES.md)、[`policy/GOALS.json`](policy/GOALS.json)、[`docs/skills/`](docs/skills/)、盲测 [`evals/`](evals/)、软件工厂 [`docs/factory/BOOTSTRAP.md`](docs/factory/BOOTSTRAP.md)。

### 修复 · L0 治理内核

| 编号 | 内容 |
|---|---|
| F1 | 公开窗口时间不可回填：新增 `Session.propose_change` 用受信任时钟；`PublicWindow.close(now=None)` 缺省 `time.time()`；远端 `propose_change` / `window_close` 忽略客户端 `proposed_at` / `now` |
| F2 | 成本单源（`action.cost` 优先并忽略独立 `cost` 形参）；`cost`/`duration` 强制非负有限数；`BudgetGuard.spent()` 只累计合法非负成本 |
| F3 | SQLite `verify()` 校验 4 个索引列与 payload 一致；`verify_ledger.py` 对篡改返回 1 |
| F4 | `Session.anchor_log` 加入 `_FROZEN`，建立后不可停用/替换 |
| F5 | `run_loop` 的 `may_stop` 语义修正：允许停止才停；禁止/缺失（fail-closed）继续到 `max_turns` |
| F6 | 终止后禁止写 `反对` / `窗口` 记录；远端窗口三操作先 `_assert_active()` |
| F7 | `DataCriterion` 语义校验：槽位角色、items 类型、`set_id/content_key` 重算、三集合不相交、阈值区间、与 payload 自洽 |
| F8 | TCP 守护共享单一 `_Server` + 互斥锁 + **每连接 owner 令牌**（只有 attach 的连接能操作会话；裸连接/重连被拒） |
| F9 | 远端 stdio 子进程与 `remote_server.py` 固定 UTF-8；脚本控制台输出 `errors="replace"`；`verify_ledger.py` 支持 `--help` |

### 修复 · L1/L2 世界模型运行时

- **校准强制**：`WorldModelEngine` 要求已拟合且 `n_samples ≥ 2` 的校准器（仅 `fitted=True` 的 0 样本恒等器被拒）；`allow_uncalibrated` 必须真 bool；`CycleOutcome` 新增 `outcome_kind` / `calibrator_hash` / `scorer_hash` / `winner_score`。
- **择优去自报**：候选先校准，再按确定性评分 `校准概率 − 0.25×min(estimated_cost, 1.0)` 排序；LLM 自报 `selection_score` 不再参与排序；`judge_hash` 由评分器/校准器/选择集派生，不接受覆盖。
- **不启动误差语义**：误差始终比较「预测 vs 观测」；`outcome_kind=abstained` 单列，不再把 `prior_state` 当预测。
- **闸门带 `args`**：`clean_action` 携带结构化 `args`，钩子/HITL 可见。
- **LLM 适配**：`estimated_cost` 非有限/负值按最保守的 1.0 处理；`selection_score` 非有限值清洗。
- **校准器**：`ProbabilityCalibrator` 新增 `n_samples`（`fit` 写入、`to_dict/from_dict` 传递）。

### 工程 · 测试 · CI

- 新增回归：L0 8 项（F1–F8）+ 世界模型 4 项；自检 **146 + 19 = 165** 项全过。
- 新增探针 8 条：窗口回填、负成本、SQLite 索引列、`may_stop`、终止后写反对、TCP 重连/裸连接复用、负成本记录、畸形判据产物；探针 **26 / 26** 全拦住。
- Windows 默认 GBK 控制台：8 条仓库脚本 **8/8 exit 0**；`PYTHONIOENCODING=cp1252`（模拟 GitHub Windows runner）同样全部 exit 0；`PYTHONUTF8=1` 模式同样全过。
- CI：`ubuntu-latest` / `windows-latest` × Python `3.11` / `3.13` 矩阵；最小权限、超时、并发取消；新增 `tools/measure_baseline.py --no-write`。
- 文档：README 旧数字（131/13）清零；CONTRIBUTING 验证清单改为 8 条；`remote_server.py` 强制 `--config`。

### 基线（2027-01-03 04:17，Windows / Python 3.13.14）

| 指标 | 值 |
|---|---:|
| L0 自检 / 世界模型自检 | 146 / 19 |
| 对抗探针 | 26 / 26 |
| 构建检查 / 端到端演示 | 3/3 脚本 / 2/2 |
| README 旧数字 | 0 |
| 盲测放权 | 6/6 `AUTHORIZED`（有界） |
| 演示校准后 ECE | 0.1249（红线 ≤0.10，**未达标**） |
| 真实域基准误差 / 治理开销 / 北极星 | `UNMEASURED`（Phase 1） |

**整体 `goals-check` 判决：`NEEDS_WORK`**（未达标不等同于失败；不达标不交差）。

### 行为变更（升级注意）

- `remote_server.py` 现在必须 `--config <file>`；不再支持首条客户端请求给出配置。
- 同一 TCP 守护进程只允许一个会话 attach；重连或第二条连接的任何请求都会被拒绝（需要新会话请重启服务）。
- 远端公开窗口使用服务端时钟：测试「窗口期满」需真实等待或把创世 `lower_bound` 设为 0；本地测试仍可用 `close(now=...)` 注入时间。
- `WorldModelEngine(...)` 不传已拟合（`n_samples≥2`）校准器会抛 `CoreError`；确需未校准路径必须显式 `allow_uncalibrated=True`。
- `Session.step_once` 以 `action["cost"]` 为唯一成本来源（若无则用 `cost` 参数）；负成本/非法值直接拒绝。
- `CycleOutcome` 新增字段有默认值，旧字段顺序不变；`PredictionError` 语义变化见上。

## v4.1 — 2026-12-28

- 新增 L1/L2 神经-符号世界模型运行时 `silicon_world/`：`WorldState` 图谱、`StatePatch`、确定性预测误差、Platt 校准、OpenAI 兼容适配器 + 离线仿真后端、子进程/Docker 沙箱、三库因果记忆与免疫印记、完整单步闭环。
- 新增 `OBSERVATION_FIELDS` / `TERMINATION_FIELDS`、SQLite WAL 账本、`HoldoutCounterLog`、运维方锁定配置与 TCP 守护模式。
- 自检增至 153 项（138 + 15），对抗探针 18 条。

## v4.0 — 2026-12

- 进程外账本与闸门（`remote.py` / `remote_server.py`）：客户端无账本、无授权对象、无钩子；四条语言天花板结构性化解。

## v3.0

- 变更入链（第五类记录）；公开窗口只能由链上变更开启；窗口锚全部由链与创世记录派生。

## v1.6 – v2.1

- 签名层收缩为只签判据载荷与工具表字段；反对即入链、计数入链；`replay` 只认账本；四条语言天花板写进自检。

历史红队 8 轮全 FAIL 的记录与缺陷编号见 [README.md](README.md) 与 [THREAT_MODEL.md](THREAT_MODEL.md)。

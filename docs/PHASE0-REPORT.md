# Phase 0 执行报告：可信基线（W1–W2 的第一轮）

| 项 | 值 |
|---|---|
| 日期 | 2027-01-03（Asia/Shanghai） |
| 起点 | `131af4d`（`v4.1 + L1/L2 神经-符号世界模型底座`） |
| 依据 | `docs/STRATEGY-2027.md` §4.9（P0 修复清单）+ §10（立即行动）；`policy/PRINCIPLES.md` P1/P4 |
| 交付性质 | 源码/测试/CI/文档修改 + 新方法论文档；**未执行 git commit**（按仓库规则，等待维护者审阅后提交） |
| 结果 | 自检 `146 + 19 = 165` 全过；对抗探针 `26 / 26` 全拦住；8 条脚本默认 Windows 控制台与 UTF-8 模式均 exit 0；`goals-check` 仍为 `NEEDS_WORK`（仅 ECE 红线 + 3 项 UNMEASURED，属 Phase 1） |

---

## 一、修了什么（按缺陷编号）

### A. L0 治理内核（`docs/research/01-core.md` F1–F9）

| 编号 | 缺陷 | 修复 | 修改位置 | 回归证据 |
|---|---|---|---|---|
| **F1** | 公开窗口 `proposed_at` 提案方回填 + 远端 `now` 由客户端给 → 可零等待关闭 | ①新增 `Session.propose_change(...)`，`proposed_at` 由本地受信任时钟写入；②`PublicWindow.close(now=None)` 缺省取 `time.time()`；③远端 `propose_change` / `window_close` 一律用服务端时钟，**忽略客户端 proposed_at / now**；④远端窗口三操作先 `_assert_active()` | `silicon_core/session.py`、`governance.py`、`remote.py` | 测试 `【v5.0/F1】`；探针「公开窗口时间回填（proposed_at/now）」 |
| **F2** | `BudgetGuard` 负成本/双来源 `cost` 绕过 | ①`Session.step_once` 成本单源：`action.cost` 优先并**忽略独立 cost 形参**；②`cost`/`duration` 必须非负有限数（构造期 `make_record` + `step_once` 双重校验）；③`BudgetGuard.spent()` 只累计合法非负成本 | `silicon_core/__init__.py`、`session.py`、`governance.py` | 测试 `【v5.0/F2】`；探针「负成本记录写入」「负成本/双来源成本绕过预算」 |
| **F3** | SQLite `verify()` 漏校验 4 个索引列 → 篡改后仍「通过」且留出集额度可重置 | `verify()` 读取并逐项比对 `eval_set_id / eval_set_role / change_hash / action_rec_hash` 四列与 payload 派生值；不一致即 `(False, i)` | `silicon_core/storage.py` | 测试 `【v5.0/F3】`（含 `verify_ledger.py` exit 1）；探针「SQLite 索引列篡改后 verify 仍通过」 |
| **F4** | `Session.anchor_log` 不在 `_FROZEN`，可中途置 `None` 静默停用自动锚定 | `anchor_log` 加入 `_FROZEN`（不可替换、不可删除） | `silicon_core/session.py` | 测试 `【v5.0/F4】` |
| **F5** | `run_loop` 的 `may_stop` 语义反转（禁止停止→停止；允许停止→继续） | 改为：`may_stop()==True`（允许停止）→ 结束循环；`False`/缺失（fail-closed）→ 继续下一 turn 到 `max_turns`；注释写明语义 | `silicon_core/session.py` | 测试 `【v5.0/F5】`；探针「may_stop 语义反转」 |
| **F6** | 终止后仍可写反对/窗口记录；远端窗口操作不查终止态 | `_POST_TERM_FORBIDDEN` 增加 `"反对"`、`"窗口"`；`PublicWindow` 写操作受 `Ledger/SQLite` 终止检查约束；远端 `window_open/window_object/window_close` 先 `_assert_active()` | `silicon_core/__init__.py`、`remote.py` | 测试 `【v5.0/F6】`；探针「终止后写入反对记录」 |
| **F7** | `DataCriterion.from_artifact` 只查存在性；畸形产物/本地直接构造可绕过留出集隔离 | 新增 `_validate_data_sets`：槽位角色、items 类型、`set_id/content_key` 重算一致、三集合两两不相交、阈值 ∈[0,1] 有限数、确认上限非负整数；`__post_init__` 同时校验 `sets/thresholds/holdout_limit` 与 payload 一致；`from_artifact` 校验 `*_id` 与集合一致 | `silicon_core/criterion.py` | 测试 `【v5.0/F7】`；探针「畸形判据产物（holdout 角色=择优）」 |
| **F8** | TCP 每连接新建 `_Server` → 重连丢账本、锚文件冲突 | `_TCPServer` 持有单一共享 `_Server` + 互斥锁；**每个连接一个 owner 令牌，只有 attach 的那条连接能操作会话**（新连接不 attach 直接 `step/verify/export` 被拒）；重连 attach 被「会话已 attach」拒绝；`server_close` 统一关闭；`daemon_threads=True` | `silicon_core/remote.py` | 测试 `【v5.0/F8】`（含裸 socket 无 attach 被拒）；探针「TCP 重连丢账本/锚冲突/未 attach 复用会话」 |
| **F9** | Windows 下 `RemoteSession` stdio 子进程未固定 UTF-8 | `Popen(..., encoding="utf-8", errors="replace")` + 子进程 `-X utf8`；`remote_server.py` 对 stdin/stdout `reconfigure(encoding="utf-8", errors="replace")` | `silicon_core/remote.py`、`remote_server.py` | 默认 Windows 控制台 & `PYTHONUTF8=1` 两种模式全部通过 |

> 诚实边界：本地受信任代码仍可直接用 `make_change_record(proposed_at=...)` 伪造时间（进程内对手属已声明的语言天花板）；F1 修复的是**集成误用**（提供 `Session.propose_change` 安全入口）与**远端边界**（服务端时钟），不声称防住进程内对手。

### B. L1/L2 世界模型四个 P0（`docs/research/02-world.md` F2/F3/F4/F5）

| 缺陷 | 修复 | 修改位置 | 回归证据 |
|---|---|---|---|
| **校准门默认可绕过**（未拟合恒等放行） | `WorldModelEngine` 要求已拟合且 `n_samples≥2` 的 `ProbabilityCalibrator`（仅 `fitted=True` 的 0 样本恒等器被拒）；`allow_uncalibrated` 必须真 bool（`"false"`/`1` 拒绝）；未满足且未显式 `allow_uncalibrated=True` → `CoreError`；`CycleOutcome` 记录 `calibrator_hash` / `scorer_hash` / `winner_score` / `outcome_kind` | `silicon_world/engine.py`、`calibration.py` | 测试 `【v5.0】未拟合校准器必须被拒绝`（含 `"false"` 与 `fitted=True` 恒等器）；`world_demo` 传已拟合校准器 |
| **择优依赖 LLM 自报 `selection_score`** | 先对每个候选 `calibrate_judgment`，再按确定性评分器排序：`score = 校准概率 − 0.25 × min(estimated_cost, 1.0)`（模型自报 `selection_score` 不再参与排序）；比较记录 `得分` 写计算值、`判定器哈希` 由评分器版本+校准器+选择集派生且不接受调用方覆盖；候选 `candidate_id` 必须唯一；`selection_score` 非有限数清洗；非有限/负 `estimated_cost` 按最保守的 1.0 处理（不洗成 0） | `silicon_world/engine.py`、`llm.py` | 测试 `【v5.0】候选排序不信任模型自报 selection_score…` |
| **「不启动」被记 0 误差**（奖励不行动） | 误差始终比较「预测状态 vs 实际观测状态」；`不启动` 不再把 `pred_for_error` 换成 `prior_state`；`outcome_kind ∈ {executed, abstained, gate_blocked, no_tool}` 写入 `CycleOutcome`；只有候选本身预测「不变」时 abstained 才是 0 误差 | `silicon_world/engine.py` | 测试 `【v5.0】「不启动」不再被记为 0 误差…` |
| **闸门动作输入不含 `args`** | `clean_action` 增加 `args`（结构化 dict），本地 `step_once` 与远端 `step` 的机械钩子/ HITL 都能看到具体参数 | `silicon_world/engine.py` | 测试 `【v5.0】闸门动作输入携带 args…` |

### C. 可移植性 & CI

- `tests/test_core.py`、`tests/test_world.py`、`probe.py`、`demo.py`、`world_demo.py`、`checks/field_audit.py`：入口对 stdout/stderr `reconfigure(errors="replace")`，GBK/cp1252 控制台不再因 `✓`/`🔒` 崩溃。
- 所有 `verify_ledger.py` 子进程调用：`-X utf8` + `encoding="utf-8", errors="replace"`。
- `verify_ledger.py --help/-h` 支持（退出码 0）。
- `.github/workflows/ci.yml`：matrix `ubuntu-latest`/`windows-latest` × Python `3.11`/`3.13`；`permissions: contents: read`、`timeout-minutes: 15`、`concurrency` 取消旧运行；新增 `tools/measure_baseline.py --no-write` 步骤。
- `tools/measure_baseline.py` 自动设置 `PYTHONUTF8=1` 并解析全部计数 → `policy/metrics.json`。

### D. 文档与目标

- `README.md`：旧数字 131→146、13→26、自检 165（146+19）、探针 26；Windows 说明；目录结构补充 `policy/ evals/ tools/ docs/…`。
- `CONTRIBUTING.md`：验证清单 6 条→8 条（补 `tests/test_world.py`、`world_demo.py`）。
- `policy/GOALS.json`：S1 146、S2 19、S3 26；重新测量后 **README 旧数字 = 0**（S7 PASS）。

---

## 二、前后对比（实测）

| 指标 | Phase 0 前（2027-01-03 03:36） | Phase 0 后（2027-01-03 04:17） |
|---|---:|---:|
| L0 自检通过 | 138 | **146**（+8 回归） |
| 世界模型自检通过 | 15 | **19**（+4 回归） |
| 对抗探针拦住 | 18 / 18 | **26 / 26**（+8 探针） |
| 构建期检查脚本 | 3/3 | 3/3 |
| 端到端演示 | 2/2 | 2/2 |
| README 旧数字出现 | 7 | **0** |
| 演示校准后 ECE | 0.1249 | 0.1249（未动校准器，S6 仍 FAIL ≤0.10） |
| 默认 Windows 控制台 8 条脚本 | 5 条 exit 1 | **8/8 exit 0** |
| `-X utf8` 下 `test_core` | 135/138（3 失败） | **146/146** |
| 盲测 | 6/6 AUTHORIZED | 6/6 AUTHORIZED |
| `goals-check` | NEEDS_WORK | NEEDS_WORK（仅 S6 FAIL + S9/S10/北极星 UNMEASURED） |

复现命令：
```bash
python tests/test_core.py            # 通过 146 项
python tests/test_world.py           # 通过 19 项
python probe.py                      # 拦住 26 / 26
python checks/code_checks.py         # 5 项全过
python checks/field_audit.py         # 49 字段 / 7 类全过
python checks/spec_checks.py CHARTER.md   # 4 项全过
python demo.py && python world_demo.py
python tools/measure_baseline.py     # 写 policy/metrics.json
python <skill>/scripts/covenant.py goals-check --goals policy/GOALS.json --metrics policy/metrics.json
```

---

## 二·补 · 独立复核（phase0-reviewer）发现与处置

| 严重度 | 发现（复核实测） | 处置 |
|---|---|---|
| **阻断** | F8 共享 `_Server` 后，第二条 TCP 连接**不 attach 也能直接 `step/verify/export`**（因为会话已由第一条连接 attach） | 每个连接分配 owner 令牌；`_Server.handle(req, owner)` 校验只有 attach 的连接能操作会话；新连接未 attach 直接请求 → `CoreError("该连接未 attach 本会话…")`；单元测试与探针均补「裸 socket 无 attach 被拒」断言 |
| 重要 | `bool(allow_uncalibrated)` 使 `"false"`/`1` 被当真；`ProbabilityCalibrator(fitted=True)` 的 0 样本恒等器过门 | `allow_uncalibrated` 必须真 bool；校准器新增 `n_samples`（`fit` 写入、`to_dict/from_dict` 传递），引擎要求 `fitted and n_samples>=2`；补测试 |
| 重要 | README 写裸启 `remote_server.py`（首条客户端给配置），与配置锁定矛盾 | `remote_server.py` CLI 强制 `--config`（缺失返回 2）；README 改为 `--config server.json`；THREAT_MODEL §11 记录残余（库接口仍保留首配能力，仅嵌入式） |
| 次要 | `WorldModelEngine(judge_hash=...)` 可覆盖判定器哈希 | 改为由评分器/校准器/选择集派生；传入不一致值直接 `CoreError` |
| 次要 | LLM 输出 `estimated_cost=1e309` 被洗成 0（看起来免费） | 非有限/负成本按最保守的 `1.0` 处理 |
| 次要 | README/THREAT_MODEL 少量过时句（跨创世计数、core 骨架、独立闸门） | 已更新为 v4.1/v5.0 现状；THREAT_MODEL §11 增补复核处置 |

复核实测（默认控制台 & UTF-8 模式）：8/8 脚本 exit 0；自检 146/19、探针 26/26；`measure_baseline.py` exit 0；`goals-check` exit 1（仅 S6 FAIL + 3 项 UNMEASURED）。

---

## 三、明确未做 / 留给 Phase 1（如实）

1. **S6 ECE ≤0.10**：当前仍是 8 样本演示集（0.24→0.1249）。需要 ≥100 条真实/半真实校准样本与基准后重标（Phase 1 的 E1）。
2. **S9 真实域预测误差 / S10 治理开销**：无基准、无插桩 → UNMEASURED。
3. **StateStore 状态快照**、轨迹数据集 `dataset.py`、`Spec` 领域契约、`planner.py`、`dynamics.py`、`train.py`（Phase 1/2）。
4. **远程路径三库记忆与 HITL 审批**：`RemoteSession` 仍跳过 `CausalMemory`；`hooks_from_spec` 只有 deny+budget；`_Server` 不持有审批回调（P1，Phase 1）。本次已让闸门看到 `args`，为 HITL 铺路。
5. **轨迹连续性校验**（`prior_state_hash == 上一条观测的 observed`）与状态快照上链复算：Phase 1（StateStore）。
6. **`anchor_log` 首设后不可变**已做；`pin` 冻结、`HoldoutCounterLog` 前缀截断、TCP 认证/TLS、`DataCriterion` 评分函数进裁决链等更深项仍在 `docs/research/01-core.md` 的 F10–F18 / C12–C16 中登记，属 Phase 1+ 或明确边界。
7. **GitHub Actions 实际运行**：本地已验证 Windows 默认控制台与 UTF-8 两种模式；CI 新矩阵需 push 后由 GitHub 实跑确认（本轮未 commit/push）。
8. **`Session` 远端重连策略变化**：共享单 `_Server` 后，同一服务进程只允许一个会话 attach（第二个连接会被「会话已 attach」拒绝）；需要新会话请重启服务或按运维配置新开服务。这是刻意的 fail-closed（旧行为会静默丢账本），但属于行为变更，部署方需知晓。

---

## 四、残余风险与使用提示

- 进程内对手仍可绕过（Python 能力安全天花板，见 `THREAT_MODEL.md`）；以上修复面向**诚实误用 + 远端客户端**。
- 远端窗口/变更现在使用服务端时钟：测试需要「窗口期满」时请用真实等待或把创世 `lower_bound` 设为 0；本地测试仍可用 `close(now=...)` 注入时间。
- 共享 TCP 服务只服务一个会话（Fail-closed）；多客户端并发请求由 `state_lock` 串行化。
- 校准器现在必须已拟合（或显式 `allow_uncalibrated=True` 并自行承担未校准风险）；直接 `WorldModelEngine(...)` 不传校准器会抛 `CoreError`。

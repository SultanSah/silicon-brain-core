# 硅基大脑 2027 战略与架构规划
## 从可验证治理内核到「垂直世界模型工厂」（v5.0 提案）

> **状态说明（2027-01-03 后补）**：本文是 Phase 0 执行前的规划基线；§2 的现状、缺口与基线为修复前快照（138/15/18 等）。**Phase 0 已完成**，最新结果见 [`PHASE0-REPORT.md`](PHASE0-REPORT.md) 与 `policy/metrics.json`；Phase 1–4 尚未实施。当前对外基线以 `policy/metrics.json` 为准。

| 项 | 值 |
|---|---|
| 日期 | 2027-01-03（Asia/Shanghai） |
| 对象 | `https://github.com/SultanSah/silicon-brain-core`，HEAD `131af4d`（2026-12-28，`v4.1 + L1/L2 神经-符号世界模型底座`） |
| 方法 | 逐文件精读 + 三路并行分析（L0／L1-L2／独立实测）+ 历史拍板反推原则 + 留出盲测 + 三关过滤 |
| 证据附件 | `docs/research/01-core.md`、`docs/research/02-world.md`、`docs/research/03-verify.md`、`policy/evidence-registry.md` |
| 方法论附件 | `policy/PRINCIPLES.md`、`policy/GOALS.json`、`policy/metrics.json`、`evals/CASES.json`、`evals/ANSWERS.json`、`docs/skills/empirical-research.md`、`docs/factory/BOOTSTRAP.md` |
| 本次改动范围 | **只新增文档、策略文件与一个只读测量脚本**；未改业务源码、未 git commit |

> 一句话：**这套仓库最值钱的不是「世界模型」这四个字，而是一套能把「预测—裁决—执行—观测—误差」做成可审计、可复算、可校准闭环的治理骨架。下一步不是把它吹成通用世界大模型，而是给这副骨架装上可训练的轻量动力学、领域契约和交付工厂，让它成为「垂直行业 10 个工作日交付一个可验证世界模型域包」的底座。**

---

## 0. 执行摘要（一页）

**我们有什么（实测）**
- L0 可验证治理微内核：哈希链账本、5+2 类封闭记录、判据插件（选择集/留出集/校准集三集合隔离）、一次性确认与跨创世计数、机械钩子、沙箱谱系、公开窗口、Ed25519 签名、外部锚定、SQLite WAL、进程外账本/闸门。零第三方依赖。
- L1/L2 神经-符号世界模型运行时：不可变 `WorldState` 图（实体/关系/事实/不确定度）+ `StatePatch` + 确定性预测误差；Platt 校准；OpenAI 兼容后端 + 离线确定性后端；子进程/Docker 沙箱；三库记忆与免疫印记；完整 `run_cycle` 单步闭环。
- 实测基线（Windows 11 / Python 3.13.14，需 UTF-8 环境）：**L0 自检 138/138、世界模型自检 15/15、对抗探针 18/18、构建期检查 5+4 项全过、字段盘点 49 字段/7 类、两个演示均通过**。但按 README 原样在默认 GBK 控制台直接跑，**8 条脚本有 5 条 exit 1**（打印 `✓`/`🔒` 崩溃）；`-X utf8` 下 3 项核心测试因 `remote.py` 子进程管道未固定 UTF-8 而失败。CI 仅 Ubuntu + Python 3.11，所以从未暴露。

**我们缺什么（关键判断）**
- 它现在**还不是学习型世界模型**：没有可训练动力学、没有训练/评估数据管线、没有多步 rollout、没有规划；`prediction_error` 只入账/入记忆，**不回灌**预测器或校准器；`RemoteSession` 路径甚至不写记忆（`engine.py:301-321`）。
- 「候选反事实比较」名不副实：排序依据是 LLM 自报的 `selection_score`（`llm.py:135-148`、`engine.py:202-208`），从未调用选择集评分器 → 模型可自我抬分、可被提示注入。
- 校准门默认可被绕过：未传校准器时构造的是未拟合校准器，恒等放行（`engine.py:139`、`calibration.py:177-183`）；校准的是「判断正确率」而非「转移预测准确率」，运行时无标签。
- 「不启动」被记成 0 误差（`engine.py:263-273`，演示周期 2 实测 `0.0000`）→ 即使将来拿误差当训练信号，也会**奖励不行动**。
- 三类一致性缺口：`RemoteSession` 无 HITL（`remote.py:44-60`）、引擎传给闸门的动作不含 `args`（`engine.py:224-232`）；状态无 schema/不变量；LLM 适配器缺重试/限流/真实成本计量；三库记忆不持久、只写不读。
- **L0 核心本轮实测发现 6 处可稳定复现的规则级缺陷**（`docs/research/01-core.md` F1–F8）：公开窗口 `proposed_at` 可由提案方回填 → 零等待关闭；`BudgetGuard` 可被「闸门读 `action.cost`、记账写独立 `cost`」+ 负成本绕过；SQLite `verify()` 漏校验 4 个索引列 → 篡改后 `verify_ledger.py` 仍报通过且留出集额度可被重置；`run_loop` 的 `may_stop` 语义反转；终止后仍可追加反对/窗口记录；TCP 每连接新建服务端 → 重连丢账本、锚文件冲突。此外评分函数不进入 `step_once` 裁决链、`DataCriterion` 语义校验缺失。这些是「可验证」承诺的真实缺口，必须在 v5 认证前修复。

**方向（一句话）**
> 打造 **「垂直世界模型工厂」（Vertical World-Model Factory）**：一个可验证的轻量世界模型运行时 + 一套把行业数据变成可验收域包的交付流水线。轻量 = 符号本体做骨架、轻量统计模型做可训练动力学、LLM 只做候选提议、校准+验证+账本做可信度；数据几百到几万条轨迹、CPU 可训、10 个工作日交付一个通过留出集验收的域包。

**路线（分阶段，过三关才继续）**
1. **Phase 0（第 1–2 周）**：修 L0 F1–F9 + 世界模型 4 个 P0 + 文档对齐 + CI 加 Windows 矩阵；基线锁进 `policy/metrics.json`。**已执行并通过本地验收**：自检 146+19、探针 26/26、README 旧数字 0、默认 Windows 8/8 脚本 exit 0；详见 `docs/PHASE0-REPORT.md`。
2. **Phase 1（第 3–6 周）**：领域契约 `spec.py` + 轨迹数据集（StateStore 快照）+ 合成基准 + E1/E2 最小实测；用数字决定是否自研动力学。
3. **Phase 2（第 7–12 周）**：轻量动力学（规则 + 逻辑回归/决策表 + 校准）接入引擎、候选选择去自报化、单步规划；跑通首个参考域包的 shadow 模式。
4. **Phase 3（第 13–20 周）**：软件工厂（COLLECT/LEAD/BUILD/PROVE）+ 首个真实设计伙伴 pilot + 有限放权（仅可逆低风险动作）。
5. **Phase 4（第 21–32 周）**：第二垂直域 + 公开基准 + 认证/审计服务 + 商业模式闭环。

**三个数字（当前 → 目标）**
- 北极星：首个域包从数据接入到**一次性通过留出集验收** ≤ **10 个工作日**（当前 **UNMEASURED**，尚无域包）。
- 决策放权：留出旧题盲测 **6/6**（当前已 `AUTHORIZED`，仅覆盖所考决策类）。
- 安全/一致性底线：自检 138+15、探针 18/18、构建检查全过（当前保持）；基线中 2 条 FAIL：`demo_ece_after=0.1249`（红线 ≤0.10）、README 旧数字 7 处（红线 0）。**整体判决 = NEEDS_WORK，不是达标。**

---

## 1. 研究方法与证据边界

- **证据分级**：A＝本轮直接读取/复现（命令输出、文件行号）；B＝仓库文档自述或外部 API 佐证；C＝二手/不可核验（如"红队 8 轮"无原始脚本，单提交无历史）；D＝推断或假设（如领域打分、目标阈值）。
- **不改源码**：三个分析线程（core / world / verifier）只读源码、各写独立报告；主线程只新增规划/策略/测量文件。
- **诚实边界**：本规划是「地图」，不是「领域」。行业打分与时间表是待验证假设；实验阈值在第一次实测后回填基线，失败即停。
- **复现命令**：`python tools/measure_baseline.py`（自动设 UTF-8，产出 `policy/metrics.json`）；`covenant.py principles-check / goals-check / blind-score`（见 `policy/`、`evals/`）。

---

## 2. 现状深度剖析

### 2.1 一句话定位（它现在究竟是什么）

> **符号状态机（不可变 `WorldState` + `StatePatch` + 确定性误差）+ LLM 候选提议器（神经部分仅此）+ 离线 Platt 校准门 + L0 治理闸门/隔离沙箱 + 哈希链预测-观测账本 + 被动三库记忆** 的「世界模型外壳 / 可验证决策运行时」。

按严格定义（存在从数据拟合、在留出转移上降低误差、且误差回灌训练/校准的动力学）它**不是**学习型世界模型；按弱定义（维护显式信念状态、对动作后果给出可检验预测、用观测校正）它**满足**。这是 v5 规划的起点，不是贬低——能把治理与验证做到这个程度，正是多数「世界模型」项目缺的那一半。

### 2.2 资产盘点

| 层/模块 | 做什么 | 成熟度 | 证据 |
|---|---|---|---|
| `silicon_core/__init__.py` | 封闭记录/枚举、canonical/digest、`Authority`、`make_record` 等 7 类记录构造、`Ledger`、插件与版本钉住 | 高（构造期强制） | 138 项自检；`docs/research/01-core.md` |
| `criterion.py` | `CriterionPlugin`/`EvalSet` 三集合、一次性确认、计数、`DataCriterion`（无评分代码的数据化判据） | 高 | 三集合不相交、留出集进选择被拒 |
| `governance.py` | 沙箱档位 1–5、`HookResult`、`Hooks`、`BudgetGuard`、`PublicWindow`（反对入链、replay 回退） | 高 | 探针 18/18；`THREAT_MODEL.md` |
| `session.py` | 会话循环、`step_once` 唯一公开写入口、观测记录、终止可达 | 高 | `tests/test_core.py` |
| `storage.py` | SQLite WAL 持久化账本，与 JSON 导出等价 | 中高 | `world_demo.py` 第三方复算通过 |
| `trust.py` | Ed25519 产物签名、`AnchorLog`、`HoldoutCounterLog`、终止标记 | 高（需外部持有副本） | 探针；`THREAT_MODEL.md` 第 8–9 节 |
| `remote.py` / `remote_server.py` | 进程外账本+闸门（stdio/TCP），客户端只持句柄 | 中高 | `test_core` v4.0/v4.1 用例；`world_demo` |
| `silicon_world/state.py` | 显式世界状态、补丁、确定性误差 [0,1] | 中（无 schema/时序/不变量） | `state.py:283-350` |
| `silicon_world/calibration.py` | Platt、ECE、Brier、一致性投票 | 中（离线、小样本、默认不拟合） | `calibration.py:121-218` |
| `silicon_world/llm.py` | OpenAI 兼容适配器、严格 JSON 解析 fail-closed、确定性离线后端 | 中（无重试/限流/成本计量） | `llm.py:151-412` |
| `silicon_world/sandbox.py` | 子进程沙箱（3 档）、Docker 沙箱（1 档）、HITL、`GovernedExecutor` | 中高 | `sandbox.py:151-332` |
| `silicon_world/memory.py` | 三库分离记忆、证据/线索派生、免疫印记、带句柄洗髓 | 中（不持久、只写不读、远程跳过） | `memory.py:23-194` |
| `silicon_world/engine.py` | 单步主循环：提议→比较→校准→闸门→执行→观测→误差→记忆 | 中（单步、自评排序、误差语义缺陷） | `engine.py:177-337` |
| 测试/探针/构建检查 | 138+15 自检、18 探针、5 代码检查、字段盘点、4 文档检查 | 高（本轮实测全过，需 UTF-8） | `03-verify.md` |
| `docs/`、`README`、`CHARTER`、`THREAT_MODEL` | 宪章六条、威胁模型、诚实边界、红队记录 | 高（有 5 处旧数字、红队无原始产物） | `03-verify.md` |

### 2.3 实测基线（2027-01-03，`policy/metrics.json`）

| 指标 | 基线 | 红线 | 判决 |
|---|---:|---:|---|
| 北极星 `domain_pack_time_to_holdout_days` | —（尚无域包） | ≤10 天 | UNMEASURED |
| `core_selftest_passed` | 138 | ≥138 | PASS |
| `world_selftest_passed` | 15 | ≥15 | PASS |
| `probes_blocked` | 18 | ≥18 | PASS |
| `build_checks_passed` | 3/3 脚本（code 5 项+field 49 字段+spec 4 项） | ==3 | PASS |
| `e2e_demos_exit_zero` | 2/2 | ==2 | PASS |
| `demo_ece_after` | 0.1249（0.24→0.1249） | ≤0.10 | **FAIL** |
| `readme_stale_claim_occurrences` | 7（131 项/13 条旧数字） | ==0 | **FAIL** |
| `blind_eval_pass_rate` | 1.0（6/6） | ==1.0 | PASS |
| `benchmark_prediction_error` | —（无真实基准） | ≤0.05 | UNMEASURED |
| `governance_overhead_ratio` | —（未插桩） | ≤0.10 | UNMEASURED |

- 演示关键数值：预测误差 0.1667；Brier 0.0912→0.0477；账本 7 条记录第三方复算通过。
- 总体判决：**NEEDS_WORK**（有 2 条红线下滑、3 条未测）。

### 2.4 已证明的能力（应当保留与放大的资产）

1. **证据级审计链**：每条裁决/比较/观测/终止记录有哈希、写入即校验；`verify_ledger.py` 可第三方复算。**限定**：SQLite 模式下 4 个索引列漏校验（`01-core.md` F3），`verify` 也不重跑构造规则（F15）——修复后才算完整。
2. **fail-closed 工程纪律**：LLM 输出畸形/越界/网络异常→`Noul` 弃权；派生字段白名单剥离；沙箱/钩子非法返回即拒。
3. **留出集防污染**：三集合不相交、写入层强制角色、一次性确认计数以内容哈希为键、跨创世计数日志、免疫印记禁入留出集。
4. **可插拔判据与版本钉住**：`DataCriterion`（无评分代码）已为进程外验签铺路。
5. **隔离执行 + 治理闸门**：`GovernedExecutor` 在 L0 未放行时零副作用；子进程/Docker 两档。
6. **轻量校准/评测工具**：Platt/ECE/Brier/一致性投票，零依赖可独立复用。
7. **方法论资产**：六条承重宪章、三条元规则、诚实威胁模型、红队驱动迭代——这在 AI 基础设施项目里非常稀缺。

### 2.5 关键缺口（P0/P1/P2，按影响排序）

| 级别 | 缺口 | 证据 | 影响 |
|---|---|---|---|
| **P0** | 择优依赖 LLM 自报 `selection_score`/`estimated_cost`，选择集评分器从未被调用 | `llm.py:135-148`、`engine.py:202-208` | 候选比较名不副实，模型可抬分/被注入 |
| **P0** | 校准门可被默认绕过（未拟合恒等）；只校准判断概率不校准转移预测；无运行时标签；校准集未接线 | `engine.py:139,211`、`calibration.py:132-183` | 置信度治理名义存在；无法给行业 SLA |
| **P0** | 误差语义被污染：「不启动」强制 0 误差；L0 拒绝混入误差；无 prior↔last observed 连续性校验；状态不上链导致第三方无法复算误差 | `engine.py:263-274`、`session.py:266-301` | 奖励「不行动」；无法当训练信号 |
| **P0** | 无学习闭环：无动力学参数、无轨迹数据集、无训练入口；`propose` 不接收记忆/误差 | `engine.py:300-321`、`llm.py:44-57` | 不可能「越用越准」；不构成学习型世界模型 |
| **P0** | Windows 可移植性：默认 GBK 控制台 5/8 脚本崩溃；`remote.py:352` `Popen(text=True)` 未固定 UTF-8 导致 `-X utf8` 下 3 项失败；CI 仅 Ubuntu/3.11 | `03-verify.md` 第 2/5 节；`.github/workflows/ci.yml` | 开箱即用不成立；跨平台 CI 缺失 |
| **P0** | **L0 六处可复现规则缺陷**：①公开窗口 `proposed_at` 提案方回填 → 零等待关闭；②`BudgetGuard` 负成本/双来源 `cost` 绕过；③SQLite `verify()` 漏校验 4 个索引列 → 篡改后仍「通过」且留出集额度可重置；④`run_loop` `may_stop` 语义反转；⑤终止后仍可写反对/窗口记录；⑥TCP 每连接新建 `_Server` → 重连丢账本与锚冲突 | `docs/research/01-core.md` F1/F2/F3/F5/F6/F8（第 396–419 行）；`governance.py:217,291-294`；`session.py:374-375`；`storage.py:253-299`；`remote.py:298-313` | 现有 138 项自检 + 18 条探针未覆盖；「第三方复算」「预算/留出集纪律」在这几处不成立 |
| **P0** | 评分函数不进入 `Session.step_once` 裁决链（`score` 由调用方 `action["score"]` 提供）；`DataCriterion.from_artifact` 无语义校验（畸形签名产物可绕过留出集隔离）；`carry_over` 未被会话调用 | `docs/research/01-core.md` C9/C12/F7/F16；`session.py:177-254`；`criterion.py:200-244` | 裁决链的「判据」实际未执行；签名产物语义可被绕过（需签名方出错或无信任根） |
| P1 | 远程网关无 HITL；HITL 看不到 `args`（`engine.py:224-232` 只传 name/tool/step_kind） | `remote.py:44-60`、`engine.py:224-232` | 高风险动作自动放行/审批信息不足 |
| P1 | 三库记忆不持久、只写不读、`RemoteSession` 跳过、`prune_working_context` 从未被主循环调用 | `engine.py:301-321`、`memory.py` | 生产重启即失忆；免疫被动无效 |
| P1 | 状态模型扁平：无 schema/类型/单位/不变量/时序；`uncertainties`/关系 `weight` 不参与计算 | `state.py:21-78,148-254` | 垂直域难约束；误差被大状态稀释 |
| P1 | 单步无 rollout/规划/不确定性传播；LLM 适配器缺重试/限流/真实 token 成本；`selection_score` 可 NaN/越界 | `engine.py:177-337`、`llm.py` | 只能做一步反应式决策 |
| P1 | 工具风险双轨：引擎不校验 `ToolSpec` 与 `ToolRegistry` 一致；未声明工具按非高风险放行；档位 3/4 也允许不可逆动作 | `engine.py:121-142`、`sandbox.py:325-331` | 声明与执行不一致的绕过面 |
| P1 | L0 次高：`Session.anchor_log` 不在 `_FROZEN`（可静默停用自动锚定）；`replay` 不校验窗口期时长；迟到反对永久使 replay 失败且无真正回退执行；`HoldoutCounterLog` 前缀截断可通过 `verify()`；TCP 无认证/TLS；终止标记可覆盖；长账本多处 O(N) 读取 | `docs/research/01-core.md` F4/F10/F11/F12/F13/F14/F18 | 完整性/性能的次级缺口 |
| P2 | 文档漂移：README 7 处旧数字、CONTRIBUTING「六条」实为 8 步；`calibration.py` docstring 称 token logprobs 但未实现；红队 8 轮无原始产物 | `03-verify.md` C4/C9/C11 | 可信度折损 |
| P2 | 无真实成本计量（自报 cost）、无并发/多租户/状态隔离测试、`judge_hash`/校准器版本未入观测记录 | `engine.py:139-142`、`governance.py:125-145` | 生产化缺口 |

> 完整清单（G1–G15）见 `docs/research/02-world.md` 第 9.1 节；L0 代码级发现见 `docs/research/01-core.md`。

### 2.6 从八轮红队学到的四条方法论（也是本规划的执行纪律）

1. **少条款、机制承重**：147 条条款三轮 FAIL → 六条宪章 + 代码/构建期检查（P1）。规划本身也不能写成 100 条愿望清单。
2. **可数事实承重**：不要求「谁独立/谁同意」，只问「有没有成立的可复算反对」「确认次数是否超限」（P2）。
3. **证据不足就收缩声称，把天花板写进测试**：源码摘要不可靠 → 签名只签载荷；四条语言天花板写成回归测试（P4）。
4. **同一失败模式两轮修不掉就换边界**：进程内打补丁 8 轮 → v4.0 把账本与闸门移出进程（P5）。
5. **先最小闭环，再按需长层**：README 落地路线「不要先做七层」（P6）。

### 2.7 与「世界大模型」宣称的对账

| 维度 | 行业里的「世界大模型」 | 本仓库现状 | 结论 |
|---|---|---|---|
| 学习 | 从视频/交互轨迹学习动力学/表征 | 无参数学习、无数据管线、无训练循环 | ❌ 差距最大 |
| 生成/预测 | 生成未来帧或潜状态；多步 rollout | LLM 出符号补丁，单步 `apply` | ⚠️ 仅一步符号预测 |
| 不确定性 | 分布/集成/概率 | 标量概率 + Platt（可绕过） | ⚠️ 有形式，无闭环 |
| 规划 | 在模型中搜索/rollout | 无 | ❌ |
| 治理/审计 | 通常弱 | 强：哈希链/留出集/沙箱/钩子 | ✅ 真正的差异化 |
| 规模 | GPU 集群、亿级参数 | 纯标准库、CPU、毫秒级 | 不是同一物种 |

**结论**：不要用「大」去对标视频世界模型；用「**可验证、可校准、可交付**」去定义一个它们没有的品类。

---

## 3. 判断：轻量级垂直世界模型能不能做？怎么做？

### 3.1 重新定义：轻量级垂直世界模型（LVWM）

在某个**边界清晰**的垂直域内，一个系统能：
1. 维护该域的**结构化状态**（实体/关系/事实/不确定度/时间）；
2. 对候选动作预测**下一步状态与结果**（带校准概率，可多步）；
3. 在预算/风险/不变量约束下**选择或规划**动作（含「不启动/交给人」）；
4. 用真实观测**计算误差并持续改进**（残差→重训/重校准/规则修订）；
5. 全流程**可审计、可复算、可回滚**（证据链 + 留出集纪律 + 闸门）。

**轻量**的五个含义：① 状态是任务级结构化状态（不是像素/视频）；② 模型是符号规则 + 轻量统计/线性/树模型（CPU、分钟级拟合，可选 numpy/sklearn）；③ 数据是几百—几万条轨迹（不是亿级语料）；④ 部署是单机/私有化、零或极少依赖；⑤ 交付是「域包」而非「预训练大模型」。

### 3.2 第一性原理：价值公式

> **世界模型价值 = 预测准确度 × 校准可信度 × 决策杠杆（动作价值×频率）÷（时延 × 成本 × 风险）**

- 行业不关心模型能不能生成视频，只关心「按你说的做，结果对不对、出了事谁负责、能不能证明」。
- 现有仓库已经把**校准可信度**和**风险治理**的分母/系数做到很高；**预测准确度**（分子第一项）目前接近 0（没有学习）。补上它是最高杠杆的一步。
- 「快」来自**工厂化**：一个可复用的底座 + 领域契约 + 三集合评测 + 自动验收，而不是每个行业重写一遍。

### 3.3 四条技术路线对比与选择

| 路线 | 做法 | 成本/周期 | 对本仓库的适配 | 结论 |
|---|---|---|---|---|
| A. 通用视频/生成世界模型 | 大规模视频预训练、生成未来帧 | 千万—亿美元、GPU 集群 | 无关；本仓库无此基因 | ❌ 不做 |
| B. 大模型 + 工具智能体（LLM agent + RAG） | 让 LLM 直接决策/调用工具 | 低启动、但不可验证、易幻觉、无校准 | 已有 `llm.py` 提议器，但缺选择器/校准/训练 | ⚠️ 只是一块拼图 |
| C. 纯符号专家系统/数字孪生 | 手写规则 + 仿真 | 可解释、贵、难扩展 | 已有 `WorldState/StatePatch` 骨架 | ⚠️ 冷启动可用 |
| **D. 符号-神经混合 + 校准 + 审计（推荐）** | 符号本体/规则做骨架 + 轻量统计动力学做学习 + LLM 做候选提议 + 校准门 + 留出集纪律 + 账本 | 中低、CPU、10 天级域包 | **与现有 L0/L1/L2 完全同构，只缺 learned dynamics/planner/dataset/eval** | ✅ 主路线 |

### 3.4 可行性四问

| 维度 | 判断 | 依据 / 待验证 |
|---|---|---|
| 技术 | **可行** | 已有状态/误差/校准/沙箱/账本；补 `dynamics.py`（规则+逻辑回归+决策表）、`StateStore` 快照、`spec.py` 本体、`planner.py`（深度≤3 的 rollout）、数据集切分与评测。全部可用纯标准库实现；大域可选 numpy/sklearn。 |
| 数据 | **取决于首域** | 垂直决策域通常有工单/订单/设备/风控日志与结果标签；历史轨迹即监督数据。需 1 个设计伙伴 + 数据授权。风险：结果标签延迟、稀疏、选择偏差（只记录实际执行的动作）→ 需影子运行/随机探索。 |
| 经济 | **可行，先轻后重** | MIT 开源核心 + 私有化运行时/域包工厂/认证审计收费；首个 pilot 不需要大销售团队，一个域包做出可复算 ROI 即可复制。 |
| 组织 | **可控** | 现有单提交单作者，需补：独立 verifier 角色、软件工厂（COLLECT/LEAD/BUILD/PROVE）、「人工只做设计/钱/登录/数据/不可逆决定」。当前会话已验证 3 个子代理并行 + 盲测 6/6。 |

### 3.5 结论与三条边界

**结论**：可以创造「极致生产力与效率的轻量级垂直世界模型」，但正确的名字是 **「可验证的垂直世界模型运行时 + 域包工厂」**，不是「更小的世界大模型」。
1. **边界一**：先做 1 个域的 shadow 与留出集验收，再谈多域/平台；没有通过三关之前不立项重模型。
2. **边界二**：不训练通用生成式世界模型、不做视频/像素底座；LLM 只当候选提议器，不当裁决者/概率来源。
3. **边界三**：宣称强度不超过证据——README/对外口径必须由 `tools/measure_baseline.py` 与 `verify_ledger.py` 可复算（P4）。

---

## 4. 目标架构 v5.0：垂直世界模型工厂

### 4.1 总图

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ L7 交付面     CLI `sb` / Python SDK / MCP / HTTP / Cockpit 看板（需要你列）      │
├──────────────────────────────────────────────────────────────────────────────┤
│ L6 工厂层     COLLECT → LEAD → BUILD → PROVE；看板；触发器；夜间模式；晨报       │
├──────────────────────────────────────────────────────────────────────────────┤
│ L5 记忆学习   轨迹库(trajectory) / 失败模式库(imprints→回归测试) / 漂移监测 / refit │
├──────────────────────────────────────────────────────────────────────────────┤
│ L4 评测层     域包基准(选择集/校准集/留出集) / 盲测 / 指标 / shadow / 放权梯度      │
├──────────────────────────────────────────────────────────────────────────────┤
│ L3 规划层     候选生成(规则+LLM) → rollout 搜索(beam≤5, depth≤3, 不变量剪枝) → 风险约束 │
├──────────────────────────────────────────────────────────────────────────────┤
│ L2 动力学层   符号规则 + 轻量统计模型(纯标准库) + LLM 提议 的混合集成 + 残差学习 + 校准   │
├──────────────────────────────────────────────────────────────────────────────┤
│ L1 世界状态层 领域本体 Schema + 时序状态图谱 + 不变量 + StateStore(内容寻址快照)          │
├──────────────────────────────────────────────────────────────────────────────┤
│ L0 治理内核   账本/判据插件三集合/钩子/沙箱/公开窗口/锚定/远程闸门（已存在，保留）        │
└──────────────────────────────────────────────────────────────────────────────┘
```

> 层号 L0–L7 与仓库 README 的「L0–L7 是架构」一致；外部《整体方案 v1.0》的 L0–L7＋L∞ 未入库，命名对齐时以本表为准并另做映射。

### 4.2 各层职责与改动清单

| 层 | 现在有什么 | v5 要做什么 | 改动文件 / 新增文件 |
|---|---|---|---|
| **L0 治理** | 记录/账本/判据/钩子/锚/远程闸门 | 只修 3 处：①`remote.py` Popen UTF-8；②观测记录可绑定状态快照哈希（或新增状态快照记录）；③HITL 看到 `args` 且远程可配置 | `silicon_core/remote.py`、`session.py`、`__init__.py`（观测字段扩展需走 field_audit 与版本化） |
| **L1 状态/契约** | `WorldState/StatePatch` 无 schema | `spec.py`：`DomainSchema`（实体类型/关系类型/事实类型与值域/单位/枚举）、`ActionSpec`（args schema、前置条件、期望效果、成本、风险、可逆性）、不变量检查、`StateStore` 内容寻址快照 | 新增 `silicon_world/spec.py`、`static_store.py`；改 `state.py`（校验钩子）、`engine.py` |
| **L2 动力学/校准** | LLM 出补丁；Platt 手动拟合 | `dynamics.py`：`DynamicsModel` 协议 + `RuleModel` + `LogisticOutcomeModel` + `DecisionListModel` + `HybridModel` + `ResidualModel`；`train.py`：从轨迹拟合、切分、选择/校准/留出；强制已拟合校准器（或显式 `allow_uncalibrated` 并记录）；校准转移预测成功率 | 新增 `silicon_world/dynamics.py`、`train.py`、`dataset.py`；改 `engine.py`、`calibration.py` |
| **L3 规划** | 单步、按自评排序 | `planner.py`：候选（LLM+规则+策略）、`rollout(state, action, h≤3)` 调动力学、不变量/风险/成本约束、`不启动/交给人` 为一等候选、期望效用−风险惩罚 | 新增 `silicon_world/planner.py`；改 `engine.py`（`selection_score` 来自选择集评分器，而非 LLM） |
| **L4 评测** | 15 项自检 + 演示 | `benchmarks/`：合成「工单处置」环境 + 真实轨迹回放；指标（预测误差/MAE、ECE、Brier、top-1 命中、决策 regret、升级率、成本、p50/p95 时延）；一次性 holdout 确认 CLI；盲测题库 | 新增 `silicon_world/eval.py`、`benchmarks/`、`scripts/train_world.py`、`scripts/confirm_holdout.py` |
| **L5 记忆/学习** | 三库内存对象，只写不读 | 持久化（SQLite）；每周期写轨迹（prior_state、action、predicted、observed、error、outcome_kind、model_version）；漂移监测（滚动误差/ECE）；残差触发 refit；失败模式→回归测试 | 改 `memory.py`、`engine.py`（RemoteSession 路径也经服务端写摘要/回执）；新增 `silicon_world/trajectory.py` |
| **L6 工厂** | 无 | COLLECT/LEAD/BUILD/PROVE 角色、看板、触发器、错误两次升级（设计>检查>Skill>人工）、夜间模式、晨报 | `docs/factory/BOOTSTRAP.md`（已写）；后续接入 DSH Agent Teams/CI |
| **L7 交付** | 脚本直跑 | `sb` CLI（init-domain / ingest / fit / calibrate / eval / confirm / shadow / run / refit / audit）、SDK、MCP、HTTP、看板 | 新增 `silicon_cli/`（或 `sb.py`）；接口见 4.8 |

### 4.3 领域包（Domain Pack）规范

一个域包 = 版本化 + 可签名 + 可复算的目录（建议 `packs/<domain>/`）：

```
packs/<domain>/
  pack.json                 # 名称/版本/负责人/依赖/风险等级/合规标签
  ontology.json             # 实体类型、关系类型、事实键（类型/值域/单位/枚举）、不变量
  actions.json              # 动作契约：名称、args schema、前置条件、符号效果、成本模型、风险/可逆性
  adapters/
    observe.py              # 只读：真实数据 → WorldState（SQL/CSV/API/传感器）
    execute.py              # 经 L0 沙箱/GovernedExecutor 执行真实动作 → observed_patch
    simulator.py            # 可选：历史回放/领域仿真器（离线基准）
  datasets/
    trajectories.jsonl      # 脱敏轨迹：(state_hash, action, next_state_hash, outcome, cost, ts)
    splits.json             # selection / calibration / holdout 的内容哈希与边界（holdout 封存）
  evals/
    selection.json          # 选择集（可迭代）
    calibration.json        # 校准集
    holdout.json            # 留出集（一次性确认，运行时由运维方/独立方持有）
    cases.json              # 历史决策盲测题（隐藏答案）
  model/
    rules.json              # 符号规则（冷启动）
    dynamics.json           # 训练好的轻量模型参数 + 特征映射
    calibrator.json         # Platt 参数 + 校准报告
    model_card.md           # 数据范围、切分、指标、已知边界、版本
  reports/
    baseline.json           # 接入日基线（北极星起算）
    fit_report.json         # selection/calibration 指标
    holdout_report.json     # 一次性确认结果（通过/终止）
    shadow_report.json      # 影子运行 vs 现状对照
```

**规则**：
- 一个域包只服务一个决策闭环；跨域复用底座与协议，不共享留出集。
- holdout 只在 `confirm` 时被运维方脚本读取一次；agent 日常不可见（与 `CASES.json` 同纪律）。
- 域包变更 = 新版本 + 新签名；破坏性变更走公开窗口（复用 L0）。
- `ontology.json` / `actions.json` 是单源：schema 校验、提示词、误差计算、不变量都从它派生（P1 机制承重）。

### 4.4 学习型动力学设计（`dynamics.py`）

**统一协议**：

```python
class DynamicsModel(Protocol):
    def predict(self, state: WorldState, action: dict) -> PatchPrediction: ...
    # PatchPrediction: expected_patch: StatePatch, success_prob: float, confidence: float, rationale: str

class WorldModelEngine:   # 扩展
    def __init__(..., dynamics: DynamicsModel | None = None,
                 schema: DomainSchema | None = None): ...
```

**四类模型（按上线顺序）**：
1. **规则模型（冷启动，0 数据也能跑）**：从 `actions.json` 的符号效果 + 专家规则生成 `StatePatch`；确定性、可解释；作为先验。
2. **轻量统计模型（纯标准库，主菜）**：
   - 文本/枚举事实 → 哈希特征（`fact:key=value`、`action:name`、`entity:kind`…）；
   - 结果概率：逐动作 logistic regression（稀疏特征、L2、SGD；与 `calibration.py` 同风格）；
   - 效果预测：对 schema 中每个事实键做「是否改变/改成什么」的分类（决策表/受限值域），数值项用条件均值 + 残差；
   - 实体/关系：存在性/属性分类；
   - 校准：在 calibration 集上对 `success_prob` 再做 Platt（与现有校准器共用）；输出 ECE/Brier。
   - 纯 Python 在几千条轨迹上训练秒级—分钟级；万级可接受；更大规模可选 `numpy`/`scikit-learn` 扩展（`silicon_world[ml]`），导出仍是 JSON。
3. **混合/残差模型**：规则给 baseline patch，统计模型只学「规则在哪会错」的残差（`Δ` 与失败概率）；两者不一致时给低置信度并升级「需要你」。
4. **LLM 提议器**（现有）：只做候选动作/开放世界状态抽取/新字段提议；**其 `selection_score` 不再参与排序**，输出需过 schema 校验（扩展 prompt 覆盖 entities/relations/uncertainties，见 E4）。

**训练数据（`dataset.py`）**：从账本观测记录 + `StateStore` 快照重建 `(prior_state, action, observed_patch/outcome, error, outcome_kind)`；按时间/实体切分，防泄漏；只从 selection/calibration 训练，holdout 仅一次确认；`abstained/gate_blocked` 不计入预测准确率（修正误差语义，见 4.9）。

**持续学习（L5）**：每次观测写轨迹；滚动窗口误差/ECE 超阈值或累计 N 条 → 夜间 refit（新版本）；先 shadow 对比旧版；通过后新会话钉住新版本（P3）；失败模式 → 回归测试/选择集反例。

### 4.5 训练/校准/留出集/发布流水线（复用现有三集合纪律）

```
ingest（脱敏 + 轨迹入库）
  → baseline（测现状：北极星起点 / 人类或旧策略的误差、成本、时延）
  → fit on selection（多模型/超参比较，写候选比较记录）
  → calibrate on calibration（Platt + ECE/Brier）
  → eval on selection（复核；不碰 holdout）
  → confirm on holdout（一次性；通过→签名发布；失败→本轮终止，换 holdout 开新轮）
  → shadow（真实运行只读预测，无副作用）
  → 放权阶梯（建议→人审→可逆自动→扩大；不可逆永远人审）
  → 运行 + refit + drift 监控
```

**验收物**：`holdout_report.json`（含 n、error、ECE、Brier、top-1、成本、时延、环境指纹）、签名产物、`model_card.md`、盲测 5+ 题结果。

### 4.6 规划与放权（`planner.py` + 自治阶梯）

- **候选生成**：规则模板 + 训练策略 + LLM 提议（`ModelBackend`）；全部过 `schema.validate_patch`。
- **rollout**：`depth ≤ 3`、`beam ≤ 5`；每步用动力学预测 `patch`，不变量失败即剪枝；输出期望效用、风险（下置信界/CVaR 近似）、成本。
- **决策**：`score = E[utility] − λ·risk − μ·cost`；`不启动` 与 `交给人` 是一等候选；置信度低于阈值或触及不可逆清单 → 升级「需要你」。
- **记账**：每个候选的预测、得分、淘汰理由写入候选比较记录（现有），且 `判定器哈希` 绑定真正的评分器版本（不是 LLM 自评）。
- **自治阶梯**（对应图解的「需要你」）：
  - L0 只读建议（人不采纳也可）
  - L1 建议 + 人审执行（默认）
  - L2 可逆、低风险、可回滚动作自动执行（需盲测 5/5 + 连续 N 天 shadow 达标 + 留出集通过）
  - L3 扩大范围（换新题重考）
  - **永久排除自动**：付款、永久删除、对外发送/发布、权限/登录、数据授权、不可逆动作。

### 4.7 评测与基准

- **预测**：`compute_prediction_error`、MAE、按事实键误差、top-1 patch 完全匹配率。
- **校准**：ECE、Brier、可靠性曲线（用 `calibration.py` 现有实现，扩到 n≥100 真实样本）。
- **决策**：top-1 命中、regret vs 历史实际/专家标注、升级精确率/召回率、任务成功率。
- **工程**：p50/p95 时延、每步 token/美元成本、治理开销占比、人工介入率、回滚率（目标 ≤0.5%，对标图解）、「未检查」计数。
- **基准套件**（`benchmarks/`）：
  1. `workspace/`：现有 `world_demo` 环境的强化版（合成、确定、含扰动、100+ 轨迹）；
  2. `ticket-triage/`：合成「电商售后工单处置」环境（可逆动作多、规则可验证、含噪声与冲突），用于 E1/E2/E4；
  3. `real-pilot/`：设计伙伴脱敏轨迹（商业机密，不入公开库，只发布报告）。
- 所有指标由 `tools/measure_baseline.py` 或 `benchmarks/run.py` 自动产生，写 `metrics.json`；缺测记 `UNMEASURED`。

### 4.8 关键接口草案（伪代码）

```python
# silicon_world/spec.py
@dataclass(frozen=True)
class FactSpec:
    key: str; type: str            # "enum" | "number" | "bool" | "string"
    values: tuple = (); unit: str = ""; min: float | None = None; max: float | None = None
@dataclass(frozen=True)
class ActionSpec:
    name: str; args_schema: dict; preconditions: tuple = ()
    effects: tuple = ()            # 符号效果声明（供规则模型）
    risk: str = "可逆"; cost: float = 0.0; reversible: bool = True
@dataclass(frozen=True)
class DomainSchema:
    name: str; version: str
    facts: dict[str, FactSpec]; entity_kinds: tuple; relation_types: tuple
    actions: dict[str, ActionSpec]; invariants: tuple   # 可调用/声明式
    def validate_patch(self, state, patch) -> list[str]: ...
    def validate_state(self, state) -> list[str]: ...

# silicon_world/dynamics.py
class RuleModel:      def predict(self, state, action) -> PatchPrediction
class LogisticModel:  def fit(self, rows, labels); def predict(self, state, action) -> PatchPrediction
class HybridModel:    # rule prior + residual; 置信度 = 校准后概率 × 一致度
class DynamicsTrainer: def fit(self, dataset, schema) -> DynamicsModel
```

### 4.9 与现有代码的衔接（P0 修复清单，先改这些）

1. **Windows/编码**：`world_demo.py:163-170`、`tests/test_world.py:463`、`tests/test_core.py:1253/1259/1699`、`silicon_core/remote.py:352` 的 `Popen/subprocess.run` 增加 `encoding="utf-8", errors="replace"`；汇总打印改 ASCII 安全或入口 `sys.stdout.reconfigure(errors="replace")`；CI 加 `windows-latest` 与 3.13。
2. **校准强制化**：`WorldModelEngine.__init__` 若未传已拟合校准器且未显式 `allow_uncalibrated=True` → 抛 `CoreError`；把 `calibrator_hash` 写入每周期 manifest/观测扩展字段。
3. **择优去自报化**：`engine._record_comparisons` 前用 `selection scorer`（由 `DomainSchema` + 校准动力学 + 成本/风险计算）对候选打分；LLM 的 `selection_score` 只作参考字段并记录来源；`_parse_proposal_json` 对 NaN/越界钳制或拒收。
4. **误差语义**：`outcome_kind ∈ {executed, abstained, gate_blocked, exec_failed}`；`abstained` 不再把 `pred_for_error` 换成 `prior_state`；统计准确率排除 abstained/gate_blocked；`prior_state_hash` 校验等于上一条观测的 observed 哈希（轨迹连续性）。
5. **远程路径记忆/HITL**：`RemoteSession` 通过服务端记录把摘要/印记落库；`hooks_from_spec` 支持 HITL 审批回调（可选超时）；`clean_action` 加入 `args` 供闸门审阅（派生字段仍禁止）。
6. **状态存证**：新增 `StateStore`（内容寻址 SQLite/JSONL）；每周期 put prior/predicted/observed；`verify_ledger.py` 可按账本重算 `prediction_error` 并验轨迹连续。
7. **工具风险双轨**：引擎构造时校验 `ToolSpec.decl` 与 `ToolRegistry` 声明一致（名称+风险）；未声明工具不放行；实际沙箱档位写入观测/周期记录。
8. **文档**：README 7 处旧数字、CONTRIBUTING 6→8 步、`verify_ledger.py --help`；红队记录标注"无原始产物可复跑"。
9. **公开窗口时间**：`PublicWindow` / `propose_change` 不得以提案方自填的 `proposed_at` 作为开启时刻；开启时刻取受信任时钟/服务端到达时点，`now` 只允许服务端/运维方给出（或对偏移设上限）；补探针「回填时间不能缩短窗口」。
10. **预算与成本**：`clean_action` 不携带 `cost`；`step_once`/远端 `step` 的 cost 由服务端从工具/域包成本模型派生并校验 `>=0` 且有限；与 `action.cost` 不一致即拒；构造期拒绝负成本；补探针。
11. **SQLite 索引列校验**：`verify()` 将 `eval_set_id/eval_set_role/change_hash/action_rec_hash` 与 payload 逐项比对；`verify_ledger.py` 同步；补测试「篡改索引列后 verify 失败、额度不重置」。
12. **`may_stop` 语义**：`run_loop` 以 `may_stop` 为「是否允许停止」的闸门，False / fail-closed 应继续或交人，不得结束循环；补 `max_turns>1` 的测试。
13. **终止封存**：`_POST_TERM_FORBIDDEN` 加入 `反对`/`窗口`；`PublicWindow` 与远端窗口操作检查终止态；补测试。
14. **TCP 会话共享**：`_TCPServer` 进程内共享单一 `_Server`（或强制 `ledger_db` 持久化 + 写锁）；锚文件单写者；补重连/多连接测试。
15. **判据与签名语义**：`DataCriterion.from_artifact` 重算 `set_id/content_key`、校验角色槽位与三集合不相交；`Session.anchor_log` 进入 `_FROZEN`；评分函数接入 `step_once`（或把「评分不在裁决链」写进威胁模型并明确 `score` 的来源与校验）；`carry_over` 真正接线或删除并在宪章标注。

---

## 5. 垂直行业落地方法论：域包工厂 SOP

### 5.1 七步 SOP（T0–T7，目标 ≤10 个工作日）

| 步 | 名称 | 产出 | 验收证据 | 目标天数 |
|---|---|---|---|---|
| T0 | 选域 | 决策闭环一句话、动作清单、错误代价、数据源 | 打分矩阵 ≥阈值；设计伙伴确认 | 1 |
| T1 | 本体建模 | `ontology.json` / `actions.json` / 不变量 | 领域专家审阅；schema 校验通过；20 条历史案例可被状态化 | 2 |
| T2 | 数据接入 | 脱敏轨迹 + 三集合切分 | 轨迹 n≥200；holdout 封存哈希；无泄漏检查 | 2 |
| T3 | 测基线 | 现状（人类/旧策略）误差、成本、时延、成功率 | `baseline.json`；北极星起算日 `intake_date` | 1 |
| T4 | 拟合 | 规则 + 轻量模型 + 校准 | selection/cal 指标；模型卡；候选比较记录 | 2 |
| T5 | 一次性确认 | holdout 报告（通过/终止） | `holdout_report.json` 通过 → 签名发布；失败则记录原因重来 | 1 |
| T6 | 影子运行 | shadow 预测 vs 现实（无副作用） | ≥N 天/≥M 条；误差/ECE/覆盖率达标 | 1+（持续） |
| T7 | 有限放权 | 仅可逆低风险动作自动；其余人审 | 盲测 5/5 + shadow 达标 + 留出通过 + 人签字 | 0.5 |

> 注：T6 的日历时长取决于反馈周期（可以是数小时到数天）；「10 个工作日」指交付**首个通过留出集验收的域包**（T0–T5）。T6/T7 是上线后的持续流程。

### 5.2 首域选择矩阵（初始判断，待真实数据校准）

评分 1–5；权重：决策频次 15%、结果反馈速度 20%、状态结构化 15%、动作可逆/边界 15%、支付意愿 15%、集成难度（低=高）10%、数据可得性 10%。

| 候选域 | 频次 | 反馈 | 结构化 | 可逆 | 付费 | 集成 | 数据 | 加权分 | 判断 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1. 电商售后/客服工单处置（退款/补发/转人工/路由） | 5 | 5 | 4 | 4 | 3 | 4 | 4 | **4.30** | **推荐楔子**：高频低风险、反馈快、易影子运行 |
| 2. 金融信贷/反欺诈审批 | 5 | 4 | 5 | 2 | 5 | 2 | 4 | 4.10 | 治理护城河最匹配，但销售/合规周期长，适合第二阶段 |
| 3. 供应链异常/库存补货 | 4 | 3 | 5 | 3 | 4 | 3 | 4 | 3.70 | 价值高、结构化好，反馈慢 |
| 4. 工业设备运维/现场服务派单 | 4 | 3 | 5 | 3 | 5 | 3 | 4 | 3.75 | 高价值，需传感器/工单数据；第二候选 |
| 5. 物流/路径调度 | 5 | 4 | 5 | 3 | 4 | 3 | 4 | 3.95 | 数据要求高、可逆性一般 |
| 6. 能源微网/调度 | 5 | 5 | 5 | 1 | 5 | 2 | 2 | 3.60 | 安全关键、不可逆动作多 → 只能建议模式 |
| 7. 医疗临床路径/随访 | 4 | 3 | 4 | 2 | 5 | 2 | 2 | 3.20 | 合规与责任重，不适合首域 |
| 8. 内容/增长实验 | 5 | 5 | 3 | 5 | 2 | 5 | 5 | 4.25 | 易做但付费低、护城河浅；可做公开基准 |

**推荐**：首域 = **候选 1（电商售后/工单处置）** 或 **用户手里已有 ≥1000 条「决策+结果」日志的域**（数据可得性优先于表格分数）；第二域 = 供应链/工业运维/金融风控三选一（按设计伙伴与合规准备度）。

### 5.3 三个候选域的快评

- **电商售后/工单处置**：状态=（订单、商品、用户等级、物流、工单历史、政策）；动作=（退款/补发/换货/拒绝/升级人工/路由）；结果=受理/拒付/重复工单/时效；动作多为可逆/低风险，适合自动放权；数据在客服系统/OMS；反馈小时—天级。**风险**：规则随平台政策变化 → 需域包版本化与漂移监控。
- **工业设备运维/现场服务派单**：状态=（设备型号、遥测、告警、备件、工单、SLA）；动作=（派单/换件/巡检/停机/升级）；价值高、数据结构化强；反馈天—周级，部分动作不可逆（停机）。**要求**：与设备/工单系统集成；先只读 shadow 再放权。
- **金融信贷/反欺诈审批**：状态=（申请、征信、行为、设备、交易）；动作=（通过/拒绝/转人工/额度/复核）；可审计/校准是刚需 → 本仓库治理骨架最匹配；动作不可逆（拒贷/授信）且合规审查重，适合作为「高价值第二阶段」与付费主力。

### 5.4 推荐与待确认（需要人拍板）

1. **首域选哪个**：取决于你手上有什么数据授权与设计伙伴；本规划默认候选 1。
2. **判错代价与阈值**：哪些错可接受（例如误拒付率上限、升级人工率上限）、哪些红线不可碰。
3. **放权边界**：可逆低风险动作清单；不可逆清单（付款/删除/对外/权限/登录）。
4. **本体关键定义**：什么算同一实体/事件/工单；哪些字段必须脱敏。
5. **对外口径**：README/宣传/报价由人确认（见 `evals/README.md` 授权卡）。

### 5.5 商业模式与开源策略

| 收入线 | 内容 | 说明 |
|---|---|---|
| 开源核心（MIT，保持） | L0/L1/L2 + 基准 + 协议 | 建立标准与信任；`verify_ledger` 可被第三方使用 |
| 企业运行时订阅 | 私有化部署、SSO/RBAC、多租户、审计导出、锚托管、SLA | 金融/医疗/工业等强合规客户 |
| 域包工厂服务 | 10 天诊断→域包 v0→shadow→上线；按项目/年费 | 首单打磨 SOP，后续靠模板复制 |
| 认证与审计 | 第三方复算/「可验证世界模型」认证报告、公开基准 | 网络效应：越多人用同一协议，证据越值钱 |
| 域包市场 | 行业模板/本体/评测集分成 | 后期 |

**护城河**（对应图解「GitHub 上唯一抄不走的个人资产」）：不是模型权重，而是**领域本体 + 校准/失败数据 + 留出集纪律 + 证据账本 + 失败模式库 + 认证标准**。模型会换代，这些资产不会作废（对应「长期有效」）。

---

## 6. 目标、基线与放权（项目治理落地）

### 6.1 北极星与子系统红线

- **北极星**：`domain_pack_time_to_holdout_days` ≤ 10 天（首个域包从数据接入到一次性通过留出集验收）。
- **子系统红线**：见 `policy/GOALS.json`（S1–S10）与 `docs/skills/project-goals.md`。
- 规则：UNMEASURED ≠ PASS；`goals-check` 判决为唯一口径；改目标须人拍板。

### 6.2 当前基线

见 §2.3 与 `policy/metrics.json`（实测 2027-01-03，HEAD `131af4d`）。整体 **NEEDS_WORK**：2 条 FAIL（ECE、README 漂移）、3 条 UNMEASURED（北极星、真实基准误差、治理开销）。

### 6.3 /design-principles：6 条原则（已过 `principles-check` PASS）

| # | 原则 | 一句话 | 证据 |
|---|---|---|---|
| P1 | 机制承重，条款轻装 | 能用构造器/测试/构建检查表达的约束不写文档 | EV-2026-1228-01/02 |
| P2 | 可数事实承重，资格事实不承重 | 闸门只认可复算事实；独立复核只是增强项 | EV-2026-1228-03/02 |
| P3 | 身份靠链，能力可演进 | 判据是版本化插件；改判据不改身份 | EV-2026-1228-04/12 |
| P4 | 证据不足就收缩声称 | 声称不超过证据；天花板写进威胁模型与回归测试 | EV-2026-1228-05/11/13 |
| P5 | 越界即换边界 | 同一模式两轮修不掉就换结构边界 | EV-2026-1228-06/11 |
| P6 | 先最小闭环，再按需长层 | 先跑通一条闭环，再长层 | EV-2026-1228-07/10/08 |

> 完整文件：`policy/PRINCIPLES.md`；证据映射：`policy/evidence-registry.md`。仲裁顺序：P2 > P4 > P5 > P1 > P3 > P6；最低底线：付款/永久删除/对外发布/权限/登录永远人拍板。

### 6.4 /empirical-research：三关 + E1–E6 + 盲测

- **三关**：合原则 → 拉动指标 → 最小实测（模板与记录见 `docs/skills/empirical-research.md`）。
- **实验队列**：E1 学习动力学是否值得自研；E2 候选选择去自报化；E3 治理开销；E4 全量 StatePatch 预测；E5 残差驱动持续学习；E6 原则盲测回归。
- **盲测放权**：6 道真实历史拍板题，干净上下文只给原则与目标 → **6/6 全对 → `AUTHORIZED`**（仅覆盖所考决策类；见 `evals/README.md`）。这是「放权」的证据，不是能力评估的终点。
- **关键提案的三关预审**：

| 提案 | 关1 合原则 | 关2 拉动指标 | 关3 最小实测 | 结论 |
|---|---|---|---|---|
| 自研轻量统计动力学（`dynamics.py`） | P6 先闭环 + P4 证据说话 | S9 预测误差 ≤0.05、北极星 ≤10 天 | E1：混合 vs LLM-only 误差降幅 ≥40% 才继续 | 待 E1 通过后立项 |
| 领域契约 `spec.py` + StateStore | P1 机制承重（schema 单源派生） | S9、S1/S2 不退化 | T1 20 条案例状态化 + 校验通过 | 立即做（Phase 1） |
| 候选选择去自报化 | P4 + P2（确定性评分器） | S9、决策 top-1、抗注入 | E2：30 场景 top-1 提升 ≥15pp | Phase 1 最小实测 |
| 软件工厂（多智能体角色） | P6 + 图解方法论 | 北极星：域包周期 | 首个试点循环（Windows 编码修复/README/去自报化） | Phase 3 起用 |
| 重模型/视频世界模型 | 违反「轻量」「不做清单」 | 不拉动北极星 | 无 | 不做 |

### 6.5 软件工厂（对应图解五页，详见 `docs/factory/BOOTSTRAP.md`）

- **角色**：COLLECT（只读分类）/ LEAD（拆任务不写码）/ BUILD（隔离实现，多种尝试）/ PROVE（独立、不写业务码、尝试弄坏、带证据；写码者不能自证）。
- **看板**：计划中/构建中/验证中/需要你/已合并；「需要你」只用于设计、钱、登录、数据、不可逆事项；无证据不合并。
- **错误两次**：设计（不可能发生）> 检查（能失败/指修复）> Skill（提醒）> 人工审核（最后）。先阻止→再清理→再验证→再扩展。
- **触发器**：仅两次无问题循环后启用；一个触发器起步；夜班：一缺陷一 PR、不登录不付款、失败 3 次停、产出未合并带证据 PR；晨报四件事。
- **本仓库映射**：`policy/` 三件套 + `tools/measure_baseline.py` + `evals/` 盲测 + `probe.py`/`tests/` 作为 PROVE 的证据源；`docs/research/` 作为 COLLECT/LEAD 的记录。

---

## 7. 路线图（Phase 0–4，约 32 周）

| 阶段 | 周 | 目标 | 关键交付 | 验收证据（Gate） | Kill / 回退条件 |
|---|---|---|---|---|---|
| **P0 可信基线** | W1–W2 | 让「开箱即用 + 规则级缺陷清零 + 文档一致 + 基线可测」成立 | Windows 编码修复；CI 矩阵（ubuntu+windows × 3.11/3.13）；**L0 六处 P0 缺陷修复 + 新探针**；世界模型 4 个 P0（校准强制/去自报化/误差语义/闸门 args）；README/CONTRIBUTING 对齐；`tools/measure_baseline.py` 已就绪 | 默认 Windows 控制台 8 条命令 exit 0；新探针覆盖窗口回填/负成本/SQLite 索引列/`may_stop`/终止后写入/TCP 重连全部拦住；`readme_stale_claim_occurrences=0`；probe 增至 ≥24 条全拦住；`metrics.json` 更新 | 任何安全断言退化 → 回滚该改动 |
| **P1 契约与基准** | W3–W6 | 把「域」装进可验证的容器 | `spec.py`（本体/动作/不变量）；`StateStore` + 快照入账；`dataset.py`；`benchmarks/ticket-triage`；E1/E2/E4 最小实测 | E1/E2 报告出数字；holdout 封存哈希；`spec` 校验 20 案例；`tests` 增至覆盖新模块 | 若 E1 混合模型误差下降 <10% → 不立项自研动力学，改 LLM+规则 |
| **P2 学习动力学** | W7–W12 | 从「外壳」变成「可学习的世界模型」 | `dynamics.py`（规则+逻辑回归+决策表+混合）；`train.py`；强制校准器；选择器去自报化；planner（depth≤3/beam≤5）；残差 refit；first reference pack shadow | 参考域 holdout 一次通过（或记录失败）；S9 ≤0.05；S10 ≤10%；shadow 误差/ECE/覆盖率达标 | 校准 ECE 不降/误差不降 → 停上线，回 E1；出现奖励「不行动」→ 修误差语义后再跑 |
| **P3 工厂与 Pilot** | W13–W20 | 用软件工厂交付首个真实设计伙伴 pilot | 工厂角色/看板/触发器落地；真实域包 v0（脱敏轨迹）；shadow ≥2 周；有限放权（仅可逆低风险）；证据包 | 北极星 ≤10 工作日达成（首个）；盲测 5/5；pilot 指标 vs 基线（误差/成本/时延/人工介入）有可复算改善；回滚演练 | 无设计伙伴/数据 → 继续用合成基准 + 开源社区域包，不虚假宣称 pilot |
| **P4 复制与商业** | W21–W32 | 第二个域 + 公开基准 + 商业闭环 | 第二域包（供应链/工业/金融选一）；公开基准 v1；认证/审计服务；企业运行时订阅；文档/社区 | 第二域 holdout 通过；公开基准被外部复现；首批付费/LOI；`goals-check` PASS | 第二域失败 → 回看是否本体/数据不匹配，不盲目加层 |

**里程碑数字**：W2 README/Windows 全绿；W6 E1/E2 数字；W12 首个参考域 holdout + shadow；W20 首个真实 pilot 限权放行；W32 第二域 + 公开基准。

---

## 8. 风险登记册（逆向思考 + 二阶效应）

| # | 失败模式（先问怎样会失败） | 早期信号 | 预防屏障（对应原则） |
|---|---|---|---|
| R1 | 继续沉迷 L0 红队/加守卫，不碰真实域（沉没成本 + 研究漂移） | 连续 2 周 >50% 提交改守卫；北极星无进展 | 北极星与阶段 gate（P6）；每阶段 kill 条件；软件工厂「需要你」只留真分叉 |
| R2 | 没有真实数据/设计伙伴 → 域包停留在玩具 | 第 4 周仍无数据授权；只有合成环境 | 双轨：合成基准保底 + 同步签约 1 个 design partner；数据可得性优先选域 |
| R3 | 「世界模型」过度宣称 → 一旦被外部验证打脸 | README 数字与实测不一致（已发生 7 处）；红队无原始产物 | P4 收缩声称；verifier 角色；`measure_baseline.py` 生成数字；对外口径人审 |
| R4 | 评测/留出集污染或 Goodhart | holdout 被多次读取；同一批题反复调参 | 现有三集合纪律 + 计数上限 + 独立持有 holdout + 换题重考（E6） |
| R5 | LLM 成本/时延/上游变更/提示注入 | 单步成本超预算；延迟 > 阈值；异常 JSON 增多 | 离线确定性路径保底；LLM 只做提议；去自报化；schema 校验；缓存与重试/限流 |
| R6 | 误放权导致不可逆损失 | 高风险动作自动执行；HITL 被绕过（远程路径已存在） | 不可逆永远人审；先 shadow；放权阶梯；远程 HITL；回滚演练；P0 修 `args` 可见 |
| R7 | 治理开销 > 收益 → 用户不用 | 每步验签/锚定占比 >25%；p95 延迟高 | E3 插桩；批量锚定/会话级验签缓存（不降安全断言）；轻量档位（仍保留 fail-closed） |
| R8 | 领域本体/漂移导致模型过时 | 滚动误差/ECE 上升；规则变更后表现骤降 | 版本化域包；漂移监测；定时 refit + shadow；回滚到上一模型 |
| R9 | 过度工程/七层全建，永远不交付 | 没有 end-to-end holdout；只有框架代码 | P6 最小闭环；每阶段只加闭环需要的层；不做清单 |
| R10 | 单点维护者/知识不落盘 | 只有 1 个提交、1 位作者；决策无记录 | 原则/目标/证据台账入库；软件工厂；文档即交接；开源社区 |
| R11 | 安全/合规事件（PII、越权、数据外泄） | 轨迹含 PII；沙箱网络未封；权限过大 | 脱敏管线；默认子进程沙箱 + 生产 Docker 1 档；最小权限；审计导出 |
| R12 | 竞品/大模型厂商吞掉表层功能 | 对方免费提供类似「决策闭环」 | 护城河在证据/认证/域包/数据飞轮与合规信任，而非模型本身 |

### 二阶效应（做之前先想「然后呢」）

- **学动力学** → LLM 变得更可替换 → 护城河从「模型」移到「数据 + 评测 + 证据」→ 这是好事，但要求开放标准与第三方可验证。
- **自动放权** → 责任与合规风险上升 → 必须 shadow、限权、不可逆人审、保险与合同边界先到位。
- **开源域包** → 竞品复制 → 差异化在域包工厂速度、认证、持续校准数据与失败模式库。
- **留出集认证** → 可能 Goodhart → 定期换题、第三方持有、公开基准与私有 holdout 分离。
- **治理下沉** → 采用门槛↑ → 开销红线 S10 与轻量档位必须同步。

---

## 9. 十种思考方法在本规划中的应用（对应图解）

| 方法 | 本项目的一行结论 / 动作 |
|---|---|
| 1. 第一性原理 | 世界模型对垂直行业的价值 = 预测准确度 × 校准可信度 × 决策杠杆 ÷（时延×成本×风险）；先补「学习」分子，不抄视频大模型。 |
| 2. 逆向思考 | 先问怎样失败：R1–R12；每条设预防屏障与 kill 条件（先假设失败已发生，再倒推）。 |
| 3. 二阶思考 | 学动力学→LLM 商品化→护城河移到证据/数据；自动放权→责任风险→shadow+HITL；治理重→采用率降→开销红线。 |
| 4. 奥卡姆/汉隆剃刀 | 先用最简模型（规则+逻辑回归）达标就不上重型 ML；LLM 异常先按解析失败/能力不足处理（fail-closed），不臆测恶意。 |
| 5. 贝叶斯更新 | 先验「这是世界模型」证据不足 → 后验更新为「治理+符号运行时」；每轮实测/红队修正信念；概率不跳 0/100%。 |
| 6. 审视认知偏差 | 确认偏差（只看通过项）→ 看 FAIL/UNMEASURED；沉没成本（继续磨 L0）→ 阶段 gate；达克效应（世界大模型宣称）→ 基线对账；框架效应（选项措辞）→ 盲测。 |
| 7. 推理阶梯 | 事实（138/15/18、无动力学、selection 自报、abstain 误差 0）→ 解释/假设 → 结论（需补学习闭环与去自报化）→ 行动（P0/P1）→ 复核。 |
| 8. 思想实验 | 若 LLM 免费且无限强：护城河=证据/校准/域本体（仍成立）；若拿掉 L0：失去可审计与校准门（不能拿掉）；若只做合成基准：过不了真实域（必须 pilot）。 |
| 9. 系统思考 | 数据飞轮（观测→残差→refit→更准→更多授权→更多观测）与平衡环（治理开销↑→采用↓；信任↑→授权↑；延迟反馈→漂移）；用域包周期与漂移监测当仪表。 |
| 10. 认知谦逊 | 本规划是「地图不是领域」；每阶段以实测 gate 决定继续/停止；不宣称已做成世界模型；不承诺超出威胁模型的安全。 |

---

## 10. 立即行动清单

**今天 / 本周（Phase 0，W1）**
1. 人拍板：首域（默认候选 1 电商售后/工单，或你手上已有 ≥1000 条「决策+结果」日志的域）、数据授权、判错代价与阈值、不可逆清单。
2. 修 P0 正确性（每项配一条能失败的回归测试）：① Windows 可移植性（`remote.py:352` Popen 加 `encoding="utf-8"`、各 `subprocess.run` 加编码、汇总打印 ASCII 安全、CI 加 `windows-latest` + 3.13）；② L0 六处（窗口时间回填、预算负成本、SQLite 索引列、`may_stop` 反转、终止后可写窗口/反对、TCP 会话共享）；③ 世界模型（校准强制化、择优去自报化、`不启动`误差语义、闸门 `args`、`DataCriterion` 语义校验）。
3. 对齐 README（7 处旧数字→138/18）与 CONTRIBUTING（6→8 步）；`verify_ledger.py --help` 或文档注明；风险报告补记「红队无原始产物」与 L0 新发现。
4. 锁定基线：`python tools/measure_baseline.py` → 提交 `policy/metrics.json`；跑 `covenant.py` 三个检查留档原始输出。
5. 按 `docs/factory/BOOTSTRAP.md` 启动 COLLECT/LEAD/BUILD/PROVE 第一个循环（建议缺陷：Windows 编码 或 README 对齐）。

**两周内（Phase 1 起步）**
6. 写 `silicon_world/spec.py` v0 + 20 条历史案例状态化；加 `StateStore` 快照与 `verify_ledger` 复算。
7. 建 `benchmarks/ticket-triage` 合成基准（100 轨迹）+ 数据集切分；跑 E1（混合 vs LLM-only）与 E2（去自报化）最小实测，写 `docs/research/experiments/E1.md`、`E2.md`。
8. 强制校准器（未拟合即抛错，除非显式 `allow_uncalibrated`）；修「不启动」误差语义；`clean_action` 带 `args` 给闸门。
9. 做一次「三关」记录并交人拍板：是否按 E1 结果立项 `dynamics.py`。

**30/60/90 天检查点**
- 30 天：Phase 0 绿灯 + spec/基准/首个参考域包骨架 + E1/E2 有数字。
- 60 天：学习动力学接入、选择器去自报化、shadow 运行、holdout 一次确认。
- 90 天：真实 pilot shadow + 有限放权 + 北极星 ≤10 工作日实测 + 公开基准/商业验证。

---

## 11. 不做清单（防蔓延）

1. 不训练通用大模型、视频世界模型或基础模型；不做 GPU 集群依赖。
2. 不在没有真实域数据与 design partner 前重投商业化/多行业扩张。
3. 不先建齐七层/多智能体平台/大而全 CLI；只建闭环当前需要的层。
4. 不让 LLM 自报概率或自报 `selection_score` 进入裁决/排序；不把 prompt 当安全闸门。
5. 不把留出集用于候选比较、调参或迭代；不让免疫印记/反例污染留出集。
6. 不对不可逆/付款/删除/对外发布/权限/登录动作自动放权（任何原则不豁免）。
7. 不把「未检查」「未测」说成通过；不写超出证据的对外宣称/数字。
8. 不在没有实测前把「世界模型」当卖点；不用「大」对标视频世界模型。
9. 不绕过人审修改 `CHARTER.md`、`policy/PRINCIPLES.md` 或对外口径。

---

## 附录 A · 证据台账（关键结论 → 证据）

| 结论 | 证据 |
|---|---|
| 自检 138+15、探针 18/18、构建检查全过、演示 2/2 | `policy/metrics.json`；`docs/research/03-verify.md` 第 2 节 |
| 默认 Windows GBK 下 5/8 脚本 exit 1；`-X utf8` 下 `remote.py` 管道编码导致 3 项失败 | `docs/research/03-verify.md` 第 2、5 节；`silicon_core/remote.py:352` |
| README 旧数字 7 处 | `docs/research/03-verify.md` 第 4 节；`policy/metrics.json` |
| 非学习型世界模型、误差不回灌 | `docs/research/02-world.md` 第 0、8、9 节；`engine.py:300-321`；`llm.py:44-57` |
| 择优自报 `selection_score` | `llm.py:135-148`；`engine.py:202-208`；`docs/research/02-world.md` F2 |
| 校准门默认可绕过 | `engine.py:139`；`calibration.py:177-183`；`docs/research/02-world.md` F3 |
| 不启动误差 0；远程路径跳过记忆 | `engine.py:263-273`、`engine.py:301-321`；演示周期 2 实测 0.0000 |
| 远程无 HITL、闸门无 `args` | `remote.py:44-60`；`engine.py:224-232`；`docs/research/02-world.md` F5 |
| 盲测 6/6 AUTHORIZED | `evals/ANSWERS.json`；`evals/README.md`；covenant `blind-score` 输出 |
| 原则 6 条 PASS | `policy/PRINCIPLES.md`；covenant `principles-check` 输出 |
| 目标判决 NEEDS_WORK（ECE 0.1249、README 7 处、3 项 UNMEASURED） | `policy/GOALS.json`、`policy/metrics.json`；covenant `goals-check` 输出 |
| L0 六处 P0 缺陷 + 评分函数未进裁决链 + `DataCriterion` 无语义校验 | `docs/research/01-core.md` 第 3 节 F1–F18（第 396–419 行）、C9/C12/C13 |

## 附录 B · 本次新增文件

| 文件 | 用途 |
|---|---|
| `docs/STRATEGY-2027.md` | 本战略与架构规划（主交付） |
| `docs/PHASE0-REPORT.md` | **Phase 0 执行报告**：F1–F9 + 世界模型 4 个 P0 + Windows/CI/文档修复与前后实测（2027-01-03） |
| `docs/research/01-core.md`、`02-world.md`、`03-verify.md` | 三路深度研究报告（代码级证据） |
| `policy/PRINCIPLES.md` | `/design-principles`：6 条可证伪原则（带 EV 证据） |
| `policy/evidence-registry.md` | 证据台账（EV 编号 → 仓库可回读位置） |
| `policy/GOALS.json` | `/project-goals`：北极星 + 10 条子系统红线 + 测量命令 |
| `policy/metrics.json` | 2027-01-03 实测基线（由测量脚本生成） |
| `tools/measure_baseline.py` | 零依赖基线测量脚本（自检/探针/构建检查/演示/盲测） |
| `evals/CASES.json`、`evals/ANSWERS.json`、`evals/README.md` | 留出盲测题、干净上下文答案、有界授权卡 |
| `docs/skills/project-goals.md` | 目标与基线使用手册 |
| `docs/skills/empirical-research.md` | `/empirical-research`：三关、E1–E6、人在环、反哺闭环 |
| `docs/factory/BOOTSTRAP.md` | 软件工厂启动提示词（阶段 0–7、角色/看板/错误升级/触发器） |

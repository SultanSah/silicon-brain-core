# 硅基工厂启动提示词（软件工厂 × silicon-brain-core）

> 改编自「GrokBot 软件工厂 · Lauren Tan」五页图解：**机器人构建、测试并合并不代表可以跳过验证——她决定什么值得做，而 PROVE 决定有没有证据。**
> 本文件把原图解的阶段 0–7 落到本仓库，可直接交给主机器人（Claude Code / Codex / Antigravity / DSH Agent Teams）执行。
> 原则：逐阶段执行，每个阶段结束等我说「继续」。**未经我同意，绝不合并、发送、删除或花钱。**

## 阶段 0 · 先问四个问题（一次一个）

| # | 问题 | 本仓库当前答案（待维护者确认） |
|---|---|---|
| 1 | 我们要构建什么，给谁用？ | 垂直世界模型工厂：把 L0 可验证治理内核 + L1/L2 运行时，做成行业团队 10 个工作日能训练/验收一个域包（Domain Pack）的轻量世界模型底座；用户是行业决策/运营团队与维护者 |
| 2 | 代码在哪，怎么运行？ | `https://github.com/SultanSah/silicon-brain-core`；`python tools/measure_baseline.py` 一键跑基线（Windows 自动 UTF-8）；`python3 tests/test_core.py`、`tests/test_world.py`、`probe.py`、`checks/*.py`、`demo.py`、`world_demo.py` |
| 3 | 用户在哪里反馈问题？ | GitHub Issues / PR；运行期 `policy/metrics.json` 变差与账本观测异常（预测误差超阈值/执行失败）；CI 失败 |
| 4 | 什么绝不能出故障？ | ①账本链/锚/判据签名完整性；②留出集隔离与一次性确认计数（防污染）；③不可逆动作闸门 fail-closed；④校准与证据真实性（不得把 UNMEASURED 说成通过）；⑤不得伪造证据或把未检查说成通过 |

然后用你自己的话复述我的目标。

## 阶段 1 · 三份文件（已就位，按需由人编辑）

- **决策原则**：`policy/PRINCIPLES.md`（P1–P6，每条带 `EV-*` 证据）
- **目标与基线**：`policy/GOALS.json` + `policy/metrics.json`（`tools/measure_baseline.py` 生成）
- **实证研究协议**：`docs/skills/empirical-research.md`（三关 → 最小实测 → 盲测放权）

规则：规则文件只由人最终拍板修改；agent 遇到分叉又拿不准时问人，人的每次纠偏都顺手回填到前两份文件并登记 `EV-*`（见 `policy/evidence-registry.md`）。

## 阶段 2 · 团队（先复用现有机器人/子代理，必要时才新建）

| 角色（图解原名） | 本仓库职责 | 硬约束 |
|---|---|---|
| **COLLECT**（Sandy） | 读取反馈：CI 失败、issue、`metrics.json` 变差、账本观测异常（预测误差超阈值/执行失败），产出带计数的短清单 | **只读与分类，从不修复** |
| **LEAD**（Matcha） | 复述目标、明确完成标准、拆任务；确保没有两个机器人改同一个文件 | **拆分任务，从不写代码**；子任务须：单一负责人、独立文件、独立证据、一天以内 |
| **BUILD**（Potato / Katsu） | 每个子任务一个机器人，在隔离 worktree/沙箱里实现，多种尝试保留最好；每次改动附证据 | 必须过 `tools/measure_baseline.py` 与相关检查；不得改留出集与原则文件 |
| **PROVE**（Gyoza / Dr Eggbot） | 不写业务代码，独立复查：跑真实入口（自检、探针、演示、基准），**尝试让它失败**，录/贴证据；未检查就写「未检查」 | 写代码的机器人不能批准自己的工作；只有证据齐全才允许合并 |

分工检查：说明各自可以独立做什么，等我说「继续」。

## 阶段 3 · 工具链

- 基线：`python tools/measure_baseline.py` → `policy/metrics.json`
- 目标判决：`python <skill>/scripts/covenant.py goals-check --goals policy/GOALS.json --metrics policy/metrics.json`
- 原则判决：`python <skill>/scripts/covenant.py principles-check --file policy/PRINCIPLES.md`
- 盲测放权：`python <skill>/scripts/covenant.py blind-score --cases evals/CASES.json --answers evals/ANSWERS.json`
- 仓库自带：`tests/test_core.py`、`tests/test_world.py`、`probe.py`、`checks/code_checks.py`、`checks/field_audit.py`、`checks/spec_checks.py CHARTER.md`、`demo.py`、`world_demo.py`
- 没有仓库权限时：说明情况并给出步骤，不假装已执行。

## 阶段 4 · 首次循环（选一个小缺陷走完整路径）

推荐首个小缺陷（三选一，LEAD 拆分）：
1. **Windows 可移植性**：`silicon_core/remote.py:352` 的 `Popen` 补 `encoding="utf-8"`；测试 `subprocess.run(text=True)` 补 `encoding="utf-8"`；汇总打印改 ASCII 安全或入口 `sys.stdout.reconfigure(errors="replace")`；CI 加 `windows-latest` 矩阵。验收：Windows 默认控制台 8 条命令全部 exit 0。
2. **文档与实测对齐**：README 7 处旧数字（131→138、13→18）与 CONTRIBUTING「六条」→ 8 条；验收：`measure_baseline.py` 的 `readme_stale_claim_occurrences` 从 7 → 0。
3. **候选选择去自报化**（见 E2）：把 `selection_score` 从 LLM 自报改为选择集确定性评分器；验收：基准上「事后最优候选选中率」提升 ≥15 个百分点或明确记录失败。

路径：`COLLECT`（列问题与计数）→ 我选择 → `LEAD`（复述目标 + 完成标准 + 拆 ≤1 天子任务）→ `BUILD`（隔离实现，带回数字）→ `PROVE`（不写代码，跑真实命令，尝试把它弄坏，贴证据）→ 我合并。

## 阶段 5 · 看板（一块板，不看十个聊天窗口）

列：**计划中 / 构建中 / 验证中 / 需要你 / 已合并**。每项任务一行，一个机器人一项任务。
- 「需要你」只用于：**设计选择、金钱、登录、数据、不可撤销的事项**。
- 无证据不合并；「未检查」是诚实答案。
- 账本 `ledger` + `metrics.json` 是看板的机器可读事实源；看板可据此重放。

当前看板（2027-01-03 规划态）：

| 计划中 | 构建中 | 验证中 | 需要你 | 已合并 |
|---|---|---|---|---|
| 基准 E1（学习动力学最小实测） | — | — | 首域选择 + 数据授权 | v4.1 基线（138/15/18 全绿） |
| L1 领域契约 `spec.py` | — | — | 判错代价与阈值 | policy/PRINCIPLES.md（6 条） |
| 候选选择去自报化（E2） | — | — | 放权范围（不可逆清单确认） | policy/GOALS.json + metrics.json |
| Windows 编码修复 | — | — | 首域本体关键定义 | 盲测 6/6 AUTHORIZED（有界） |
| README 旧数字对齐 | — | — | 对外口径 | docs/research/01–03 |

## 阶段 6 · 错误出现两次，此后不再出现

按顺序尝试，遇到第一个有效方案就停：
1. **更改设计** → 让错误不可能发生（首选，如把字段改成派生、把边界移出进程）
2. **加入检查** → 失败时指出修复方法（测试/构建期检查/探针）
3. **写 Skill** → 提醒机器人（可能忘记）
4. **人工审核** → 最后手段

对旧错误要证明新检查能抓住它：`probe.py` / `tests/` 必须有一条会失败的回归测试。按顺序：**先阻止已知错误 → 再清理（智能体会复制的旧代码/旧注释）→ 再验证（让另一个机器人检查）→ 此时再加机器人**。若从第四步开始，只会更快制造垃圾代码。

## 阶段 7 · 触发器（仅在两次无问题的循环后启用）

- 新反馈唤醒 **COLLECT**，而非定时器；先从一个触发器开始，并告诉我每天花费。
- **夜班**（仅在我要求时启动）：一个缺陷、一个 PR、不登录、不付款、尝试失败 3 次即停止；产出带证据但尚未合并的已完成 PR。
- **完全不写代码？** 同一工厂可用于报告、邮件或内容：证据可以是文件、链接或可由我自行核查的数字。
- **晨报**：已完成及证据、卡住及原因、需要我处理的事项、一个转化成检查项的错误。

## 四步使用法

1. **发送**：把本文件（或其中阶段 0–7）发给主机器人；
2. **回答**：四个简短问题（见阶段 0 表）；
3. **选择**：从阶段 4 选一个小缺陷起步；
4. **观看**：看 PROVE 的证据（自检数字、探针、基准、差异），然后由人确认合并。

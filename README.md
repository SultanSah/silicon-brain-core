<div align="center">
  <img src="docs/hero.svg" alt="硅基大脑 · 可验证治理内核与垂直世界模型工厂" width="100%">
</div>

<div align="center">

[![CI](https://github.com/SultanSah/silicon-brain-core/actions/workflows/ci.yml/badge.svg)](https://github.com/SultanSah/silicon-brain-core/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-MIT-8b5cf6?style=flat-square)
![python](https://img.shields.io/badge/python-3.11%2B-38bdf8?style=flat-square)
![deps](https://img.shields.io/badge/%E4%BE%9D%E8%B5%96-%E4%BB%85%E6%A0%87%E5%87%86%E5%BA%93-34d399?style=flat-square)
![tests](https://img.shields.io/badge/%E8%87%AA%E6%A3%80-165%20%E9%A1%B9%E9%80%9A%E8%BF%87-34d399?style=flat-square)
![probes](https://img.shields.io/badge/%E5%AF%B9%E6%8A%97%E6%8E%A2%E9%92%88-26/26%20%E6%8B%A6%E4%BD%8F-34d399?style=flat-square)
![stage](https://img.shields.io/badge/%E9%98%B6%E6%AE%B5-Phase%200%20%E5%B7%B2%E5%AE%8C%E6%88%90-60a5fa?style=flat-square)

</div>

> **一个能跑的可验证核心 ＋ 六条承重的宪章 ＋ 一条「预测—裁决—执行—观测」的世界模型闭环 ＋ 正在生长的垂直世界模型工厂。**
> 判据是版本化插件而不是宪法条款；记录字段齐备才写得进去；信任边界移出进程；**证据不足就收缩声称**。

**目录**　[是什么](#是什么) · [为什么是这个形态](#为什么是这个形态) · [一分钟看懂](#一分钟看懂) · [2027 路线](#2027-路线) · [五分钟上手](#五分钟上手) · [验证矩阵](#验证矩阵) · [六条承重的宪章](#六条承重的宪章) · [信任边界](#信任边界) · [诚实的边界](#诚实的边界) · [红队记录](#红队记录) · [文档导航](#文档导航) · [目录结构](#目录结构) · [许可与贡献](#许可与贡献) · [发起与推进](#发起与推进)

---

## 是什么

**硅基大脑（silicon-brain-core）** 是面向**垂直行业决策**的可验证世界模型底座，由三层组成：

| 层 | 模块 | 已经能做什么 |
|---|---|---|
| **L0 治理与可验证执行微内核** | `silicon_core/` | 7 类封闭记录 · 哈希链账本 · 判据插件与三集合纪律（选择/校准/留出） · 一次性确认与跨创世计数 · 机械钩子与沙箱谱系 · 公开窗口 · Ed25519 签名与外部锚定 · SQLite WAL · 进程外账本/闸门守护（stdio/TCP） |
| **L1/L2 神经-符号世界模型运行时** | `silicon_world/` | 不可变 `WorldState` 图谱 · `StatePatch` · 确定性预测误差 · Platt 概率校准 · OpenAI 兼容提议器 + 离线确定性后端 · 子进程/Docker 沙箱 · 三库因果记忆与免疫印记 · 单步完整闭环 `Predict → Compare → Calibrate → Gate → Execute → Observe` |
| **v5.0 方向：垂直世界模型工厂** | 规划中（见 `docs/STRATEGY-2027.md`） | 符号本体做骨架、轻量可训练动力学做预测、LLM 只做候选提议、校准 + 验证 + 账本做可信度；目标 **10 个工作日**交付一个通过留出集验收的垂直域包 |

> **诚实的现状**：它现在还**不是学习型世界模型**——没有可训练动力学、没有多步 rollout，预测误差只入链、尚未回灌训练。**Phase 0 已修完规则级缺陷并锁定基线**（见 [`docs/PHASE0-REPORT.md`](docs/PHASE0-REPORT.md)）；完整判断、缺口、架构与路线见 [`docs/STRATEGY-2027.md`](docs/STRATEGY-2027.md)。

---

## 为什么是这个形态

前三轮做的是 147 条条款的规范，每轮都被红队判 FAIL，失败模式三次相同：**每修一处就制造一处新矛盾**。

诊断结论：条款数量本身就是缺陷来源。147 条互相引用，任何改动传播到 5～10 处；审计每轮只能抓住一部分；修复本身是新文本，同样会带新错误。

所以这一版反过来做：**先写能跑的代码，再从代码长出宪章，宪章只留承重的那几条，一致性交给构建期检查。**

| 文档 / 资产 | 回答的问题 | 规模 |
|---|---|---|
| **core + `silicon_world`** | 能不能跑？ | **165 项自检**（L0 146 + 世界模型 19）+ **26 条对抗性探针**全通过 |
| **CHARTER.md** | 哪六条不可动？ | 6 条 |
| **THREAT_MODEL.md** | 实际守住了什么、没守住什么？ | 诚实清单（含 v5.0 Phase 0 修复与残余） |
| **checks/** | 漂移怎么拦？ | 5 项代码检查 + 4 项文档检查 + 49 字段来源盘点 |
| **policy/ + evals/** | 凭什么说「做好了」？ | 6 条决策原则（PASS）· 北极星 + 10 条红线（`GOALS.json`）· 今日基线（`metrics.json`）· 6/6 盲测放权 |
| 规范 v2.1 · 整体方案 v1.0 | 各层是什么、为何这样分？ | 不在本仓库 |

### 与 v2.1 规范的关键分歧

| v2.1 | 本仓库 |
|---|---|
| 判据层不可修，变更只能重新创世 | 判据是**版本化插件**，会话钉住 |
| 身份 ＝ 创世指纹 | 身份靠**链**，判据版本不入身份 |
| 「独立复核方同意」作门槛 | **公开窗口**：有无成立的可复算反对 |
| 改进判据 ＝ 分叉身份 | 改进判据 ＝ 发布新版本，**不改身份** |

> 独立性不可判定——红队证明它先被自签绕过、再被自述与壳公司绕过。可数事实才承重。

---

## 一分钟看懂

<img src="docs/flow.svg" alt="一次会话的最小循环与公开窗口" width="100%">

- **判断与行动分离**：概率判断必须先固化成带哈希的确定性产物，裁决链只引用哈希，不读原始概率。
- **不启动是一等选项**：由判断的结论决定，不由动作名自报；被选中即停止，且不构成失败。
- **每一步落一条记录**：缺任一必填字段就在格式上写不进去，不是「审计时会发现」。
- **预测要对着观测算误差**：`不启动` 与「闸门拦截」单独标记，不再把「预测不变」伪装成 0 误差；候选排序用**校准概率**而不是模型自报分数。

---

## 2027 路线

> 完整规划见 [`docs/STRATEGY-2027.md`](docs/STRATEGY-2027.md)；执行记录见 [`docs/PHASE0-REPORT.md`](docs/PHASE0-REPORT.md)。

| 阶段 | 周 | 目标 | 状态 |
|---|---|---|---|
| **Phase 0 可信基线** | W1–2 | 修 L0 F1–F9 + 世界模型 4 个 P0；Windows/CI 矩阵；README 对齐；锁基线 | ✅ 已完成（本地验收）：165 项自检、26/26 探针、默认 Windows 8/8 脚本 exit 0、README 旧数字 0 |
| **Phase 1 契约与基准** | W3–6 | `spec.py` 领域契约、`StateStore` 状态快照、合成基准、E1/E2 最小实测 | ⏳ 下一步（需首域选择与数据授权） |
| **Phase 2 学习动力学** | W7–12 | `dynamics.py`（规则 + 轻量统计 + 混合/残差）、`planner.py`、候选选择去自报化、首个参考域 shadow | 待 E1 通过后立项 |
| **Phase 3 工厂与 Pilot** | W13–20 | 软件工厂（COLLECT/LEAD/BUILD/PROVE）、真实设计伙伴、有限放权 | 待 Phase 2 |
| **Phase 4 复制与商业** | W21–32 | 第二垂直域、公开基准、认证/订阅闭环 | 待 Phase 3 |

**不要先做七层。** L0–L7 是架构，不是必须一次建完的东西；先让一条闭环真正跑通，再按真实需求长层。

---

## 五分钟上手

```bash
python3 tests/test_core.py          # L0 核心 146 项自检
python3 tests/test_world.py         # L1/L2 世界模型 19 项自检
python3 probe.py                    # 26 条对抗性探针（应全部拦住）
python3 checks/code_checks.py       # 5 项代码层构建期检查
python3 checks/field_audit.py       # 字段来源盘点（49 字段 / 7 类记录）
python3 checks/spec_checks.py CHARTER.md   # 4 项文档层检查
python3 demo.py                     # L0 最小可运行演示
python3 world_demo.py               # 神经-符号世界模型端到端演示（TCP 守护 + SQLite WAL + 校准 + 沙箱）
python3 tools/measure_baseline.py   # 一键基线：自检/探针/构建检查/演示/盲测 → policy/metrics.json
```

> Windows 说明：脚本已固定子进程 UTF-8 编码并对控制台输出做 `errors="replace"`，默认 PowerShell/GBK 控制台可直接运行；若环境特殊，可设 `PYTHONUTF8=1`。CI 覆盖 `ubuntu-latest` / `windows-latest` × Python 3.11 / 3.13。

**演示会看到**：判据插件装载且三个集合两两不相交 · 会话钉住判据版本 · 钩子拦下高风险动作（fail-closed）· 账本每条记录字段齐备且链校验完好 · 留出集确认第 4 次被拒（超限判污染）· **尝试把留出集得分用于候选比较 → 写入层直接拒绝** · 世界模型完整闭环产生预测误差与免疫印记。

---

## 验证矩阵

| 检查 | 命令 | 它拦什么 |
|---|---|---|
| 自检 165 项（L0 146 + 世界模型 19） | `tests/test_core.py`、`tests/test_world.py` | 每条硬约束一个**能失败**的测试 |
| 对抗性探针 26 条 | `probe.py` | 断言**具体异常类**；假阳性与得逞都算失败 |
| 代码层检查 5 项 | `checks/code_checks.py` | 枚举单源、派生字段不入签名、字段集自洽、枚举引用常量、沙箱档位单点 |
| 字段来源盘点 | `checks/field_audit.py` | 新字段必须登记来源（自报／派生／常量） |
| 文档层检查 4 项 | `checks/spec_checks.py CHARTER.md` | 自称机械可判定的规则必须指明它读哪个字段 |
| 端到端演示 2 个 | `demo.py`、`world_demo.py` | L0 最小闭环；世界模型 TCP + SQLite WAL + 校准 + 沙箱 + 第三方复算 |
| 基线测量 | `tools/measure_baseline.py` | 生成 `policy/metrics.json`（12 项指标），缺测记 `UNMEASURED` |

> 构建期 lint 抓到过红队三轮花了很久才找到的那一条：**自称机械可判定却没有任何字段承载**。1 秒抓到，红队几小时。

**当前基线（2027-01-03，`policy/metrics.json`）**：自检 146+19、探针 26/26、构建检查 3/3、演示 2/2、README 旧数字 0、盲测 6/6；校准后 ECE 0.1249（红线 ≤0.10，**未达标**）；真实域基准误差、治理开销、北极星（首个域包 ≤10 工作日）为 `UNMEASURED`。**整体判决 = NEEDS_WORK，不是达标。**

---

## 六条承重的宪章

| 条 | 一句话 | 机械判据 |
|---|---|---|
| **一** 身份靠链 | 判据版本不参与身份 | 链不上的记录一律无效 |
| **二** 判据是插件 | 会话钉住一套判据版本，升级须开新会话 | 哈希可见 ＋ 版本钉住 ＋ 可复现 |
| **三** 放宽走公开窗口 | 不需要任何人批准 | 有无**成立的可复算反对**（可数事实） |
| **四** 不可逆动作走机械钩子 | 不得用提示词、模型自述、角色扮演替代 | 钩子缺失／崩溃／返回值非法 → fail-closed |
| **五** 证据字段齐备才写得进去 | 防线从「事后审计」前移到「写入时刻」 | 安全相关字段一律派生，不得自报 |
| **六** 死亡必须可达 | 任何情形下都存在可执行的 A 类动作路径 | 不得以人工审计或硬件证明为前提 |

完整条文见 [CHARTER.md](CHARTER.md)。

---

## 信任边界

<img src="docs/boundary.svg" alt="信任边界：进程内防误用，进程外防对手" width="100%">

`silicon_core/trust.py` 把两项移出进程：

1. **判据与工具表产物签名**（`TrustRoot`）——v1.6 起只覆盖判据载荷与工具表字段（名称、风险、权限），会话持信任根时每步复核。评分代码**不在签名范围内**：第七轮红队证明源码摘要是评分行为的不可靠代理，所以评分代码按受信任的插件代码对待。
2. **链头与长度锚定**（`AnchorLog`）——追加到只追加文件；尾部重写、截断、未锚定的尾部都会让锚与链不符。

签名用 openssl ed25519，密钥在进程外，第三方可验签，**不引入第三方 Python 依赖**。

**进程外边界**：把账本、判据载荷、工具表与钩子放进独立进程，客户端只提交签名产物与判断数据——

```bash
python3 remote_server.py --config server.json   # 运维方锁定配置后启动（缺失 --config 直接拒绝）
```

**第三方怎么复算**：把 `session.ledger.to_json()` 存成文件，连同锚文件交给任何人——

```bash
python3 verify_ledger.py ledger.json anchors.jsonl
```

它先跑账本链校验（重算每条内容哈希），再跑锚与链的比对；有任何一处不符即退出码 1。

**v5.0 Phase 0 加固**：`remote_server.py` CLI 强制 `--config`（不再支持首条客户端请求配置）；TCP 守护每连接发放 owner 令牌（只有 attach 的连接能操作会话，裸连接/重连均被拒绝）；窗口时间由服务端受信任时钟写入（忽略客户端 `proposed_at` / `now`）；SQLite `verify()` 校验 4 个索引列；预算成本单源且拒绝负值；`DataCriterion` 语义校验（角色槽位、不相交、身份重算）；世界模型强制要求已拟合且 `n_samples≥2` 的校准器。逐条见 [`docs/PHASE0-REPORT.md`](docs/PHASE0-REPORT.md) 与 [THREAT_MODEL.md](THREAT_MODEL.md) 第 11 节。

---

## 诚实的边界

> [!WARNING]
> **本核心防的是诚实的误用，不是进程内的对手。**
> 凡是在同一个 Python 进程里持有对象的代码，理论上都能绕过进程内的守卫——这是语言层面的天花板，不是代码疏漏。

- **165 项自检 + 26 条探针是自检，不是完整测试套件**：覆盖的是硬约束，不是全部行为。
- **内部哈希链防不了内部重写**：链的作用是让重写必须重算全链，从而被外部锚定比对发现。
- **钩子与沙箱不隔离任意插件代码**：插件以受信任的进程内代码运行。
- **公开窗口不能保证有人真的在看**：它只保证若有人看并提出可复算证据，变更会被中止。
- **反对的证据必须是链上「做过的事」的记录**（裁决留痕、候选比较或观测）：外部证据无法在进程内核验；反对记录与窗口结果记录自身不能当证据；窗口不挂账本则反对一律不成立。
- **跨重新创世计数结转**：v4.1 起由 `HoldoutCounterLog` 补齐（外部日志须由运维方/第三方持有副本，否则整体删除不可防）。
- **销毁的彻底性不可验证**：可验证的只有外部终止标记 ＋ 记录留档 ＋ 公开锚定。
- **当前还没有学习型动力学与训练闭环**：L0+L1/L2 是「符号状态机 + LLM 提议 + 校准门 + 沙箱 + 账本」的运行底座；垂直世界模型（`dynamics.py` / `planner.py` / 域包工厂）是 v5.0 路线（Phase 1–4），尚未实现。
- **校准红线尚未达标**：8 样本演示集的校准后 ECE 为 0.1249（红线 ≤0.10），真实域基准与治理开销尚未开测（`UNMEASURED`）。
- **远程路径仍不写三库记忆、无 HITL 审批回调**：`RemoteSession` 跳过 `CausalMemory`；`hooks_from_spec` 只有 deny + budget（P1，Phase 1）。
- **四条语言天花板在进程内修不了**（授权对象可伪造、伪造记录入链、公钥路径可换、会话冻结可被 `__dict__`/copy/pickle 绕过）——v4.0 把账本与闸门移到进程外；残余是同用户进程仍可 ptrace 或杀掉服务，客户端自起假服务等于另一条谱系。
- **红队 8 轮全 FAIL**（对象：规范 v1.12–v2.0、核心 v1.3/v1.5/v1.9）；历史攻击数字无原始脚本入库，不可独立复跑——见 `docs/research/03-verify.md` 证据台账。
- **锚定挡不住「截断后重新锚」**：只有第三方持有锚文件副本才能发现。

逐条见 [THREAT_MODEL.md](THREAT_MODEL.md)。

---

## 红队记录

| 轮次 | 对象 | 结论 |
|---|---|---|
| 1–3 | 规范 v1.12 / v1.13 / v2.0 | **FAIL** |
| 4–5 | 核心 v1.2 | **FAIL** |
| 6 | 核心 v1.3 冻结快照 | **FAIL**：16 项新增缺陷；8 处声称已修中 3 处已修、3 处只修一半、2 处未修 |
| 7 | 核心 v1.5 冻结快照 | **FAIL**：36 条攻击 34 条成立；签名层被五种方式绕过 |
| — | v1.6 | 签名层按第七轮结论收缩：只签载荷与工具表字段，不覆盖评分代码 |
| — | v1.7 | 修掉第七轮指出的八处「既有校验不严」，未新增守卫 |
| — | v1.8 | 反对即入链、计数入链、证据必须上链、写入入口收紧为 `step_once` |
| — | v1.9 | `judgment_hash` 绑定会话固化产物；账本可导出，第三方复算工具落地；四条天花板写进自检 |
| 8 | 核心 v1.9 冻结快照 | **FAIL**：40 条攻击 33 条成立；v1.8/v1.9 的多条「已修」被打穿 |
| — | v2.0 | 会话只收本体、replay 只认账本、证据只认做过的事、锚校验逐条对前缀 |
| — | v2.1 | 第八轮脚本反打 v2.0 核验：22 条被拦、6 条守住、13 条仍成立；修掉重复键歧义 |
| — | v3.0 | **变更入链**：新增第五类记录，窗口只能由链上变更开启，锚全部由链与创世记录派生（A31） |
| — | v4.0 | **进程外账本与闸门**：客户端没有账本与授权对象，四条语言天花板结构性化解 |
| — | v4.1 | **L1/L2 神经-符号世界模型底座**：`WorldState`、Platt 校准、沙箱、三库记忆、完整单步闭环 |
| — | v5.0 Phase 0 | **规则级缺陷清零 + 基线锁定**：L0 F1–F9 + 世界模型 4 个 P0；自检 165、探针 26；独立复核 1 阻断已闭环（[`docs/PHASE0-REPORT.md`](docs/PHASE0-REPORT.md)） |

八轮红队全 FAIL，失败模式相同：**每修一处就制造一处新洞**。第八轮又加一层：v1.8/v1.9 新增的守卫本身成了新的绕过面（计数可被改名/换账本重置、每步验签可被置空、replay 可退回内存状态）。已修的四层是「字段自报 → 派生依据被替换 → 内容本身可变 → 链的承诺范围过窄」，第五层「守卫所依赖的状态本身可改」是语言天花板，第七轮又加一层：**源码摘要是评分行为的不可靠代理，签名层因此不成立**。

v1.5 修掉的三条：C-2（弃权路径崩溃且不留痕）、C-14（替换工具表绕过闸门）、B-7（空证据反对零成本冻结窗口）。第七轮复核：**C-2、C-8 确已修；C-14、B-7、B-2b 只修了一部分**。

---

## 文档导航

| 文档 | 回答什么 |
|---|---|
| [`docs/STRATEGY-2027.md`](docs/STRATEGY-2027.md) | 2027 战略与架构规划：现状剖析 → 可行性判断 → 垂直世界模型工厂 v5.0 → 路线图 → 风险登记册 |
| [`docs/PHASE0-REPORT.md`](docs/PHASE0-REPORT.md) | Phase 0 执行报告：F1–F9 + 世界模型 4 个 P0 + 复核处置 + 前后实测 |
| [`docs/research/01-core.md`](docs/research/01-core.md) · [`02-world.md`](docs/research/02-world.md) · [`03-verify.md`](docs/research/03-verify.md) | 三份深度研究报告：L0 代码级发现、L1/L2 逐行拆解与缺口、独立实测与宣称核对 |
| [`policy/PRINCIPLES.md`](policy/PRINCIPLES.md) | 6 条可证伪决策原则（每条带 `EV-*` 证据，`principles-check` PASS） |
| [`policy/GOALS.json`](policy/GOALS.json) · [`policy/metrics.json`](policy/metrics.json) · [`docs/skills/project-goals.md`](docs/skills/project-goals.md) | 北极星 + 10 条子系统红线 + 2027-01-03 实测基线 |
| [`evals/README.md`](evals/README.md) | 6 道历史拍板盲测（干净上下文 6/6 → `AUTHORIZED`，有界授权卡） |
| [`docs/skills/empirical-research.md`](docs/skills/empirical-research.md) | 三关（合原则→拉动指标→最小实测）+ E1–E6 可证伪实验队列 + 人在环 |
| [`docs/factory/BOOTSTRAP.md`](docs/factory/BOOTSTRAP.md) | 软件工厂启动提示词（COLLECT/LEAD/BUILD/PROVE、看板、错误两次升级、触发器） |
| [`CHANGELOG.md`](CHANGELOG.md) | 版本更新日志（v5.0 Phase 0 修复、行为变更、升级注意） |
| [`SECURITY.md`](SECURITY.md) | 安全策略、威胁模型边界与漏洞报告方式 |
| [CHARTER.md](CHARTER.md) · [THREAT_MODEL.md](THREAT_MODEL.md) · [CONTRIBUTING.md](CONTRIBUTING.md) | 六条承重宪章 · 诚实威胁模型 · 贡献指南 |

---

## 目录结构

```
silicon_core/              L0 治理与可验证执行微内核（零第三方依赖）
  __init__.py    7 类封闭记录、哈希链、插件、版本钉住
  judgment.py    类型化判断（Choice / Score / Noul）与固化
  criterion.py   判据插件：三集合、确认计数、分辨率表、DataCriterion（语义校验）
  governance.py  机械钩子、链上预算熔断、沙箱谱系、公开窗口（受信任时钟）
  session.py     会话循环、propose_change、世界观测闭环、宪章第六条可达终止
  storage.py     纯标准库 SQLite WAL 持久化账本（verify 校验索引列，与 JSON 规范导出等价）
  trust.py       进程外信任：ed25519 产物签名、锚链、跨创世留出集计数日志、终止标记
  remote.py      运维方锁定配置的进程外账本与闸门守护（stdio / TCP，连接归属令牌）
silicon_world/             L1/L2 神经-符号世界模型运行时（零第三方依赖，单向依赖 L0）
  state.py       不可变显式世界状态图谱、StatePatch 与确定性预测误差度量
  calibration.py Platt Scaling 概率校准器（ECE / Brier / 多样本一致性频率 / n_samples）
  llm.py         OpenAI 兼容协议适配器（DeepSeek/OpenAI/Ollama）+ 确定性离线仿真后端
  sandbox.py     可插拔隔离沙箱（SubprocessSandbox / DockerSandbox）+ 超时 fail-closed HITL
  memory.py      三库分离因果记忆（证据句柄核验 + 免疫印记防污染留出集 + 带句柄洗髓）
  engine.py      完整 Predict → Compare → Calibrate → Gate → Execute → Observe 主循环（校准强制）
tests/test_core.py       L0 核心自检（146 项）
tests/test_world.py      L1/L2 世界模型自检（19 项）
probe.py                 26 条对抗性探针
checks/                  代码层、文档层、字段来源盘点
demo.py                  L0 最小可运行演示
world_demo.py            神经-符号世界模型端到端演示
verify_ledger.py         第三方复算工具（支持 JSON / SQLite .db + 锚文件 + 跨创世计数日志）
remote_server.py         进程外账本与闸门守护服务（强制 --config / --tcp）
CHARTER.md               开源共创宪章（6 条）
THREAT_MODEL.md          威胁模型：防得住什么、防不住什么（含 v5.0 Phase 0 第 11 节）
CONTRIBUTING.md          贡献指南
docs/                    配图、战略规划（STRATEGY-2027）、Phase 0 报告、三份研究报告、skills/、factory/
policy/                  决策原则（PRINCIPLES.md）、目标（GOALS.json）、实测基线（metrics.json）、证据台账
evals/                   留出盲测题、干净上下文答案、有界授权卡（6/6 AUTHORIZED）
tools/measure_baseline.py 零依赖基线测量脚本（自检/探针/构建检查/演示/盲测 → metrics.json）
.github/workflows/ci.yml CI：ubuntu/windows × Python 3.11/3.13，8 条仓库命令 + 基线测量
```

---

## 许可与贡献

[MIT](LICENSE) · 提交即表示同意按 MIT 发布。改动前请读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CHARTER.md](CHARTER.md)。

规范 v2.1 与整体方案 v1.0 **不在本仓库**；`spec_checks.py --external` 需要另行提供规范文件。

---

## 发起与推进

由 **蔚蓝量子星投资控股集团** 与 **深圳浑沌数字化实验室科技有限公司（CDL）** 共同发起的 **Ceruleon Agent Core 联合实验室（CAC-Lab）** 共同推进本开源项目。

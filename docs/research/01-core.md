# silicon-brain-core L0 核心代码分析（01-core）

> **状态说明（2027-01-03 后补）**：本报告是 **Phase 0 修复前** 的代码快照分析；文中 F1–F9 等问题已在 `docs/PHASE0-REPORT.md` 中修复并补回归测试/探针，当前基线以 `policy/metrics.json` 为准（146+19 项自检、26/26 探针）。

> 分析对象：`D:\CERULEON QUANTUM ASTRAL\02-research（研究）\DEEPSEEK\silicon-brain-core`
> 提交：`131af4d9f54e3dd5efbf14668af79fe0d9513dd0`（`v4.1 + L1/L2 神经-符号世界模型底座`，`git log -1` 本轮读取）
> 环境：Windows，Python 3.13.14（MSC v.1944 64-bit），本轮亲自读取并运行
> 证据分层（遵循 prism-ledger）：**A** 本轮亲自复现/直接读取（命令退出码、原始文件行号、实测输出）；**B** 仓库内一手文档（README/CHARTER/THREAT_MODEL）；**C** 转述；**D** 推断/假设（仅作线索，不单独支撑“成立”）。
> 说明：本文结论均标注【事实】【推断】【假设】；关键主张附 grade/source/status 台账；文中“复现”均指本轮在临时目录运行脚本（未改动仓库源码）。

---

## 结论三行

1. **结论**：在提交 `131af4d` 的 L0 核心范围内，7 类封闭记录与哈希链、三集合判据与留出集计数、类型化判断固化、机械钩子/沙箱档位、SQLite WAL 持久化、ed25519 产物签名/锚定/跨创世计数日志、公开窗口与进程外远端服务均已具体实现，且在 `PYTHONUTF8=1` 下仓库自检 138/138、对抗探针 18/18、构建检查全部通过；但存在 6 处可稳定复现的规则级缺陷（公开窗口时间回填、预算负成本绕过、SQLite 索引列篡改不可检出、`run_loop` 的 `may_stop` 语义反转、TCP 每连接新建服务端、终止后仍可写入反对/窗口记录），以及多处文档与实现不一致、评分函数未进入会话裁决链等结构缺口。把握：**established（A）**。
2. **最强反例或条件**：若集成方始终使用受信任时间源强制 `proposed_at/now`、只通过 `run_loop` 调用且不接受独立 `cost`、只在 `ledger_db` 持久模式下单连接运行服务、且只签出经 `CriterionPlugin` 验证的规范产物，则上述多数缺陷在“诚实单一集成方”下不触发；但**核心代码自身没有强制这些约束**，本地直接调用 `Session.step_once`、远端 `step`、或直接写 SQLite 列即可触发。改判条件：若在目标部署中确认存在外部封装层统一强制上述不变量，或后续提交修复对应代码，则相应条目降级/关闭。
3. **未决与下一步**：未验证项包括多进程并发写锚/计数文件的竞争、Linux 平台行为、评分器服务端化后的完整闭环；建议优先修 F1（窗口时间）、F2（预算成本）、F3（SQLite 列校验）、F5（`may_stop`）、F6（终止封存完整性）、F8（TCP 会话共享），并同步 README/CHARTER/THREAT_MODEL 的计数与机制描述；成本低、收益高。

---

## 主张台账（可证伪摘要）

| ID | 主张 | 类型 | 等级 | 来源定位 | 状态 |
|---|---|---|---|---|---|
| C1 | 核心以 7 类封闭记录字段集区分记录种类，并逐条重算 `rec_hash`/`chain_hash` 做链校验 | observation | A | `silicon_core/__init__.py:549-552,574-643`；`silicon_core/storage.py:253-299`；`PYTHONUTF8=1 python tests/test_core.py` 全过 | established |
| C2 | 仓库自检 138 项、探针 18/18 在当前 Windows 环境需 UTF-8 环境/参数；README 中 131/138/13/18 等计数互相矛盾 | observation | A | 实测输出；`README.md:11-12,34,81,112-113,158,217` | established |
| C3 | 公开窗口的 `opened_at` 取自提案方可填的 `proposed_at`，无受信任时钟，因此可回填时间绕过窗口期 | observation | A | `silicon_core/governance.py:217,291-294`；`silicon_core/__init__.py:439-454`；`silicon_core/remote.py:193-204`；复现输出 | established |
| C4 | `BudgetGuard` 可被“闸门读取 action.cost、记账写入独立 cost”且 `make_record` 不校验 cost 绕过（负数使累计花费下降） | observation | A | `silicon_core/session.py:233-251,367-368`；`silicon_core/governance.py:125-145`；`silicon_core/__init__.py:247-261`；复现输出 | established（触发需直接/远端 `step` 传入与 `action.cost` 不同的 `cost`） |
| C5 | `SQLiteLedgerStore.verify()` 不校验 4 个索引列（`eval_set_id/eval_set_role/change_hash/action_rec_hash`），篡改这些列后 `verify()` 与 `verify_ledger.py` 仍通过，且新会话的留出集额度可被重置 | observation | A | `silicon_core/storage.py:190-198,253-299`；`verify_ledger.py:45-49`；`silicon_core/session.py:119-135`；复现输出（`verify_ledger` exit=0；额度 1→0→新会话放行） | established |
| C6 | `run_loop` 对 `may_stop` 的用法与 `Hooks.may_stop` 的“停止前闸门/fail-closed”语义相反：返回 False（禁止停止/钩子缺失）时循环反而结束，返回 True 时继续下一 turn | observation | A | `silicon_core/session.py:374-375`；`silicon_core/governance.py:99-109`；`silicon_core/remote.py:60`；复现输出（False→1 turn，True→3 turns） | established（触发需 `max_turns>1` 且配置了 stop 钩子） |
| C7 | TCP 模式下 `_TCPHandler.handle` 为每个连接创建全新 `_Server`；未配置 `ledger_db` 时重连得到空账本，锚文件出现同长度不同链头的冲突锚条 | observation | A | `silicon_core/remote.py:298-313`；复现输出（conn1 verify len=1，conn2 verify len=0，锚 verify 返回 False） | established（触发需 `serve_tcp` 且无 `ledger_db`/多连接） |
| C8 | 终止后 `反对` 与 `窗口` 记录仍可追加（`_POST_TERM_FORBIDDEN` 未含这两类，`PublicWindow`/远端窗口操作不检查终止态），与“不可逆封存”表述不符 | observation | A | `silicon_core/__init__.py:531`；`silicon_core/governance.py:267-301`；`silicon_core/remote.py:205-231`；复现输出（终止后 len 3→5，verify=True） | established |
| C9 | `DataCriterion.from_artifact` 只查字段存在性，不校验角色槽位、用例不相交、`set_id/content_key` 重算；签出角色畸形的产物可绕过留出集隔离（需签名方签出畸形产物；本地无信任根的 `Session` 可直接接受手工 `DataCriterion`） | observation + inference | A（解析行为/签名复现）+ 条件 | `silicon_core/criterion.py:200-244`；`silicon_core/session.py:78-100`；复现输出 | conditional（前置：畸形产物被维护者密钥签名，或本地 `trust=None`） |
| C10 | `RemoteSession` 本地 stdio 子进程未显式指定 UTF-8 编码；在 Windows + `-X utf8` 下 3 项远程自检失败、探针在攻击 13 处崩溃；`PYTHONUTF8=1` 时全部通过 | observation | A | `silicon_core/remote.py:352-356,268-287`；`remote_server.py:57`；实测输出 | established（环境相关） |
| C11 | 跨创世计数只在会话显式传入 `counter_log` 时生效；`HoldoutCounterLog` 自身允许前缀截断通过 `verify()`（2 条截成 1 条后仍 True、count 2→1） | observation | A | `silicon_core/trust.py:322-390`；`silicon_core/session.py:119-135,161-166`；`verify_ledger.py:54-57`；复现输出 | established（文件由第三方持副本的威胁模型已部分声明） |
| C12 | 判据插件的评分函数不进入 `Session.step_once` 裁决链；`step_once` 的 `score` 由调用方 `action["score"]` 提供，`confirm_once` 是链外独立路径；`carry_over` 未被会话调用 | observation | A | `silicon_core/session.py:177-254`；`silicon_core/criterion.py:45-46,66-69,165-172`；`silicon_core/remote.py:162-169`；`tests/test_core.py:478` | established |
| C13 | `ledger_records` 的写入后 `verify` 不会重跑 `留痕/候选比较/反对` 构造校验；因此 `verify`/`verify_ledger` 证明链完整与部分记录自洽，不等于规则合规（如负成本记录可过链校验） | observation | A | `silicon_core/__init__.py:614-633`；`silicon_core/storage.py:279-289`；复现输出（`make_record` 接受 cost=-50，链校验可通过） | established |

---

## 1. 模块地图、数据结构与关键机制

### 1.1 总览

| 模块 | 行数（读取） | 职责 | 核心公开符号 |
|---|---:|---|---|
| `silicon_core/__init__.py` | 770 | 确定性序列化/哈希、封闭枚举、7 类记录构造器、`Ledger` 追加链与 `verify`、`Plugin`/`PluginRegistry`/`Pin`、`Authority` | `canonical`,`digest`,`CoreError` 各族、`ToolDecl`,`ToolRegistry`,`make_record` 等、`Authority`,`Ledger`,`Plugin`,`Pin` |
| `silicon_core/judgment.py` | 140 | 类型化判断（`Choice`/`Score`/`Noul`）与阈值固化 | `Choice`,`Score`,`Noul`,`FrozenJudgment`,`freeze` |
| `silicon_core/criterion.py` | 253 | 判据插件：三集合、角色/内容派生身份、留出集计数、分辨率表、`DataCriterion` | `EvalSet`,`EvalCounters`,`CriterionPlugin`,`DataCriterion`,`SetRef` |
| `silicon_core/governance.py` | 326 | 沙箱档位、机械钩子、预算熔断、反对与公开窗口/replay | `HookResult`,`Hooks`,`SandboxTier`,`BudgetGuard`,`Objection`,`PublicWindow`,`compose_hooks` |
| `silicon_core/session.py` | 376 | 会话冻结、每步完整性校验、`step_once`、候选比较、世界观测、终止、锚定、`run_loop` | `Session`,`StepOutcome`,`run_loop` |
| `silicon_core/storage.py` | 345 | 纯标准库 SQLite WAL 追加式账本，与 `Ledger` 接口/JSON 导出对齐 | `SQLiteLedgerStore` |
| `silicon_core/trust.py` | 422 | 产物签名/验签、`TrustRoot`、`AnchorLog`、`HoldoutCounterLog`、外部终止标记 | `TrustRoot`,`AnchorLog`,`HoldoutCounterLog`,`sign`,`verify_signature`,`find_openssl` |
| `silicon_core/remote.py` | 477 | 进程外账本/闸门服务（stdio/TCP）、运维配置锁定、客户端瘦句柄、服务端重建 `DataCriterion` | `_Server`（私有）、`serve_stdio`,`serve_tcp`,`RemoteSession`,`hooks_from_spec`,`build_judgment` |
| `verify_ledger.py` | 70 | 第三方复算 CLI：JSON/SQLite 账本 + 锚文件 + 跨创世计数日志 | `_load_ledger`,`main` |
| `remote_server.py` | 61 | 运维方启动入口：`--config` 锁定配置；`--tcp host:port` 守护模式 | `main` |
| `probe.py` | 257 | 14 组/18 条断言式对抗探针（攻击 1–14，含记账/证据/签名/窗口/计数/终止/远端配置/记忆层） | `expect`,`report`,`crit`,`tools`,`auth`,`base` |

### 1.2 `silicon_core/__init__.py`：基础类型、7 类记录与哈希链

**职责**：整个 L0 的地基——确定性 JSON 规范化与 SHA-256、封闭枚举、工具注册表、授权对象、7 类记录的构造校验、追加式 `Ledger`、插件与版本钉住。

**基础机制【事实】**：
- `canonical` 用 `json.dumps(sort_keys=True, ensure_ascii=False, separators=(",", ":"))`（`__init__.py:65-67`）；`digest` 对 UTF-8 编码后 SHA-256（`__init__.py:70-72`）；`_is_hex64` 严格 64 位小写十六进制且拒绝 `str` 子类（`__init__.py:75-78`）。
- 封闭枚举：`STEP_KINDS`（候选比较/参数选择/一次性确认/阈值标定，`:84`）、`QUESTION_TYPES`（Choice/Score/Noul，`:87`）、`EVAL_ROLES`（择优/确认/标定，`:90`）、`PLUGIN_KINDS`（判据/工具/钩子/记忆，`:93`）、`TOOL_RISKS`（可逆/高风险/不可逆，`:96`）、`CLASS_A_PATHS`（自主熔断/外部终止/算力耗尽/窗口回退终止，`:99`）。

**7 类封闭记录（字段集精确匹配，无额外 `kind` 标记字段）【事实】**：

| 种类 | 字段集（定义位置） | 用途 |
|---|---|---|
| 留痕 | `turn, step, question_type, question_id, choice, action, tool, duration, cost, status, is_risky, eval_set_id, eval_set_role, score, step_kind, judgment_hash`（`:166-170`） | 每步裁决 |
| 候选比较 | `提案哈希, 候选全体哈希, 候选ID, eval_set_id, eval_set_role, 得分, cost, 淘汰理由, 判定器哈希`（`:173-176`） | 多候选择优 |
| 窗口 | `change_hash, change_fields, opened_at, closed_at, standing_count, outcome`（`:179-182`） | 公开窗口结果；`replay` 只读此类 |
| 反对 | `change_hash, field_path, objector, evidence_ref, evidence_hash`（`:185-187`） | 反对即入链 |
| 变更 | `change_hash, field_path, old_value, new_value, proposed_at`（`:190-192`） | 变更入链，窗口派生依据 |
| 观测 | `action_rec_hash, prior_state_hash, predicted_state_hash, observed_state_hash, prediction_error, exec_ok, observed_at`（`:196-199`） | 预测→行动→观测闭环 |
| 终止 | `termination_id, reason, triggered_by, final_head, final_length, terminated_at, class_a_path`（`:202-205`） | 谱系封存 |

**工具与授权【事实】**：
- `ToolDecl` 在声明时校验 `risk ∈ TOOL_RISKS`；`is_risky`/`is_irreversible` 为派生属性（`:104-122`）。
- `ToolRegistry.declare` 拒绝 `ToolDecl` 子类、拒绝同名覆盖不同 `risk/permission_level`（`:131-144`）；`get` 未声明工具直接抛 `ToolNotDeclared`（`:146-155`）→ fail-closed。
- `Authority` 通过模块私有 `_SEAL` 校验构造；但 `_mint` 是公开 classmethod（`:214,217-240`）——文档承认的进程内边界。

**记录构造器的硬约束（写入时刻强制）【事实】**：
- `_check_supplied`（`:247-261`）：拒绝派生字段 `eval_set_role/is_risky/status` 由调用方提供；必填字段缺失抛 `FieldMissing`；多余键抛 `EnumViolation`（封闭字段集）。
- `make_record`（`:264-347`）：
  - `gate_allowed` 必须真 `bool`（`:285-287`）；`judgment_hash` 必须 64 位小写 hex（`:291-293`）；
  - `tool=None` 且声称完成时，`choice` 与 `action` 必须都是字符串 `"不启动"`（`:296-300`）；
  - `eval_set_id` 必须为 str 或 None，`eval_set_role` 由 `criterion.role_of(sid)` 查表派生；非空 `eval_set_id` 未登记抛 `SetNotRegistered`；带 `score` 必须绑定已登记集合（`:303-312`）；
  - `is_risky` 由 `tools.get(tool)` 派生（未声明工具 → `ToolNotDeclared`，`:315-316`）；`status` 由 `gate_allowed` 派生为 `完成/中止`（`:319-321`）；
  - 校验 `question_type/step_kind`（`:324-327`）；`eval_set_role=="确认"` 时 `step_kind` 必须是 `一次性确认`（`:330-333`）；
  - 留出集确认：先 `counters.exhausted(content_key)` 检查（超限拒绝），在所有校验完成后计算 `rec_hash`，再 `counters.bump(key)`（`:336-345`）。
- `make_comparison_record`：`eval_set_role` 只允许 `择优`，来自判据查表（`:350-368`）。
- `make_window_record`：`outcome` 只允许 `生效/中止`；`standing_count` 非负 int（非 bool）；`生效` 必须 `standing_count==0`，`中止` 必须 `>0`；`closed_at >= opened_at`（`:371-391`）。
- `make_change_record`：`change_hash/field_path/old_value/new_value` 必须 str，新旧值相同拒绝，`proposed_at` 必须有限非负（`:439-454`）——**未要求由引擎/权威时钟提供**。
- `make_objection_record`：字段齐备即可入链，`evidence_hash` 非 str 转 `""`（在 `PublicWindow.submit` 里），成立与否由窗口判定（`:457-468`）。
- `make_observation_record`：4 个哈希参数必须 64 位小写 hex；`prediction_error ∈ [0,1]`；预测/观测状态哈希相等 ⇒ 误差必须为 0.0，不等 ⇒ 不得为 0.0；`exec_ok` 真 bool；`observed_at` 有限非负（`:471-503`）。
- `make_termination_record`：`termination_id/reason/triggered_by/final_head` 非空 str；`final_length` 非负 int（非 bool）；`terminated_at` 有限非负；`class_a_path ∈ CLASS_A_PATHS`（`:506-525`）。
- 创世记录 `make_genesis/parse_genesis`：必须是结构化 JSON，字段恰为 `fingerprint` 与非负有限数 `lower_bound`；非结构化旧式指纹不得开公开窗口（`:402-429`）。
- `_no_dup_pairs`：JSON 重复键拒绝（`:394-399`），用于导入和外部文件解析。

**哈希链 `Ledger`【事实】**：
- `_CHAIN_KEYS = ("prev_hash","chain_hash","rec_hash")`（`:546`）；`_KINDS` 定义 7 类（`:549-552`）。
- `append`（`:574-594`）：要求含 `rec_hash`；按精确字段集匹配记录种类；谱系终止后拒绝 `_POST_TERM_FORBIDDEN`（留痕/候选比较/观测/变更/终止，`:531,584-585`）；`prev = 上一条 chain_hash` 或创世串；终止记录必须与当前长度/链头一致（`:587-589`）；写入 `prev_hash` 与 `chain_hash = digest({"prev": prev, "rec": rec_hash})`（`:590-593`）。
- `verify`（`:596-643`）：重放整条链：检查 `prev_hash` 接续、字段集精确匹配、终止后续写禁令；对 `窗口/变更/观测/终止` 重新调用构造器检查内部自洽，并额外校验终止记录的 `final_length/final_head` 与位置/前驱一致；重算 `digest(body) == rec_hash`、重算链哈希。**不重跑** `留痕/候选比较/反对` 的构造校验（`:614-633`）。
- `head`（`:645-646`）、`of_kind`（`:648-652`）、`to_json`（`:654-656`）、`from_json`（`:658-674`）：导入不重算哈希（避免掩盖篡改），要求使用前 `verify()`。

**插件与钉住【事实】**：
- `Plugin` 身份 = `name@version#content_hash[:12]`，`content_hash` 覆盖 name/version/kind/payload（`:679-707`）；`PluginRegistry` 多版本并存、同 pid 幂等（`:715-739`）；`Pin` 存 `name -> pid`，`resolve` 校验已钉住、已注册、名字一致、pid 一致（`:742-770`）。

### 1.3 `silicon_core/judgment.py`：类型化判断与固化

**职责**：把概率判断固化为带哈希、阈值、裁决结果的确定性产物，裁决链只引用 `product_hash`。

- `Choice(question_id, options, picked, prob)`：`picked ∈ options`，否则 `EnumViolation`；`prob ∈ [0,1]`（`:21-33`）。
- `Score(question_id, value, prob, unit="1")`：仅约束 `prob ∈ [0,1]`（`:36-46`）；**`value` 未校验有限性**。
- `Noul`：明确弃权（`:49-58`）。
- `FrozenJudgment`（`:61-88`）：`content` 用 `MappingProxyType` 包装（防改字典内容）；`reference()` 返回 `product_hash`；`verify()` 用相同 body 重算 `digest` 比对（`:81-88`）。
- `freeze(j, *, threshold)`（`:91-140`）：
  - 仅接受 Choice/Score/Noul，否则 `CoreError`；`threshold` 必填且 `[0,1]`（`:120-123`）；
  - `passed = prob >= threshold`；但 `Noul` 强制 `passed=False`、`verdict="弃权"`（`:124-128`）；未达阈值则 `verdict="未达阈值"`（`:129-130`）；
  - body 覆盖 `question_type/question_id/content/threshold/verdict/passed` 后哈希（`:132-140`）。

**机制角色**：把“概率判断→阈值裁决”固定成可复算哈希；`Session.step_once` 用 `criterion.threshold_of(question_id)` 派生阈值，阈值未登记直接拒（`session.py:187-191`）。

### 1.4 `silicon_core/criterion.py`：判据插件

**职责**：用版本化插件取代“判据不可修改”：三集合（选择/留出/校准）与评分函数随版本走，会话钉住版本；留出集身份与计数键由内容派生，跨名称/角色/版本稳定。

- `EvalSet(name, role, items, scorer)`（`:20-46`）：
  - `set_id = digest({"role": role, "items": sorted(items)})`，**不含名称**（`:29-35`，防改名重置计数/身份）；
  - `content_key = digest({"items": sorted(items)})`，**只含用例内容**（`:37-43`，计数键跨版本/跨角色/跨重新创世稳定）；
  - `score(sample)` 调用插件自带的 Python callable（`:45-46`）。
- `EvalCounters(limit, used)`（`:49-69`）：`bump/exhausted`；`carry_over(other)` 按 `max` 合并（`:66-69`）——**代码中仅测试调用，会话未调用**。
- `CriterionPlugin`（`:72-172`）：
  - `__post_init__` 记录 `_pid_at_creation`（`as_plugin().pid`，`:91`）；强制槽位-角色绑定：`selection.role=="择优"`、`holdout.role=="确认"`、`calibration.role=="标定"`（`:94-98`）；三集合**按用例集合求交**两两不相交（`:102-110`）；
  - `unchanged()`：重算当前 `as_plugin().pid` 与创建时比对，防同对象中途改阈值/载荷（`:112-118`）；
  - `threshold_of(qid)`：未登记返回 `None`（调用方必须显式处理，`:120-125`）；
  - `role_of(set_id)`：仅接受精确 `str`（拒绝子类），按三集合 `set_id` 查角色（`:127-134`）；
  - `as_plugin()` 载荷含三集合 `role/items/set_id/content_key`、`resolution`、`thresholds`、`holdout_limit`（`:136-155`）——**不含 scorer 与 counters.used**；
  - `min_detectable(n_tasks)`：表内取值，表外取“最小可检出提升最大”的最严档，未标定返回 None（`:157-163`）；
  - `confirm_once(sample)`：检查 `counters.exhausted(holdout.content_key)`，未超限则 `bump` 并返回 `holdout.score(sample)`（`:165-172`）——**只动内存计数器，不写链、不写外部计数日志、不应用阈值**。
- `DataCriterion`（`:184-253`）：无评分代码的数据化判据，供进程外服务端从签名产物重建：
  - `from_artifact`（`:200-223`）：仅检查 `criterion` 存在、`payload.sets` 恰为三槽、每槽字段恰为 `{role, items, set_id, content_key}`、`thresholds` 为 dict、`holdout_limit` 非负 int、`name/version` 为 str；**不校验** 角色枚举、槽位角色绑定、用例不相交、`set_id/content_key` 与 `items` 的一致性、`thresholds` 值域；
  - `unchanged()`：`canonical(payload)` 与建立时快照比对（`:228-230`）；
  - `holdout` 属性返回 holdout 槽的 `SetRef`（`:232-235`）；`role_of` 仅按 `set_id` 匹配（`:237-244`）；`as_plugin` 原样返回 `payload` 以保持指纹一致（`:249-253`）。

### 1.5 `silicon_core/governance.py`：机械闸门、预算、公开窗口

**沙箱谱系【事实】**：
- `SandboxTier`：`NATIVE=1, REVIEW_MODEL=2, RULES=3, STEP_LIMIT=4, NONE=5`（`:24-33`）。
- `allows_class_a(tier)`：拒绝 bool/非 int；返回 `tier in (1,2,3,4)`（`:35-43`）——即第 1–4 档允许 A 类不可逆动作，第 5 档及任何其他 int（如 0、6）返回 False。

**机械钩子【事实】**：
- `HookResult(allow, reason)`：`allow` 必须真 bool（`:48-57`）。
- `Hooks(pre_tool_use, stop)`（`:60-109`）：
  - `gate(action)`：action 缺 `is_risky` 或非 bool → 拒绝（fail-closed）；`is_risky=False` 直接放行；`is_risky=True` 时钩子缺失 → 拒绝；钩子抛任何异常 → 拒绝；返回值必须是 `HookResult` 本体且 `allow` 真 bool（`:74-97`）；
  - `may_stop(state)`：`stop` 缺失/异常/返回值非法 → 返回 `HookResult(False, ...)`“不放行”（`:99-109`）。
- `BudgetGuard(ledger, max_budget)`（`:112-145`）：`max_budget` 非负有限非 bool；`spent()` 遍历链上 `留痕`，对有限数值非 bool 的 `cost` 累加（**未排除负数**，`:125-131`）；`check(action)` 取 `action.get("cost", 0.0)`，校验有限非负非 bool，再比较 `spent()+next_cost > max_budget`（`:133-145`）。
- `compose_hooks(*guards, stop=None)`（`:148-164`）：AND 合取；无 guard → 拒绝；子钩子非法返回 → 拒绝；任一拒绝立即返回；异常向上抛到 `Hooks.gate` 的 try 转为拒绝。

**反对与公开窗口【事实】**：
- `Objection`（`:169-188`）：`is_wellformed` 检查字段非空（不含 evidence_hash）；`has_evidence` 要求 `evidence_hash` 为 64 位小写 hex。
- `PublicWindow(ledger, change_hash)`（`:191-325`）：
  - 必须能从链上找到 `变更` 记录（`change_hash` 匹配），否则 `CoreError`（`:204-210`）；
  - `change_fields = tuple(sorted({r["field_path"] for r in changes}))`；`lower_bound` 从 `parse_genesis(ledger.genesis)` 读取；`opened_at = min(r["proposed_at"] for r in changes)`（`:211-217`）——**全部来自链上变更记录，但 `proposed_at` 是提案方写入值**；
  - `__setattr__/__delattr__` 保护锚字段与 `closed_at/outcome`（`:202,222-232`）；
  - `_evidence_on_chain`（`:234-247`）：只承认 `留痕`、`候选比较`、`观测` 三类链上记录的 `rec_hash` 作为证据；反对/窗口记录自身不能当证据；无账本一律不成立；
  - `_objections_from`（`:249-258`）：从链上读回该 `change_hash` 的全部反对（不读内存列表）；
  - `_is_standing`（`:260-265`）：结构齐备 ∧ 证据形如哈希 ∧ 证据在链上 ∧ 归属本变更 ∧ `field_path ∈ change_fields`；
  - `submit(obj)`（`:267-274`）：反对即入链；字段不全也入链留痕（`evidence_hash` 非 str 转 `""`），返回是否成立；
  - `standing()`（`:276-279`）：以链上记录重新计算成立反对；
  - `close(now)`（`:281-301`）：校验 `lower_bound/opened_at/now` 有限，未重复关闭，`now - opened_at >= lower_bound`；否则抛 `CoreError`；随后设 `closed_at/outcome`（有成立反对→“中止”，否则“生效”），追加 `窗口` 记录；
  - `replay(ledger=None)`（`:303-325`）：先 `led.verify()`；必须存在 `窗口` 记录与 `变更` 记录；对每条记录的 `effective` 判定：若记录 `outcome=="生效"` 且当前链上存在成立反对 → 返回 `(False, field_path)`；否则 `(True, None)`。

### 1.6 `silicon_core/session.py`：会话、每步裁决与闭环

**数据结构**：`StepOutcome(turn, step, action, allowed, reason, frozen, rec_hash)`（`:30-38`）；`Session` 字段：`session_id, criterion, ledger, tools, hooks, sandbox_tier=3(RULES), turn, step, pin, trust, anchor_log, counter_log`（`:41-62`）。

**冻结与初始化【事实】**：
- `_FROZEN = ("criterion","tools","authority","trust","ledger","hooks","sandbox_tier","counter_log","_judgments")`（`:65-66`）；`__setattr__/__delattr__` 阻止已存在字段替换/删除（`:68-76`）——**注意 `anchor_log` 与 `pin` 不在其中**（见 F4）。
- `__post_init__`（`:78-100`）：判据必须 `CriterionPlugin` 或 `DataCriterion` 本体；工具表必须 `ToolRegistry` 本体；账本必须 `Ledger` 或 `SQLiteLedgerStore` 本体；`counter_log` 若给必须 `HoldoutCounterLog` 本体；**建立时先 `ledger.verify()`**；`pin = Pin(session_id)` 并钉住当前判据插件 pid；`authority = Authority._mint(criterion, tools)`；`_judgments={}`；若有 `trust` 则立即 `trust.check`；`_resync_counters()`。

**每步完整性【事实】**：
- `_assert_intact`（`:103-111`）：`criterion.unchanged()`；实时 `criterion.as_plugin().pid == pin.pins[criterion.name]`；若有 `trust` 重新 `trust.check`；`_resync_counters()`。
- `_assert_active`（`:113-117`）：先 `_assert_intact()`，再检查 `ledger.is_terminated()`，终止即拒。
- `_resync_counters`（`:119-135`）：从链上统计 `eval_set_role=="确认"` 且 `eval_set_id==holdout.set_id` 的记录数（SQLite 用 `count_holdout` 索引查询，内存遍历 `留痕`），与 `counter_log.count_of(holdout.content_key)` 取最大；**只增不减**地写入 `criterion.counters.used[content_key]`。
- `_auto_anchor`（`:137-146`）：`anchor_log` 非 None 时调用 `anchor_log.append(...)`，写入 session_id、criterion_pid、`signed=trust is not None`、`pubkey_fp`、`terminated`；**`anchor_log is None` 则静默不锚**。
- `_commit_record`（`:148-168`）：拒收派生字段；`judgment_hash` 必须命中本会话 `_judgments` 登记；`question_id/choice` 必须与固化产物一致；调用 `make_record`；`ledger.append`；若为确认记录且 `counter_log` 存在则 `counter_log.record(content_key, used[key], ...)`；`_auto_anchor()`。

**`step_once` 主流程（`:177-254`）【事实】**：
1. 拒绝 `action` 自带 `is_risky/eval_set_role/status`（`:180-182`）；`_assert_active()`（`:184`）；
2. `qid = judgment.question_id`；`threshold = criterion.threshold_of(qid)`，未登记抛 `CoreError`（`:187-190`）；`freeze(judgment, threshold)`（`:191`）；`fj.verify()` 后再放入 `_judgments`（`:193-195`）；
3. 若 `not fj.passed`（未达阈值或 Noul 弃权）：写一条 `gate_allowed=False` 留痕并返回 `allowed=False`（`:198-211`）；
4. 取工具声明（未声明 → `ToolNotDeclared`，`:213-214`）；若 `decl.is_irreversible` 且 `not SandboxTier.allows_class_a(sandbox_tier)` → 写中止留痕并返回拒绝（`:216-231`）；
5. 构造 `gate_input = {**action, "is_risky": is_risky}`；若 action 无 `cost` 则补 `cost` 参数；调用 `hooks.gate(gate_input)`（`:233-237`）；
6. 若 `is_risky`，钩子执行后再次 `_assert_active()`（防钩子中途改判据/终止，`:239-241`）；
7. `_commit_record(..., gate_allowed=gate.allow, ...)`，以 `gate.allow` 派生 `status`，`self.step=step` 后返回 `StepOutcome`（`:243-254`）。

**其他入口【事实】**：
- `record_comparison`（`:257-263`）：`_assert_active` → `make_comparison_record` → append → auto anchor。
- `record_observation`（`:266-301`）：`_assert_active`；`action_rec_hash` 必须在账本中且是 `留痕` 记录；原裁决 `status != "完成"` 时禁止 `exec_ok=True`；同一 `action_rec_hash` 只允许一条观测（SQLite 用 `has_observation_for` 索引，内存扫描）；`make_observation_record` → append → auto anchor。
- `terminate`（`:304-338`）：`_assert_active`；非 `"外部终止"` 的 A 类路径要求 `allows_class_a(sandbox_tier)`；`final_head=ledger.head()`、`final_length=len(...)`；`make_termination_record` → append → `_auto_anchor(terminated=True)`；可选 `write_termination_marker`。
- `may_stop`（`:340-341`）；`anchor`（`:344-351`）：`_assert_intact` 后写锚。
- `run_loop`（`:354-376`）：`for turn in range(max_turns)` 重置 `step=0`，逐项 `step_once`；遇到 `verdict=="不启动"` 或 `not allowed` 提前返回；每 turn 末尾 `if not session.may_stop(...): return outcomes`。

### 1.7 `silicon_core/storage.py`：SQLite WAL 持久化账本

**职责**：纯标准库 SQLite 追加账本，解决内存 `Ledger` 随步数线性增长及 O(N) 扫描问题；接口与 `Ledger` 对齐，`to_json()` 与 `Ledger.to_json()` 一致，兼容 `verify_ledger.py`。

**结构与机制【事实】**：
- 表：`meta(k,v)`；`ledger_records(seq PK, kind, rec_hash, prev_hash, chain_hash, eval_set_id, eval_set_role, change_hash, action_rec_hash, payload_json)`（`:34-58`）；索引覆盖 `kind`、`rec_hash`、`change_hash`、`(kind,eval_set_role,eval_set_id)`、`(kind,action_rec_hash)`。
- 连接：`timeout=2.0, isolation_level=None`；`PRAGMA journal_mode=WAL`、`synchronous=FULL`、`foreign_keys=ON`（`:75-80`）。
- `_init_schema`（`:83-101`）：新库必须提供非空 genesis；已有库打开时 genesis 不一致拒绝。
- `_run_write`（`:107-131`）：`BEGIN IMMEDIATE` + 线程锁 + 对 `locked/busy` 的 `OperationalError` 最多 10 次、10–80ms 抖动重试。
- 读取：`records` 返回解析后的副本列表（拒绝重复键 JSON，`:133-149`）；`head`（`:156-161`）、`is_terminated`（`:163-168`）、`find_rec_hash`（`:170-178`）、`has_observation_for`（`:180-188`）、`count_holdout`（`:190-198`，依赖索引列）、`of_kind`（`:200-208`）。
- `append`（`:210-251`）：要求 `rec_hash`；字段集匹配一类；事务内检查终止后禁写、计算 `seq`/`prev`、终止记录 `final_length/final_head` 校验、生成 `prev_hash/chain_hash` 并插入（同时写入索引列）。
- `verify`（`:253-299`）：检查 `seq` 连续、解析 payload、`prev_hash` 一致、字段集/`kind` 列一致、终止后禁写、对窗/变更/观测/终止重跑构造器及终止 `final_length/final_head`、重算 `rec_hash`/`chain_hash` 与列比对。**不校验 4 个索引列**（见 F3）。
- `to_ledger`（`:301-302`）、`to_json`（`:304-305`）、`from_json`（`:307-335`：导入不重算哈希、目标非空拒绝、未知种类可导入等待 verify 检出）、`close`（`:337-345`：PASSIVE checkpoint + close）。

### 1.8 `silicon_core/trust.py`：进程外信任原语

**职责**：把判据/工具表签名、链头/长度锚定、跨创世留出集计数、终止标记移出进程。

- `find_openssl`（`:52-66`）：`SILICON_OPENSSL_BIN` → PATH → Windows 常见 Git/OpenSSL 路径；找不到抛 `TrustError`。
- 产物：`criterion_artifact` 返回 `{pid, name, version, payload}`（仅判据载荷，不含评分代码）；`tools_artifact` 返回 `[name, risk, permission_level]` 列表；`session_artifact` 合并二者（`:71-86`）。
- `sign` / `verify_signature`（`:91-131`）：`openssl pkeyutl -sign/-verify -rawin`，签名 base64；验签 base64 严格校验，畸形/失败返回 False（fail-closed）；子进程调用**无 timeout**。
- `TrustRoot`（`:134-157`）：构造时验签一次；记录公钥文件 SHA-256 为 `pubkey_fp`；`check(criterion, tools)` **每次重新验签**（每次都会起 openssl 子进程），再逐字比较 `canonical(session_artifact(criterion, tools)) == canonical(self.artifact)`；不覆盖评分代码与计数器状态。
- `AnchorLog`（`:170-281`）：JSONL 只追加锚文件，每行 `{seq, prev, head, length, session_id, criterion_pid, signed, pubkey_fp, [terminated], anchor_hash}`；`_broken` 校验锚自身哈希链、`prev` 接续、`seq` 连续、`length` 为 int（`:201-215`）；`append` 先校验锚链、要求 `len(recs) >= last.length`（只拒绝变短；**同长度不比较 head**），生成下一锚条（`:217-251`）；`verify` 要求非空、锚链完好、全文件 `pubkey_fp` 去重集合大小 ≤1、`ledger.verify()` 通过、每条锚的 `length <= 当前链长` 且其前缀链头与锚 `head` 一致、末条锚 `length == 当前链长` 且 `head == ledger.head()`（`:253-281`）。
- `HoldoutCounterLog`（`:286-390`）：JSONL 只追加计数日志；锚定起点 `holdout-counter-log-v1`；每条 `{seq, prev, content_key, count, genesis_hash, session_id, entry_hash}`；`verify` 校验哈希链、`seq` 连续、`content_key` 为 64 位 str、`count` 正整数且对同一 key 严格递增（`:322-345`）；`count_of` 先 verify（失败 fail-closed）再取该 key 最大 count（`:347-356`）；`record` 校验参数、verify、要求 `new_count > cur` 后追加（`:358-390`）——**读-改-写无锁**。
- `write_termination_marker`（`:395-421`）：写入 `genesis_hash`、终止字段、`term_rec_hash`、`pubkey_fp`、`destruction_completeness_verifiable=False`、`marker_hash`；用 `"w"` 覆盖写；仓库无配套验签/校验函数。

### 1.9 `silicon_core/remote.py`、`remote_server.py`：进程外账本与闸门

**职责**：运维方启动独立服务，持有账本、判据载荷、工具表、钩子、信任根、计数日志；客户端只持有产物与签名，提交判断数据与动作请求，不能直接写记录。

**服务端 `_Server`（`:101-265`）【事实】**：
- 构造时可给 `operator_config` 即锁定配置；`handle` 的 `config` 操作仅在未锁定时接受，否则拒绝（`:124-129`）。
- `attach`（`:130-159`）：要求已配置；`TrustRoot(cfg.pubkey, artifact, sig)` 验签；`DataCriterion.from_artifact` 重建判据；`_tools_from_artifact` 重建工具表；按 `cfg.ledger_db` 选 `SQLiteLedgerStore` 或内存 `Ledger`；创建 `Session`（带 trust、anchor_log、counter_log、hooks、sandbox_tier）；已 attach 后拒绝升级。
- 其余 op：`step`（`build_judgment` 还原 Choice/Score/Noul → `session.step_once` → 返回 outcome 与上一条记录去链字段，`:162-175`）；`observe`（`:176-186`）；`compare`（`:187-192`）；`propose_change`（`:193-204`，先 `_assert_active`）；`window_open/window_object/window_close/window_replay`（`:205-236`，**未调用 `_assert_active`**）；`terminate`（`:237-246`）；`may_stop`（`:247-251`）；`verify`（`:252-258`）；`export`（`:259-260`）；`anchor`（`:261-264`）。
- `serve_stdio`（`:268-287`）：逐行 JSON 服务，异常转 `{ok:false,error}`；单 `_Server` 直到结束。
- `serve_tcp` / `_TCPHandler`（`:290-318`）：`ThreadingTCPServer`；**每个 TCP 连接在 `handle` 中新建 `_Server`**（`:298-300`）。
- `hooks_from_spec`（`:44-60`）：运维方配置生成钩子规则（`deny_tools` 拒绝名单、可选 `max_budget` BudgetGuard、`stop` 恒返回允许）；不接受客户端代码。
- `build_judgment`（`:63-79`）：把客户端 JSON 还原为类型化判断，固化在服务端完成。
- `_tools_from_artifact`（`:82-92`）：从签名产物重建工具注册表。

**客户端 `RemoteSession`（`:321-477`）【事实】**：
- 两种构造：本地子进程模式把 `config` 写临时文件（`mkstemp`），用 `sys.executable remote_server.py --config <tmp>` 拉起（`:344-358`），然后发 `attach`；TCP 模式 `connect_tcp(host, port, artifact, sig, ...)`（`:362-369`）。
- `_req`（`:371-380`）：逐行 JSON 同步请求；响应 `ok=false` 抛 `CoreError`。
- 封装 `step/observe/compare/propose_change/window_open/window_object/window_close/window_replay/terminate/may_stop/verify/export/close`（`:382-477`）。
- `close` 关闭句柄/等待子进程/清理临时配置（`:453-477`）。

**`remote_server.py`（入口）**：`--config` 读入 JSON 作为 `operator_config`；`--tcp host:port` 必须配合 `--config` 调用 `serve_tcp`；否则走 `serve_stdio(operator_config=op_cfg)`（`remote_server.py:32-57`）。**无 `--config` 时 `op_cfg=None`**，首条客户端 `config` 请求可设置全部服务端配置（含 `pubkey/genesis/ledger_db/anchor` 路径）。

### 1.10 `verify_ledger.py` 与 `probe.py`

- `verify_ledger.py`（70 行）：支持 `.json`（`Ledger.from_json`）或 `.db/.sqlite/.sqlite3`（`SQLiteLedgerStore(path)`，`:21-25`）；参数 `[ledger] [anchor.jsonl] [--counter-log counters.jsonl]`（`:28-41`）；依次验证账本链、锚（若给出）、跨创世计数日志（若给出），全部通过退出 0，否则 1（`:45-69`）。**不检查终止标记文件，也不把计数日志的计数与链上留出集确认数交叉核对**。
- `probe.py`（257 行）：对 `make_record`/窗口/签名/会话冻结/锚/观测/计数日志/终止/远端配置/记忆免疫印记等 14 组攻击做断言，要求抛出指定异常类型（`expect` 区分假阳性，`:66-81`）；汇总 `拦住 n / total`，全拦住退出 0（`:256-257`）。当前 `expect/report` 共 18 次计数（README 中“13 条/18 条”混用）。

---

## 2. 依赖关系与调用流

### 2.1 模块依赖（单向）

```text
                       +-----------------------------------+
                       | silicon_core/__init__.py          |
                       | canonical/digest, 枚举, 7 类记录   |
                       | make_*, Ledger, Authority,        |
                       | ToolDecl/ToolRegistry, Plugin/Pin |
                       +----+--------+---------+----------+
                            ^        ^         ^
             +--------------+   +----+----+    +--------------------+
             |                  |         |                         |
      judgment.py         criterion.py  governance.py           storage.py
      (freeze)            (三集合/插件/ (Hooks/SandboxTier/     (SQLiteLedgerStore)
             ^             DataCriterion) PublicWindow/BudgetGuard)      ^
             |                  ^         ^                            |
             +------------------+---------+----------------------------+
                                |
              +-----------------+------------------+
              |        session.py (Session/run_loop) |<------ trust.py
              |  依赖 criterion/governance/judgment/ |   (TrustRoot, AnchorLog,
              |  storage/trust/__init__              |    HoldoutCounterLog, marker)
              +-----------------+------------------+
                                ^
                      remote.py (_Server, RemoteSession,
                                 hooks_from_spec, build_judgment)
                                ^
                      remote_server.py (--config / --tcp)
                                ^
        verify_ledger.py --> __init__.Ledger + storage + trust
        probe.py ---------> core/* + remote + silicon_world.memory.ImmuneImprint
```

【事实】导入关系可由各文件 import 段核对：`criterion.py:15`、`judgment.py:13`、`governance.py:13-14`、`storage.py:24-30`、`session.py:14-25`、`trust.py:29`、`remote.py:25-36`、`verify_ledger.py:16-18`、`remote_server.py:29`、`probe.py:6-19`。

### 2.2 单步裁决调用流（`Session.step_once`）

```text
调用方
  |  judgment(Choice/Score/Noul), action{name,tool,cost?,eval_set_id?,score?,step_kind?},
  |  cost=..., duration=...
  v
Session.step_once
  |-- 拒收 action 中的 is_risky/eval_set_role/status            (session.py:180-182)
  |-- _assert_active:
  |     |-- criterion.unchanged()（重算 as_plugin().pid）        (session.py:105)
  |     |-- criterion.as_plugin().pid == pin.pins[name]          (session.py:107-108)
  |     |-- trust.check()（若配置：重新 openssl 验签+逐字比对产物）(session.py:109-110)
  |     |-- _resync_counters(): max(链上确认数, counter_log, 内存 used) 只增 (session.py:119-135)
  |     \-- ledger.is_terminated() → 拒绝                       (session.py:116-117)
  |-- threshold = criterion.threshold_of(qid)（未登记 → CoreError）(session.py:187-191)
  |-- fj = freeze(judgment, threshold); fj.verify(); _judgments[hash]=fj (session.py:191-195)
  |-- if not fj.passed (未达阈值/弃权): _commit_record(gate_allowed=False) → 中止留痕 (198-211)
  |-- decl = tools.get(tool)（未声明 → ToolNotDeclared）          (213-214)
  |-- if 不可逆 且 !SandboxTier.allows_class_a(tier): 中止留痕     (216-231)
  |-- gate_input = {**action, is_risky: decl.is_risky, cost: action.cost 或 cost}
  |   gate = hooks.gate(gate_input)                              (233-237)
  |       |-- 缺/非 bool is_risky → deny
  |       |-- risky 且 pre_tool_use=None/异常/非法返回 → deny
  |       \-- 否则 hook 返回 allow
  |-- if is_risky: 再 _assert_active()（钩子可能改状态）          (239-241)
  \-- _commit_record(gate_allowed=gate.allow):
        |-- judgment_hash ∈ _judgments 且 qid/choice 与冻结核对   (session.py:152-158)
        |-- make_record(authority, **kw):
        |     |-- _check_supplied（必填/派生/封闭字段）           (__init__.py:247-261)
        |     |-- gate_allowed 真 bool；judgment_hash 64hex      (285-293)
        |     |-- tool=None 规则；eval_set_role=role_of(sid)；score 须绑定登记集合 (296-316)
        |     |-- is_risky=tools.get 派生；status=gate_allowed 派生 (315-321)
        |     |-- 枚举/step_kind 校验；holdout 仅限“一次性确认”    (324-333)
        |     \-- holdout 计数检查 → rec_hash → bump             (336-345)
        |-- ledger.append(rec): prev_hash + chain_hash 计算写入    (__init__.py:574-594 / storage.py:210-251)
        |-- 若 role==确认 且 counter_log: counter_log.record(...)  (session.py:161-166)
        \-- _auto_anchor(): anchor_log.append(...)（若 anchor_log 非 None）(session.py:137-146)
```

### 2.3 进程外（远端）调用流

```text
RemoteSession(artifact, sig, config|--tcp)                 _Server (operator_config)
   |                                                              |
   | 本地模式: temp config -> subprocess remote_server.py --config |
   | TCP 模式: connect_tcp(host,port)                             |
   |---- {"op":"attach", artifact, sig, session_id} -----------> handle(attach)
   |                                                              |-- 若 cfg 为空/未锁：拒绝/需先配置
   |                                                              |-- TrustRoot(cfg.pubkey, artifact, sig) 验签
   |                                                              |-- DataCriterion.from_artifact(artifact)
   |                                                              |-- _tools_from_artifact(artifact)
   |                                                              |-- 打开 Ledger / SQLiteLedgerStore(cfg.genesis)
   |                                                              |-- Session(..., hooks_from_spec(cfg.gate))
   |<--- {ok, criterion_pid, sandbox_tier} ----------------------|
   |---- {"op":"step", judgment(data), action, cost} -----------> build_judgment
   |                                                              |-- session.step_once(...)
   |                                                              |-- ledger.records[-1]（全量读取）
   |<--- {ok, outcome, record(去 prev/chain)} -------------------|
   |---- {"op":"observe"/"compare"/"propose_change"/...} --------> 对应 Session / PublicWindow 调用
   |---- {"op":"verify"/"export"/"anchor"/"terminate"/...} ------> ...
```

### 2.4 公开窗口与终止流

```text
变更入链: make_change_record(change_hash, field_path, old_value, new_value, proposed_at)
          -> ledger.append("变更")

PublicWindow(ledger, change_hash)
  |-- 读取链上所有该 change_hash 的“变更”
  |-- change_fields = {field_path...}
  |-- lower_bound = parse_genesis(ledger.genesis)["lower_bound"]
  |-- opened_at = min(proposed_at)
  |
  |-- submit(Objection) -> make_objection_record -> ledger.append("反对")
  |                       -> _is_standing(...) -> 返回 bool
  |-- standing() -> 链上反对过滤 _is_standing
  \-- close(now): 要求 now - opened_at >= lower_bound
        -> closed_at=now; outcome = "中止" if standing else "生效"
        -> ledger.append(make_window_record(...))
  replay(ledger):
     ledger.verify() -> 找该 change 的窗口记录/变更记录
        -> 对每条 outcome=="生效" 若存在成立反对则 (False, change_hash?)
        -> 否则 (True, None)
```

```text
Session.terminate(class_a_path...)
  |-- _assert_active()
  |-- if class_a_path != "外部终止": 要求 allows_class_a(sandbox_tier)
  |-- final_head=ledger.head(); final_length=len(ledger)
  |-- make_termination_record -> ledger.append("终止")
  |-- _auto_anchor(terminated=True)
  \-- 若 marker_path: write_termination_marker(path, rec, genesis, pubkey_fp)
```

---

## 3. 代码级发现：问题、风险、局限与可疑实现

### 3.1 严重度总表

| ID | 严重度 | 问题摘要 | 证据等级 | 状态/触发条件 |
|---|---|---|---|---|
| F1 | 高 | 公开窗口 `proposed_at` 可回填 + `now` 由调用方给，可零等待关闭窗口 | A（复现） | 任意 `propose_change`/`PublicWindow` 调用 |
| F2 | 高 | `BudgetGuard` 与记录 `cost` 来源不一致且 `cost` 无校验，负成本可压低累计花费绕过预算 | A（复现） | 直接 `step_once` 或远端 `step` 传 `action.cost` 与独立 `cost` 不同；`run_loop` 路径不触发 |
| F3 | 高 | SQLite `verify()` 不校验 4 个索引列；篡改后可重置留出集计数且 `verify_ledger.py` 仍报文“通过” | A（复现） | 能直接 UPDATE `ledger_records` 列；威胁模型称 DB 写权限者可整体删库，但“verify 检出/第三方复算”的承诺在此不成立 |
| F4 | 中 | `Session.anchor_log` 不在 `_FROZEN`，可在会话中途置 `None` 静默停用自动锚定 | A（复现） | 任何持有 Session 对象的本地代码/集成错误 |
| F5 | 中 | `run_loop` 对 `may_stop` 的布尔语义反转（禁止停止→停止；允许停止→继续） | A（复现） | `max_turns > 1` 且配置 stop 钩子；现有自检均用默认 `max_turns=1`，未覆盖 |
| F6 | 中 | 终止后仍可追加 `反对`/`窗口` 记录（`_POST_TERM_FORBIDDEN` 漏两类；远端窗口操作不查终止态） | A（复现） | 终止后调用 `PublicWindow` 或远端 `window_object/window_close/window_open` |
| F7 | 中 | `DataCriterion.from_artifact` 无语义校验；畸形签名产物可让留出集角色变为“择优”绕过隔离 | A（解析/签名复现） | 需维护者密钥签出畸形产物，或本地 `trust=None` 直接构造 `DataCriterion` |
| F8 | 中 | TCP 服务既每连接新建 `_Server`（无 `ledger_db` 时重连得到空账本），多次连接向同一锚文件追加冲突锚条 | A（复现） | `serve_tcp` 且未配 `ledger_db` 或多客户端/重连 |
| F9 | 中 | Windows 下 `RemoteSession` stdio 子进程无显式 UTF-8 编码；`-X utf8` 时 3 项远程自检失败、探针在攻击 13 崩溃 | A（复现，环境相关） | Windows 平台 + 父进程 UTF-8 模式/子进程默认码页不一致 |
| F10 | 中低 | `replay` 不校验窗口期时长/记录内容与派生值；预置 0 秒“生效”窗口记录可通过 `verify` 与 `replay` | A（复现） | 直接 `ledger.append(make_window_record(...))` 或绕过 `PublicWindow.close` 的调用方 |
| F11 | 中低 | 反对无时间/窗口归属字段，窗口关闭后的“迟到反对”会永久使 replay 失败，且无真正自动回退执行 | A（probe 复现 + 代码直读） | 任何人对已生效窗口补交带链上记录哈希的反对；CHARTER 说设计允许但“窗口期内”未强制 |
| F12 | 低中 | `HoldoutCounterLog` 前缀截断可通过 `verify()`；计数日志只自校验、不与链上确认数交叉核对 | A（复现） | 对计数日志有写权限者可回退到较早合法前缀（结合新创世重置额度） |
| F13 | 低中 | 运维/信任边界缺口：无 `--config` 时首客户端可设 pubkey；TCP 无认证/TLS；终止标记可被覆盖且无校验函数；`openssl` 子进程无超时 | A（代码直读） | 按 README 裸跑 `remote_server.py`、绑定非回环、或依赖终止标记可信时 |
| F14 | 中（性能） | 每步仍有多处 O(N)/全量读取：远端 `records[-1]`、`AnchorLog.append` 读全账本、内存 `Ledger.is_terminated` 每次扫全链、`_judgments` 无界增长 | D（代码复杂度推断，未做基准） | 长时运行/大账本；SQLite 规模收益被部分抵消 |
| F15 | 低 | `verify` 不重跑留痕/候选比较/反对的构造规则；链校验只证明哈希完整，不证明规则合规 | A（直读 + 复现） | 第三方把 `verify_ledger.py` 当规则审计时会高估承诺 |
| F16 | 中（架构） | 判据评分函数不进入 `Session.step_once` 裁决链；`score` 由调用方提供；`confirm_once` 链外计数与 `carry_over` 死代码 | A（直读） | 任何期望 L0 自动执行留出集评分/一次确认的集成 |
| F17 | 低 | 部分记录字段类型校验不严：`cost/duration/turn/step` 未校验；`Score.value` 未校验有限；阈值/分辨率配置未校验值域 | A（直读） | 直接构造调用或异常输入；影响 F2 与记录质量 |
| F18 | 低 | `AnchorLog.append` 只拒绝长度变短，不拒绝同长度、不同链头的追加（与 F8 叠加后造成锚链自相矛盾） | A（直读 + F8 复现） | 链尾重写后同长度再锚，或并发/多连接锚定同一文件 |

### 3.2 详细发现（均含代码定位、触发条件、影响、反证/改判条件）

#### F1【高｜已复现】公开窗口时间回填：`proposed_at` 由提案方填写，`close(now)` 由调用方提供，可零等待生效

**代码证据（A）**：
```python
# silicon_core/governance.py:211-217
g = parse_genesis(ledger.genesis)
...
object.__setattr__(self, "lower_bound", g["lower_bound"])
object.__setattr__(self, "opened_at", min(r["proposed_at"] for r in changes))
```
```python
# silicon_core/__init__.py:451-452
if not _finite_nonneg(rec["proposed_at"]):
    raise EnumViolation("proposed_at 必须是非负有限数")
```
```python
# silicon_core/remote.py:195-201（客户端可直接传 proposed_at）
rec = make_change_record(
    change_hash=req.get("change_hash"),
    field_path=req.get("field_path"),
    old_value=req.get("old_value"),
    new_value=req.get("new_value"),
    proposed_at=req.get("proposed_at"),
)
```
**复现输出（A）**：创世 `lower_bound=3600`，变更 `proposed_at=0`，`PublicWindow.opened_at` 派生为 `0.0`；立即 `close(now=3600.0)` 返回 `生效`，`led.verify()` 为 `(True, None)`。
**触发条件**：提案方在 `make_change_record`/远端 `propose_change` 中把 `proposed_at` 设为 `≤ now - lower_bound`（例如 0），随后调用 `PublicWindow.close(now=opened_at+lower_bound)`；远端 `window_close` 的 `now` 也来自客户端（`remote.py:225-231`）。
**影响**：公开窗口的等待期形同虚设；任何变更可由提案方自己立刻关闭为“生效”。与 `CHARTER.md:80`“起止由引擎从入链 ts 派生，**提案方不得填写**”直接冲突。
**最强反例/改判条件**：若集成方在调用 `propose_change` 前强制用受信任服务端时钟写入 `proposed_at`（且拒绝客户端指定），并且 `window_close` 使用同一受信任时钟，则本缺陷不触发；但核心目前不提供该约束（`make_change_record` 只收调用方给的数字）。测试 `tests/test_core.py:1576-1585` 只验证 `opened_at` 取 `min(proposed_at)`，未验证 `proposed_at` 的写入者可信。

#### F2【高｜已复现】`BudgetGuard` 成本口径不一致 + `cost` 无校验：负成本记录使累计花费变负，预算形同虚设

**代码证据（A）**：
```python
# silicon_core/session.py:233-237
is_risky = bool(decl.is_risky) if decl is not None else False
gate_input = {**action, "is_risky": is_risky}
if "cost" not in gate_input:
    gate_input["cost"] = cost
gate = self.hooks.gate(gate_input)
```
```python
# silicon_core/session.py:198-206 / 243-251（记录使用独立的 cost 形参）
... cost=cost, gate_allowed=False, ...
```
```python
# silicon_core/governance.py:125-131（spent() 累加负数）
for r in self._ledger.of_kind("留痕"):
    c = r.get("cost", 0.0)
    if isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c):
        total += float(c)
```
`make_record` 的 `_check_supplied`/字段校验不检查 `cost` 类型/符号（`__init__.py:247-261,264-347`）。
**复现输出（A）**：`BudgetGuard(max_budget=1.0)`；第 1 步 `action={"cost":0}`、`cost=-1000.0` → 放行，记录 `cost=-1000.0`；第 2 步 `action.cost=500`、`cost=500.0` → `spent()=-500`，判定“预算充足”放行（`reason=预算充足（已用 -1000.000000 / 1.000000）`）。
**触发条件**：直接调用 `Session.step_once` 或远端 `step`，使 `action.cost` 与 `cost` 参数不一致；典型为 `action.cost=0`、`cost=-N`（第 1 步放行并写入负成本），之后任意步的花费被负余额抵消。`run_loop` 路径把 `cost` 直接取自 `action.cost`（`session.py:367-368`），因此该路径不触发此不一致，但负值仍会被 `make_record` 接受（`action.cost=-50` 时 `BudgetGuard.check` 会先拒绝，除非绕过 BudgetGuard）。
**影响**：预算熔断可被绕过；链上出现负成本/非数值成本使 `spent()` 低估或忽略（字符串、NaN 被 `isinstance+isfinite` 条件跳过），财务/资源核算失真。远端服务 `step` 直接转发 `action` 与 `cost`（`remote.py:162-169`），客户端可触发。
**最强反例/改判条件**：若所有调用都经 `run_loop` 且 `make_record` 拒绝负/非数值 `cost`，或 `BudgetGuard` 从记录反算而非信任参数，则不触发；目前两者都未做。

#### F3【高｜已复现】`SQLiteLedgerStore.verify()` 漏校验索引列：列篡改不被检出、额度可被重置、第三方复算误报通过

**代码证据（A）**：
```python
# silicon_core/storage.py:256-258（verify 只选 6 列）
rows = self._conn.execute(
    "SELECT seq, kind, rec_hash, prev_hash, chain_hash, payload_json "
    "FROM ledger_records ORDER BY seq ASC"
).fetchall()
```
`verify` 后续只检查 payload 内的 `prev_hash/kind/rec_hash/chain_hash` 与对应列（`:269-297`），**从不读取或比对** `eval_set_id / eval_set_role / change_hash / action_rec_hash` 四列；但以下查询完全依赖这些列：
```python
# silicon_core/storage.py:193-197
"SELECT COUNT(*) FROM ledger_records "
"WHERE kind = '留痕' AND eval_set_role = '确认' AND eval_set_id = ?",
```
```python
# silicon_core/storage.py:184-187（重复观测检查依赖 action_rec_hash 列）
"SELECT 1 FROM ledger_records WHERE kind = '观测' AND action_rec_hash = ? LIMIT 1"
```
**复现输出（A）**：写入 1 条留出集确认记录后 `verify=(True,None)`、`count_holdout=1`；外部 SQLite 直接 `UPDATE ledger_records SET eval_set_role='择优', eval_set_id='tampered' WHERE seq=0` 后：`store.verify()` 仍为 `(True, None)`、`count_holdout=0`；`python -X utf8 verify_ledger.py <db>` **exit=0，输出“账本链校验: 完好（1 条记录，已终止=False）| 结论: 通过”**；新会话（同库，`limit=1`）调用留出集确认被放行，额度由 1 重置为 0。
**触发条件**：对 `ledger_records` 的索引列有 SQL 写权限（本地 DB 文件写权限、SQLite 注入/工具误操作、或从不可信存储恢复）；无需改 `payload_json` 与哈希列。
**影响**：留出集确认上限跨会话可被重置（与 A30/v4.1“跨创世/换账本不得重置”目标相悖）；重复观测检查可被规避；`verify()` 注释声称“列一致性”（`storage.py:254`）不成立；`verify_ledger.py` 作为第三方复算工具会把被篡改账本报“通过”。注意：`THREAT_MODEL.md:313` 已声明“持有数据库文件写权限的一方仍可整体删库，必须配合外部锚副本”——在外部锚存在时 `AnchorLog.verify` 按 `length/head` 仍可能通过（因为链哈希列未变），所以该缺口仍具实际意义；改判条件：若规定 DB 写权限完全可信且仅通过 `payload_json` 运算、不复用索引列，则影响降级。
**修复方向**：`verify` 读取并校验四个索引列与 payload 派生值一致（或干脆不持久化派生列，计数改从 payload/JSON 抽取），并在 `count_holdout` 前可选 verify。

#### F4【中｜已复现】`Session.anchor_log` 未纳入 `_FROZEN`，可在会话中途静默停用自动锚定

**代码证据（A）**：
```python
# silicon_core/session.py:60, 65-66
anchor_log: Optional[AnchorLog] = None
...
_FROZEN = ("criterion", "tools", "authority", "trust", "ledger", "hooks",
           "sandbox_tier", "counter_log", "_judgments")
```
```python
# silicon_core/session.py:137-146
def _auto_anchor(self, *, terminated: bool = False) -> None:
    if self.anchor_log is not None:
        self.anchor_log.append(...)
```
**复现输出（A）**：带 `anchor_log` 的会话 step1 后锚文件 1 条；执行 `s3.anchor_log = None` 成功；step2 后锚文件仍 1 条（无新增，无报错）。
**触发条件**：本地持有 Session 对象；直接赋值/误配置 `anchor_log=None`，或构造后延迟设置；另外 `pin` 也不在 `_FROZEN`（`:65-66`，`:94-95` 在 `__post_init__` 重建为普通属性），在无 `trust` 时 `object.__setattr__` 换判据 + 同步改 `pin.pins` 可绕过 `_assert_intact`（与文档已列天花板一致；有 `trust` 时被 `TrustRoot.check` 拦住）。
**影响**：`_auto_anchor` 静默跳过，不抛错也不写入“未锚定”标记；`remote` 服务端由运维方构造不受客户端改，但本地集成若误设为 None，外部锚定保证全部失效；与 `THREAT_MODEL.md:295` 对进程外服务端“每条记录后自动锚定”的预期在本地路径不一致。
**改判条件**：若所有使用方都只在构造参数给 `anchor_log` 且不再赋值，影响受限；仍建议加入 `_FROZEN` 或将 None 视为“启动时决定且不可变”。

#### F5【中｜已复现】`run_loop` 的 `may_stop` 布尔语义反转

**代码证据（A）**：
```python
# silicon_core/governance.py:99-102
def may_stop(self, state):
    """停止前闸门。fail-closed。"""
    if self.stop is None:
        return HookResult(False, "停止钩子缺失 → fail-closed，不放行")
```
```python
# silicon_core/session.py:374-375
if not session.may_stop({"turn": turn, "outcomes": len(outcomes)}):
    return outcomes
```
```python
# silicon_core/remote.py:60（hooks_from_spec）
return compose_hooks(*guards, stop=lambda st: HookResult(True, "允许停止"))
```
**复现输出（A）**：`max_turns=3`、单步 `steps`：`stop→False（"禁止停止"）` 只执行 1 个 turn（outcomes=1，last turn=0）；`stop→True（"允许停止"）` 执行 3 个 turn（outcomes=3，last turn=2）。
**触发条件**：`run_loop(..., max_turns>1)` 且 `Hooks.stop` 有返回；现有测试中的 `run_loop` 调用（`tests/test_core.py:526,726,738`）均未传 `max_turns`（默认 1），故该反转被掩盖；`tests/test_core.py:913-916` 只验证 `Hooks(stop=lambda st: True).may_stop({})` 返回 `allow=False`（裸 True 非法），未测 `run_loop` 语义。
**影响**：名为“停止前闸门”的 allow/deny 被反向使用：明确拒绝停止反而让循环终止；允许停止反而继续跑更多 turn。若该钩子用于“防止提前停止 / 继续执行前的安全检查”，策略会反向执行；远端 `hooks_from_spec` 恒返回允许停止，在 `max_turns>1` 时会一直运行到轮数上限（若调用 `run_loop`；远端本身无 run_loop）。
**改判条件**：若设计意图实际是“may_stop=True 表示允许继续”，那么应改名与改注释并修正 `Hooks.may_stop` 缺失时 fail-closed 的说明；否则 `run_loop` 条件应取反。

#### F6【中｜已复现】终止后仍可写入反对/窗口记录，且远端窗口操作不检查 `_assert_active`

**代码证据（A）**：
```python
# silicon_core/__init__.py:531
_POST_TERM_FORBIDDEN = frozenset({"留痕", "候选比较", "观测", "变更", "终止"})
```
```python
# silicon_core/governance.py:267-273（submit 直接 append，不检查终止）
self.ledger.append(make_objection_record(...))
```
```python
# silicon_core/remote.py:205-231（window_open/window_object/window_close 都不调用 _assert_active）
if op == "window_open":
    ch = req.get("change_hash")
    w = PublicWindow(self.session.ledger, ch)
...
if op == "window_object":
...
    self.session._auto_anchor()
```
对比 `propose_change` 在 `remote.py:193-194` 调用了 `self.session._assert_active()`。
**复现输出（A）**：构造留痕 + 变更后 `terminate(class_a_path="外部终止")`，链长 3；随后新建 `PublicWindow`、`submit` 成立反对（`standing=True`）、`close(now=10)` 返回“中止”；链长变 5，`led.verify() == (True, None)`，`led.is_terminated() is True`。
**触发条件**：在终止之后对终止前已入链的 `change_hash` 调用 `PublicWindow`（本地或远端 `window_open/window_object/window_close`）；或者任何持有账本的代码直接 `ledger.append` 一条 `反对`/`窗口` 记录（`Ledger.append` 放过这两类）。
**影响**：与 `CHARTER.md:172`“不可逆封存”及测试 `tests/test_core.py:1804-1837` 标题“终止后禁止续写”不符——测试只检查了 `step_once`。终止后新增窗口记录还使 `_auto_anchor()` 用默认 `terminated=False` 追加锚条（`session.py:137-146`；`terminate` 才传 `terminated=True`），锚记录的 `terminated` 字段可能与实际链状态不一致。
**改判条件**：若设计明确允许“终止后仍可补交反对/窗口”作为审计补救，应写入宪章并让 `is_terminated` 语义区分“不可裁决”与“不可追加”；否则应将 `反对`/`窗口` 加入 `_POST_TERM_FORBIDDEN` 或让 `PublicWindow`/远端窗口操作调用 `_assert_active()`。

#### F7【中｜已复现】`DataCriterion.from_artifact` 只做存在性校验；畸形签名产物/本地 `DataCriterion` 可绕过留出集隔离

**代码证据（A）**：
```python
# silicon_core/criterion.py:200-223（摘要）
crit = artifact.get("criterion") ...
payload = crit.get("payload")
sets = payload.get("sets") ...
if not isinstance(sets, dict) or set(sets) != {"selection", "holdout", "calibration"}:
    raise CoreError("判据载荷缺三个集合")
for slot, s in sets.items():
    if not isinstance(s, dict) or set(s) != {"role", "items", "set_id", "content_key"}:
        raise CoreError("集合 %s 的字段集非法" % slot)
thresholds = payload.get("thresholds"); limit = payload.get("holdout_limit")
if not isinstance(thresholds, dict) or type(limit) is not int or limit < 0: ...
```
**未检查**：`role ∈ EVAL_ROLES` 及槽位绑定；`items` 为 string 列表；三集合用例不相交；`set_id == digest({"role": role, "items": sorted(items)})`；`content_key == digest({"items": sorted(items)})`；`thresholds` 的值为 `[0,1]` 数值。`role_of` 只按 `set_id` 字符串匹配（`:237-244`）；`make_record` 只在 `eval_set_role=="确认"` 时限制 `step_kind`（`__init__.py:330-333`）；会话只接受类型本体而未要求 `trust` 必填（`session.py:79-81,98-99`）。
**复现输出（A）**：
- `from_artifact` 接受 `holdout.role="择优"`，且 `role_of(holdout.set_id)` 返回 `"择优"`；
- `from_artifact` 接受 selection 与 holdout 的 `items` 均为 `["a"]`（相交）；
- 用临时 ed25519 密钥对“holdout 角色改为择优且 `pid` 同步重算”的产物签名：`TrustRoot` 接受、`Session` 建立成功，`step_once` 以 `eval_set_id=holdout.set_id, score=0.99, step_kind="候选比较"` 写入成功，记录 `eval_set_role="择优"`——留出集得分进入候选比较。
**触发条件**：远端模式需要维护者密钥签出畸形产物（正常 `CriterionPlugin.__post_init__` 会拒绝畸形角色/相交，因此需要签名流程被绕过、版本缺陷或恶意维护者）；本地模式 `Session(..., trust=None)` 可直接构造 `DataCriterion` 传入，无需签名即可绕过全部三集合角色校验。
**影响**：一旦成功，留出集隔离（第二次核心承诺）失效；`_resync_counters` 按 `eval_set_role=="确认"` 与 `holdout.set_id` 计数，角色被改后确认计数也不会被链上统计。也说明外层 `TrustRoot` 只验“签名一致”而不验“语义合法”。
**改判条件**：若签名流程严格只签 `CriterionPlugin.as_plugin()` 且 `Session/remote` 强制 `trust` 非空并使用规范化产物，则远端前置很难满足；但核心解析器自身仍缺 fail-closed 语义校验，建议补上。

#### F8【中｜已复现】TCP 服务每连接新建 `_Server`：无持久 DB 时重连丢状态，并污染锚文件

**代码证据（A）**：
```python
# silicon_core/remote.py:298-301
class _TCPHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        server = _Server(operator_config=self.server.operator_config)
```
**复现输出（A）**：`serve_tcp` 配置（无 `ledger_db`，有 `anchor`）；conn1 `step` 后 `verify()` 返回 `(True, None, 1)`、锚文件 1 条；conn1 关闭后 conn2 `verify()` 返回 `(True, None, 0)`（新空账本）；conn2 执行 `step` 后 `verify()` 返回 `(True, None, 1)`、锚文件变 2 条；`AnchorLog(anchor).verify(conn2导出的账本)` 返回 `(False, "锚条 seq=0 与链前缀不符（已锚定部分被改写）")`。
**触发条件**：以 `serve_tcp` 模式运行且 `cfg` 未配置 `ledger_db`，存在断线重连/多客户端；配置了 `ledger_db` 时会共享 DB，但每个连接仍有独立 `_Server._windows`、`TrustRoot`、Session 对象（`_windows` 仅内存，跨连接丢失；`anchor_log` 追加仍可能因并发/同长度不同头冲突）。
**影响**：轻量部署若按默认内存账本起 TCP 守护，客户端重连即失去此前全部裁决记录；同一锚文件被不同谱系/不同连接交叉写入冲突锚条，事后再用 `verify_ledger.py` 复算会失败；也说明 `verify` 测试套件只覆盖单连接（`tests/test_core.py:1853-1893`）。
**改判条件**：若运维配置强制 `ledger_db` 且服务端只让单客户端长连接，影响降为“多连接状态不共享”；根治需把 `_Server` 放到 `_TCPServer` 级别共享并加互斥，或禁止多连接/要求持久化。

#### F9【中｜已复现，环境相关】Windows 下 `RemoteSession` stdio 子进程未显式指定 UTF-8，导致远程自检/探针失败

**代码证据（A）**：
```python
# silicon_core/remote.py:352-356
self._proc = subprocess.Popen(
    [python or sys.executable, os.path.join(root, "remote_server.py"),
     "--config", cfg_path],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
)
```
父进程以 `text=True` 默认 locale 编码通信，且未传 `-X utf8` 给子进程；子进程 `remote_server.py:57` 调 `serve_stdio(sys.stdin, sys.stdout, ...)` 使用控制台默认编码。Windows 中文环境下父进程开启 `-X utf8` 时，父子编码不一致。
**复现输出（A）**：
- `python -X utf8 tests/test_core.py` → 失败 3 项：`【v4.0】进程外账本：记录由服务端派生，客户端没有账本与授权对象`、`【v4.0】客户端自报派生字段被服务端拒绝`、`【v4.1】进程外服务端锁定运维方配置后，拒绝客户端发送 op='config'`，错误均为 `CoreError: 账本服务拒绝: UnicodeEncodeError: 'utf-8' codec can't encode character '\udcae' in position ...: surrogates not allowed`。
- `python -X utf8 probe.py` → 在攻击 13（`_rs = RemoteSession(...)`，`probe.py:242-250`）处抛同样 `UnicodeEncodeError` 退出。
- `PYTHONUTF8=1 python tests/test_core.py` → `全部通过`（exit 0）；`PYTHONUTF8=1 python probe.py` → `拦住 18 / 18`（exit 0）。
- 直接 `python tests/test_core.py`（无 `-X utf8`，GBK 控制台）→ 运行完 138 项后打印 `✓` 时 `UnicodeEncodeError: 'gbk' codec...`（exit 1）。
**触发条件**：Windows 平台上父/子进程编码设置不一致（README 未要求 `PYTHONUTF8=1`）；Linux UTF-8 环境通常不触发。
**影响**：README 的 `python3 tests/test_core.py`/`python3 probe.py` 在 Windows 上不能可靠跑绿；stdio 模式的 `RemoteSession` 在 UTF-8 环境下无法 attach；CI 跨平台稳定性受损。修复：`Popen(..., encoding="utf-8")`、子进程参数加 `-X utf8`、`serve_stdio` 显式用 UTF-8 包装，或文档注明环境要求。

#### F10【中低｜已复现】`replay` 不验证窗口时长/记录派生一致性；手工预置 0 秒“生效”窗口可通过 `verify` 与 `replay`

**代码证据（A）**：
```python
# silicon_core/governance.py:303-325（replay 核心）
recorded = [r for r in led.of_kind("窗口")
            if type(r.get("change_hash")) is str
            and r["change_hash"] == self.change_hash]
...
for r in recorded:
    standing = [o for o in objections if self._is_standing(o, led, fields)]
    if r.get("outcome") == "生效" and standing:
        return False, standing[0].field_path
return True, None
```
`replay` 未检查：`closed_at - opened_at >= lower_bound`、窗口记录中的 `change_fields/opened_at/closed_at` 是否与链上变更派生值一致、`standing_count` 是否与实际成立反对数相等、`outcome=="中止"` 是否合理。
**复现输出（A）**：创世 `lower_bound=3600`，变更 `proposed_at=0`；直接 `ledger.append(make_window_record(change_hash="H1", change_fields=["th.x"], opened_at=0.0, closed_at=0.0, standing_count=0, outcome="生效"))`；`led.verify() == (True, None)`，`PublicWindow(led,"H1").replay() == (True, None)`（0 秒窗口合法通过）。
**触发条件**：任何可写账本/导入账本的调用方绕过 `PublicWindow.close` 直接构造窗口记录；或不同版本的 `PublicWindow.close` 逻辑被改；对第三方复算而言，导入 JSON 中预置的窗口记录也会被接受。
**影响**：`verify` 与 `replay` 不能作为“窗口期合规”的独立证明；只要存在其他途径入链（`Ledger.append` 公开），窗口期约束只在 `PublicWindow.close` 这一条路径上成立。改判条件：若第三方只以 `PublicWindow.close` 产生的账本为输入且信任生成方，可减轻；但“可复算”承诺应覆盖时长。

#### F11【中低｜已复现（probe 攻击 6）】反对无时间戳：窗口关闭后的迟到反对会永久使 `replay` 失败，且核心不执行实际“自动回退”

**代码证据（A）**：`PublicWindow._objections_from`（`governance.py:249-258`）只按 `change_hash` 过滤，不看提交发生于 `closed_at` 之前或之后；`make_objection_record`（`__init__.py:457-468`）字段集无时间戳；`Objection`（`governance.py:169-188`）亦无时间。
**复现/已有探针输出（A）**：`probe.py:112-122`——“窗口 `close(now=10.0)` 生效后，再 `submit` 带链上留痕哈希的反对，`replay()` 返回 `(False, "th.x")`”，被计为“拦住 事后补交反对的漏检”。
**影响**：一方面符合“漏检回退”的保守检测；另一方面任何人可在窗口生效后补交一份引用任意链上留痕/候选比较/观测哈希的反对（`field_path` 取自窗口 `change_fields`），使该变更的 `replay` 永久返回 False；反对记录无 timestamp 使第三方无法区分“窗口期内”与“窗口期后”。此外，核心仅返回 `(False, where)`，没有自动状态回滚代码；`CHARTER.md:86` 的“自动回退”在 L0 中只是检测信号，执行需上层实现。`THREAT_MODEL.md:269` 将 A24“迟到证据”列为设计允许，但 `CHARTER.md:81` 又写“窗口期内任何一方可提交”。改判条件：若产品规范明确“迟到证据也算漏检”并接受该 DoS 面，则仅需文档统一；否则需给反对增加入链时间/窗口关联并在 `replay` 中过滤窗口期外提交。

#### F12【低中｜已复现】`HoldoutCounterLog` 前缀截断可通过 `verify()`；`verify_ledger.py` 不把外部计数与链上确认数交叉核对

**代码证据（A）**：`HoldoutCounterLog.verify`（`trust.py:322-345`）从 `_GENESIS` 重放当前文件，只证明“当前存在的行”自洽且同 key 严格递增；不保存期望长度/末条锚。`verify_ledger.py:54-57` 仅调用 `HoldoutCounterLog(counter_path).verify()`。
**复现输出（A）**：同 key 记 `count=1`、`count=2` 两条 → `verify=(True,None)`、`count_of=2`；把文件截断为第一条 → `verify=(True,None)`、`count_of=1`。
**触发条件**：能修改计数日志文件；删除尾部较早的合法前缀截断（不是整文件删除）不会被自校验发现。
**影响**：若某留出集在旧创世下计数已达 2，攻击者/误操作把外部日志截回 1 后，新创世/新账本上的计数从 1 继续，额度被部分恢复；与 `THREAT_MODEL.md:314`“须由运维方或第三方持有副本，否则整体删除文件不可防”相比，前缀截断这一同样简单的文件操作未被点明。改判条件：若第三方持有只增的日志副本（含长度/锚）则可发现；核心可增加日志长度锚或至少让 `verify_ledger` 对比同一账本上 `count_holdout` 与日志 count（同创世快照时）。

#### F13【低中｜代码直读】运维/信任边界缺口

1. **无 `--config` 时首客户端可设定全部服务端配置**：`remote_server.py:38-41` `op_cfg=None` 若未给 `--config`；`serve_stdio` → `_Server.handle` 的 `config` 分支在 `self._config_locked` 为 False 时接受客户端发来的配置（`remote.py:124-129`），`_validate_config` 只检查含 `genesis/pubkey`（`remote.py:95-98`）。`README.md:136-138` 给出的裸命令 `python3 remote_server.py # 运维方启动；首条请求给出配置` 意味着按 README 操作时客户端可自选 `pubkey`（自签产物）、`ledger_db/anchor/counter_log/termination_marker` 路径（任意文件写/覆盖风险）。这是运维姿势与文档的矛盾，不是签名算法本身问题；使用 `--config` 时锁定，符合模块注释（`remote_server.py:3-20`）。
2. **TCP 无认证/TLS**：`serve_tcp` 直接用 `ThreadingTCPServer` + `_TCPHandler`（`remote.py:290-318`），不校验客户端身份；任何能连上端口并持有可用（已签名）产物的人都能 `attach`、`step`、甚至 `terminate`（`terminate` 无额外授权，配置的 `class_a_path="外部终止"` 任何档位可达）。默认示例绑 `127.0.0.1`（`remote_server.py:47-48`、`tests/test_core.py:1863`），若改绑外网风险高。
3. **外部终止标记无验证函数且覆盖写**：`write_termination_marker` 用 `open(path,"w")` 覆盖（`trust.py:420-421`）；`marker_hash` 是自哈希，未用维护者私钥签名；仓库没有 `verify_termination_marker`，`verify_ledger.py` 也不检查标记文件。文档已诚实声明“销毁彻底性不可验证”，但“标记存在性/内容完整性”也缺校验。
4. **openssl 子进程无超时**：`sign`/`verify_signature` 调用 `subprocess.run(..., capture_output=True)` 未设 `timeout`（`trust.py:100-101,126-128`）；`TrustRoot.check` 每步重验签（`trust.py:150-157`，由 `session.py:109-110` 每步调用），在 openssl 卡死时会阻塞会话。每步至少一次外部进程开销也较大。
5. **`AnchorLog.verify` 的 `pubkey_fp` 集合校验**（`trust.py:261-262`）：`len({e.get("pubkey_fp") for e in entries}) > 1` 会把 `None`（未签名会话锚条）与一个指纹字符串视为“两个指纹”，同一锚文件混用 signed/unsigned 会话时直接报“密钥被替换”；纯 unsigned 文件（全 None）可通过。这更像是保守策略的实现副作用（代码直读，未单独实测）。

#### F14【中｜代码直读，未做性能基准】规模/性能：SQLite 收益被每步全量读取抵消，`_judgments` 无界增长

【推断，D】依据代码结构：
- `remote.py:170`：每次 `step` 都执行 `self.session.ledger.records[-1]`，`SQLiteLedgerStore.records` 会 `SELECT payload_json FROM ledger_records ORDER BY seq ASC` 并逐行 `json.loads` 全部记录（`storage.py:142-149`）——O(N)/步。
- `session.py:137-146` + `trust.py:221-225`：`_auto_anchor` 每步调用 `AnchorLog.append`；`append` 每步重读整份锚文件 `entries()` 并调用 `ledger.records`（对 SQLite 即全表读取+解析）——O(N)/步，另有每步文件重写/追加。
- `__init__.py:561-563,584`：内存 `Ledger.append` 每次调用 `is_terminated()`，遍历全部记录 `of_kind("终止")`——N 次 append 合计 O(N²)。
- `session.py:125-127`：内存账本的 `_resync_counters` 每步扫描所有 `留痕`——O(N)/步；SQLite 用 `count_holdout` 索引查询规避了这部分。
- `session.py:97,195`：`_judgments` 保存每步完整 `FrozenJudgment` 对象且从不清理——内存随步数线性增长（与 `storage.py:4-6` 解决的内存增长问题同类，只是换到 `_judgments`）。
- `governance.py:125-131`：`BudgetGuard.spent` 每次检查遍历全部 `留痕`——O(N)/步（未做增量缓存）。
- `storage.py:4-6` 自述解决“内存占用线性膨胀、证据查找与留出集计数每步 O(N) 全量扫描”，确实为 `find_rec_hash/has_observation_for/count_holdout` 建了索引，但上述路径仍是线性；长跑世界模型需处理。建议：按 rec_hash 取单条、增量维护锚/花费/计数、限制 `_judgments` 为最小 `(question_id, verdict)` 或落盘。

#### F15【低｜直读+复现】链校验不重跑全部记录规则；`verify` ≠ 规则合规

**代码证据（A）**：`Ledger.verify`（`__init__.py:614-633`）与 `SQLiteLedgerStore.verify`（`storage.py:279-289`）仅对 `窗口/变更/观测/终止` 调构造器；`留痕/候选比较/反对` 只校验字段集+哈希重算。复现见 F2：`make_record` 接受 `cost=-50.0` 且生成自洽 `rec_hash`，该记录可写入账本并通过 `Ledger.verify()`。同理 `make_record` 未校验 `score` 类型、`turn/step` 类型；`make_comparison_record` 不校验字段值类型（`__init__.py:350-368`）。
**影响**：对第三方“复算工具”而言，`verify_ledger.py` 通过只证明链完整及四类记录内部自洽，不证明 `留痕` 的派生字段（`is_risky/status/eval_set_role`）当初由会话正确派生、不证明成本/评分类型合法。文档（`README.md:146`）描述为“先跑账本链校验（重算每条内容哈希），再跑锚与链的比对”基本准确，但若被当作规则审计需注意。改判条件：若只承诺“哈希完整/防篡改”而不承诺构造规则复算，则属设计边界；建议至少在 `verify` 中校验 `留痕` 的基本字段类型/枚举。

#### F16【中｜架构/文档边界】评分函数与一次确认未进入会话裁决链；`carry_over` 为死代码

**代码证据（A）**：
- `CriterionPlugin` 携带 `scorer`（`criterion.py:27,45-46`），`as_plugin` 载荷不包含 scorer（`:136-155`）；`DataCriterion` 明确“只由数据构成、无评分代码”（`:184-191`）。
- `Session.step_once`（`session.py:177-254`）只使用 `threshold_of/role_of/counters/holdout.content_key`；记录的 `score=action.get("score")`（`session.py:204,224,248`）完全来自调用方（远端即客户端，`remote.py:162-169`）；整个过程不调用任何 `EvalSet.score`。
- `CriterionPlugin.confirm_once`（`criterion.py:165-172`）只做本地 `counters.bump` 并调用 `holdout.score`，**不写链、不写 `counter_log`**；`Session._resync_counters` 取 `max(链计数, counter_log, 内存used)`，因此本地 `confirm_once` 消耗只存在于当前对象内存，新进程/新账本不继承（除非同 criterion 对象复用）。
- `EvalCounters.carry_over`（`criterion.py:66-69`）在 `silicon_core/` 无调用；`grep` 仅在 `tests/test_core.py:478` 出现；`Session` 的跨创世计数实际通过 `HoldoutCounterLog`（`session.py:128-135,161-166`）实现。
- `demo.py:101-105` 的“第 4 次被拒”演示演示的是 `crit.confirm_once`，不是 `Session.step_once` 的留出集确认；二者路径不同。
**影响**：若业务把“判据插件的评分函数”当作 L0 自动执行的可信评分，会遇到“核心只做阈值/角色/计数元数据，分数由调用方给”的现实；远端模式下客户端可自报任意 `score`（包括 `"一次性确认"` 的留出集得分），服务端不会重算。`confirm_once` 与链上计数双轨易造成计数口径不一致（本地 `confirm_once` 后未入链，重开进程丢失）。这与 `README.md:57,91`、`CHARTER.md:55-65` 对“留出集一次性确认/提升声明分数来源”的宣传存在落差（`THREAT_MODEL.md:83-89` 对签名不覆盖评分代码有部分说明，但未明说 `step_once` 不执行评分）。
**改判条件**：若设计定位就是“L0 只做可验证治理与记录、评分器由上层可信进程调用并以 `confirm_once`/分数形式提交”，则需在 README/CHARTER 明确，并让 `confirm_once` 与链/外部日志同步，或移除/整合该 API。

#### F17【低｜直读】字段类型/配置校验缺口

- `make_record` 不校验 `turn/step` 类型与范围、`duration/cost` 的类型/有限性、`score` 的类型/值域、`action` 的类型（`__init__.py:247-261,264-347`）；`cost` 影响 F2；`duration/score` 可在账本中写入任意值（包括 NaN/字符串），`verify` 不拦截（F15）。
- `Score.value` 未校验有限数（`judgment.py:36-46`）；`freeze` 会把 NaN 格式化为 `"nan"` verdict（`judgment.py:102-106`）。
- `CriterionPlugin.__post_init__` 不校验 `thresholds` 值域、`resolution` 形状、`items` 类型；`DataCriterion` 同（`criterion.py:89-110,200-223`）。
- `make_comparison_record` 仅校验 `eval_set_role` 与 `eval_set_id`，其余字段值类型全凭调用方（`__init__.py:350-368`）。
**影响**：异常/错误输入在构造期可能不被拦截，污染账本、“坏数据”进入阈值/评分语义；对 fail-closed 承诺是边缘削弱。改判条件：若所有调用方经过严格 schema 适配层，影响降低；建议在 `make_record` 增加有限非负数值校验等。

#### F18【低｜直读】`AnchorLog.append` 只要求长度不减，不要求同长度链头一致

**代码证据（A）**：`trust.py:231-234`
```python
if len(recs) < last_len:
    raise TrustError("链长度 %d 少于已锚定的 %d，拒绝锚定（尾部可能被截断）" ...)
prev, seq = last["anchor_hash"], last["seq"] + 1
```
没有比较 `recs[last_len-1]["chain_hash"] == last["head"]`。F8 复现显示两次独立会话在相同长度（1）写入不同链头时，`append` 接受并写入两条相互矛盾的锚（随后 `verify` 才报前缀不符）。若同一链重写已锚定的最后一条且长度不变，再 `append` 也会被接受（`AnchorLog.verify` 之后可检出，但追加动作未 fail-closed）。改判条件：若只把 `append` 当“记录日志”而非校验闸门，则检测交由 `verify`；建议在 `append` 中当 `len(recs) == last_len` 时要求 `ledger.head() == last["head"]`。

---

## 4. 与 README / CHARTER / THREAT_MODEL 声称的差异

### 4.1 实现度矩阵

| 声称/机制 | 代码现实 | 判定 | 证据 |
|---|---|---|---|
| 身份靠链、判据版本不参与身份 | `Ledger` 哈希链 + 结构化 genesis；判据仅作为插件载荷钉住，不进入 genesis 字段 | **已实现** | `__init__.py:535-674`；`session.py:94-95` |
| 判据是插件三层集合、会话钉住 | `CriterionPlugin` 三集合/角色/不相交/阈值/pid；`Session` 钉住当前判据 pid 并每步复核 `unchanged` | **已实现（主路径）**；评分函数不执行，见 F16 | `criterion.py:72-172`；`session.py:103-111` |
| 一次性确认、确认次数上限 K、内容哈希为键 | 链上 `留出集` 计数 + `make_record` bump；SQLite `count_holdout`；外部 `HoldoutCounterLog`（需显式传入） | **已实现（有条件）**；`confirm_once` 链外；SQLite 列篡改可重置见 F3 | `__init__.py:330-345`；`session.py:119-135,161-166`；`criterion.py:165-172` |
| 跨重新创世计数结转（CHARTER 第二条） | v4.1 新增 `HoldoutCounterLog`；需会话给 `counter_log`；文件名/文件可被截断见 F12 | **已实现但可选**；文档新旧矛盾 | `trust.py:286-390`；`session.py:62,128-135`；`THREAT_MODEL.md:273-276,302,314`；`README.md:163`；`CHARTER.md:65` |
| 放宽走公开窗口、无需批准 | `PublicWindow` 链上变更派生、反对即入链、成立集合求交、期满关闭写链、replay 检测 | **已实现**；时间可回填 F1、replay 不验时长 F10、迟到反对 F11、无实际自动回退 | `governance.py:191-325`；`CHARTER.md:71-90` |
| 机械钩子（pre_tool_use/stop）fail-closed | `Hooks.gate` 实现且自检；`Hooks.may_stop` 也 fail-closed，但 `run_loop` 语义反转 F5 | **部分实现/有缺陷** | `governance.py:60-109`；`session.py:374-375` |
| 沙箱谱系：第 5 档禁 A 类、1–4 档可 | `SandboxTier.allows_class_a` 严格按 1-4 档 True；`Session.step_once/terminate` 调用 | **已实现**；注意第 4 档“仅限制步数”也允许不可逆 A 类（按宪章表是允许的，但高 stakes 场景偏松） | `governance.py:24-43`；`session.py:216-231,304-318` |
| 派生字段不得自报 | `status/is_risky/eval_set_role` 及 `gate_allowed` 真 bool、`judgment_hash` 64hex 等在构造时强制 | **已实现** | `__init__.py:247-347`；`session.py:177-182` |
| 证据字段齐备才写得进去 | 7 类记录封闭字段集+构造校验；链 `verify` 重算 | **已实现（构造路径）**；`verify` 不重跑全部规则 F15 | `__init__.py:166-205,247-525,596-643` |
| 固化判断与阈值 | `judgment.freeze` 阈值必填、Noul 强制不通过、FrozenJudgment.verify；`Session` 登记 `_judgments` 并核对 qid/choice | **已实现** | `judgment.py:61-140`；`session.py:152-158,187-195` |
| 死亡必须可达 | `terminate` 写终止记录+锚+可选标记；外部终止任何档位可达；终止后拒绝 `step_once` | **部分实现**；终止后仍可写反对/窗口 F6；标记无校验 F13 | `session.py:304-338`；`__init__.py:531`；`trust.py:395-421` |
| 进程外边界：独立闸门/服务端 | `remote.py` + `remote_server.py` stdio/TCP；服务端持账本/钩子/信任根/判据；客户端只提交产物与判断数据 | **已实现但工程化缺口**：每连接新 `_Server` F8、Windows 编码 F9、无认证/TLS、README 裸跑可被客户端改配置 F13、评分不在服务端 F16 | `remote.py:101-477`；`remote_server.py`；`THREAT_MODEL.md:282-316` |
| 判据/工具表签名（ed25519） | `TrustRoot` 验签+逐字比对；`session.py` 每步 `trust.check`；只覆盖载荷/工具表，不含评分代码 | **已实现**（文档已明示不覆盖评分代码；每步起 openssl 进程代价） | `trust.py:134-157`；`session.py:109-110` |
| 链头与长度锚定 | `AnchorLog` 锚链+前缀比对+末条长度/头部校验；长度不减 | **已实现**；F8/F18 边角缺口 | `trust.py:170-281` |
| 第三方复算 | `verify_ledger.py` 支持 JSON/SQLite + 锚 + 计数日志 | **已实现**；不校验索引列 F3、不校验终止标记、计数日志不交叉核对 | `verify_ledger.py:21-69`；`storage.py:253-299` |
| 公开窗口的“自动回退” | `PublicWindow.replay` 只返回 `(bool, where)`；核心无自动回滚状态/变更代码 | **仅检测，未执行回退** | `governance.py:303-325` |
| “起止由引擎从入链 ts 派生，提案方不得填写” | `proposed_at` 由提案方写入；`opened_at=min(proposed_at)`；`now` 由调用方给 | **未实现（与文档相反）** | `governance.py:217,291`；`__init__.py:451`；`remote.py:195-201`；`CHARTER.md:80` |
| “留出集确认第 4 次被拒 / 留出集一次性确认” | `demo.py` 用 `confirm_once` 演示；`Session.step_once` 不调用 scorer，score 来自 action | **演示与主路径不同** | `demo.py:101-105`；`criterion.py:165-172`；`session.py:204,224,248` |
| 7 类记录 | `_KINDS` 含留痕/候选比较/窗口/反对/变更/观测/终止（7 类）；`CHARTER.md:176-188` 仍写“附：五类记录” | **代码 7 类，宪章表格过时** | `__init__.py:549-552`；`CHARTER.md:176-188`；`README.md:202` |
| 反对证据类型 | 代码允许 `留痕/候选比较/观测`；`CHARTER.md:81`、`README.md:162` 只写“裁决留痕或候选比较” | **代码多支持观测，文档未同步** | `governance.py:243`；`__init__.py:196-199` |

### 4.2 具体文档漂移/矛盾

1. **计数不一致**（B/A）：`README.md:11-12` badge 写“自检 153 项通过”“对抗探针 18/18”，`:34` 写“131 项自检 + 13 条对抗性探针”，`:81` 写“L0 核心 138 项自检”，`:112-113` 写“自检 131 项”“对抗性探针 13 条”，`:158` 写“131 项自检 + 13 条探针”，`:217` 写“L0 核心自检（138 项）”，`:219` 写“18 条对抗性探针”。本轮实测：`tests/test_core.py` 通过 138 项；`probe.py` 共 14 组攻击、18 次 `expect/report` 计数，输出“拦住 18 / 18”。建议统一为“138 项自检 + 18 条断言探针（14 组攻击）”。
2. **跨创世计数状态**：`README.md:163` 仍写“一处宪章要求尚未实现：跨重新创世的确认计数结转（需外部状态）”；`CHARTER.md:65` 写“已知缺口（第八轮红队指出，v2.0 未实现）……`carry_over` 从未被会话调用”；`THREAT_MODEL.md:273-276`、`:302` 同样写“未实现”；但 `THREAT_MODEL.md:314`（v4.1 表）写 `HoldoutCounterLog` 已补齐 A30，代码 `trust.py:286-390` 确已实现。**同文档内自相矛盾**。实际：实现但**可选且依赖外部日志留存**（F12）。
3. **远程服务启动方式**：`README.md:136-138` 演示 `python3 remote_server.py # 运维方启动；首条请求给出配置`，与 `remote_server.py:3-20` 模块说明“由运维方启动，`--config` 锁定配置后客户端协议不得修改”不一致；按 README 裸跑会使首客户端通过 `config` op 设定 pubkey/genesis/路径（F13）。`README.md:148` “仍未移出进程的只剩独立闸门进程”也是 v4.0 前的旧话（v4.0 已有 `remote.py`；`THREAT_MODEL.md:282-302`）。
4. **公开窗口时间来源**：`CHARTER.md:80` 说“起止由引擎从入链 ts 派生，提案方不得填写”，实际 `proposed_at` 由 `make_change_record` 调用方/远端客户端传入（F1）；`tests/test_core.py:1576-1585` 也只测了从 `proposed_at` 派生，没有防回填测试。
5. **记录类别与证据类型**：`CHARTER.md:176-188` 仍称“五类记录”，未列 v4.1 的 `观测` 与 `终止`；`CHARTER.md:81` 与 `README.md:162` 列证据为“裁决留痕或候选比较”，代码 `_evidence_on_chain` 还接受 `观测`（`governance.py:243`）。
6. **“自动回退”**：`CHARTER.md:86` 写“重放发现……→ 自动回退”，`README.md:101` 落地路线写“自动中止／生效／回退”；核心只提供 `replay()` 返回 `(False, where)`（`governance.py:303-325`），没有回退任何字段值/状态的实现。
7. **签名覆盖范围**：`README.md:129` 与 `THREAT_MODEL.md:83-89,199-204` 已明示“评分代码不在签名范围、按受信任插件代码对待”，这一条较诚实；但 `README.md:57,91,98` 仍以“判据插件（低含评分函数）”“留出集一次性确认”描述能力，未提醒 `Session.step_once` 不执行 scorer（F16）。
8. **探针/命令可复现性**：README 未写 `PYTHONUTF8=1` 或平台要求；在当前 Windows 环境不加环境变量直接跑 `tests/test_core.py` 会在打印 `✓` 时 GBK 编码失败，加 `-X utf8` 则远程 3 项失败（F9）。

---

## 5. 面向“垂直行业轻量世界模型”的复用与裁剪

> 前提【假设】：目标形态是单一垂直行业（如设备运维/工艺参数/现场巡检）的轻量世界模型——有显式状态 `WorldState`、预测→行动→观测闭环、有限工具集、单租户或小团队部署，追求可审计、低依赖、易运维，而非多敌手开源共创治理。若实际需要多租户/公开对抗，下述裁剪需保留对应防线。

### 5.1 可直接复用的资产（按优先级）

1. **`judgment.py` 类型化判断与 `freeze()`**：把业务决策统一成 `Choice/Score/Noul` + 阈值 + 哈希，裁决留痕只存 `product_hash`；直接可作为“预测置信度→是否放行执行”的审计基元。改造点：`threshold` 来自行业策略表而非全局 dict；`Score.value` 加有限性/单位校验；`Noul` 强制人工接管/停机。
2. **`Ledger` + 封闭记录字段集 + `canonical/digest` + `verify_ledger.py`（精简版）**：零依赖追加链+导出 JSON+第三方复算，适合合规审计/事故追溯。改造：只保留本行业需要的 3–4 类记录（建议：决策留痕、观测、变更、终止；若无需公开治理可去窗口/反对）；把字段类型和数值范围校验放进 `make_*` 和 `verify`（F15/F17）；用 SQLite 时务必修 F3 的列校验或干脆不存派生列。
3. **三集合纪律与留出集内容哈希计数（`criterion.py` 思想）**：对行业评测集（如故障样本按设备型号/工况分层）防止留出集被反复调参污染，很值得复用；只保留 `EvalSet` 的 `role/items/content_key` 与计数，不需要 `CriterionPlugin` 全部仪式。可把计数放 SQLite 单表（`content_key` 主键 + 计数 + 校验列），比独立 JSONL + openssl 更轻；若需外部可验证，定期导出带签名的快照而非每步追加。
4. **工具风险声明 + 机械钩子 + 沙箱档位（`ToolDecl/ToolRegistry/Hooks/SandboxTier`）**：把“读传感器/改参数/停机/阀门动作”映射为可逆/高风险/不可逆；不可逆动作必须有 `pre_tool_use` 钩子且 fail-closed。行业化改造：**收紧第 4 档**——对真实不可逆操作，仅“限制步数”不应视作足够沙箱（当前 `allows_class_a` 对 1–4 档一律放行，`governance.py:43`）；增加行业专用的第二人确认/硬件联锁/动作范围白名单，而不是只靠档位枚举。`hooks_from_spec` 的“运维配置只含数据规则”模式可直接借用。
5. **观测记录与预测误差闭环（`OBSERVATION_FIELDS`/`record_observation`）**：字段设计直接对应“预测状态→行动→观测状态→误差”；适合作为轻量世界模型记录层。改造：`prediction_error` 不应只校验“哈希不等⇒>0”，应换成行业可度量的归一化误差（温差/压力偏差/定位误差）并在服务端由真实观测计算；`prior/predicted/observed_state_hash` 应与 `silicon_world/state.py` 的状态哈希口径统一；`exec_ok` 需由实际执行器回执而非客户端自报（当前 `record_observation` 只禁止中止动作报 True，未验证执行结果）。
6. **SQLite WAL 账本（`storage.py`）**：单文件、零依赖、WAL+FULL 同步，适合边缘/现场单机；保留 `verify()` + `to_json()` 导出。改造见 F3；并注意 SQLite 写线程锁是实例内，若多进程写需更严格锁/WAL busy_timeout 与唯一写入者设计。
7. **信任原语的简化用法**：`ed25519` 产物签名适合“运维签发策略/工具清单版本”，但把 `TrustRoot.check` 从每步降到启动时+策略变更时；链头/长度锚定可按小时/每次会话结束锚到外部不可变存储（对象锁、只追加日志服务、或至少 Git/离线介质）；跨创世留出集计数用“带签名的计数快照”替代每步 JSONL；终止标记加签名与校验函数（F13）。

### 5.2 过度设计/可裁剪

| 部分 | 为何对轻量垂直场景偏重 | 建议 |
|---|---|---|
| 多层进程内防对手仪式：`_SEAL`/`Authority`、精确类型检查、`_FROZEN`、`__setattr__` 防护、`probe.py` 14 组攻击回归 | 文档自认只防诚实误用；单租户自有进程内这些守卫主要增加复杂度和维护成本（且仍有 F4/F5 等绕过面） | 保留基本不变量与字段校验；去掉 `Authority` 封印/`Pin.resolve`/`PluginRegistry` 等未进入主路径的仪式；把安全边界放在进程/权限隔离与签名策略上 |
| 公开窗口/replay/变更入链/反对 | 若行业场景无“公开社区可反对”的需求，整套窗口只是额外记录与时间语义负担（且时间源有 F1/F10/F11 缺口） | 单租户可改为“变更审批单 + 生效时间 + 回滚脚本”；若保留，修受信任时钟与窗口时长校验，并与实际变更执行器联动真正的回退 |
| 每步 `TrustRoot.check`（openssl 子进程）+ 每步 `AnchorLog.append`（读全文件+全账本+写盘） | 每步级外部密码学操作对高频世界模型循环（数十~数百步/任务）延迟与运维成本高（F14） | 启动时验签+缓存指纹；锚定按会话/批次/定时；签名覆盖策略与工具表即可 |
| `HoldoutCounterLog` 独立 JSONL（每步读全文件、`verify` 全量） | 单机场景可直接用 SQLite 计数表带约束/触发器；外部可选 | 用 DB 表 + 定期签名快照；去掉两份状态和 F12 的前缀截断面 |
| `remote.py` stdio/TCP 守护（含每连接新 `_Server`、无认证、行 JSON） | 轻量单机可同进程调用；若需要进程分离，应换成明确 RPC/消息总线或至少单服务共享状态 + 本地 token；当前实现反而引入 F8/F9/F13 | 单机优先同进程 + 定期导出可验证账本；若必须远程，修共享状态、认证、编码，或换成 Unix socket/本地 HTTP+token |
| `CriterionPlugin` 的 `resolution`/`min_detectable`/`Plugin`/`PluginRegistry`/`Pin.resolve` | 当前会话主路径只用到 `threshold_of/role_of/counters/unchanged/as_plugin`；其余多为演示/文档存在 | 保留三集合与阈值/计数；其余按需实现或删除 |
| 7 类记录全量 | 垂直场景通常不需要公开窗口/反对/候选比较全链 | 保留“决策留痕 + 观测 + 变更/策略版本 + 终止”即可；其余裁剪 |
| `DataCriterion` 双实现 | 仅在远端签名重建路径需要；本地多一套未校验入口（F7） | 若保留，补语义校验并作为唯一反序列化入口；否则本地统一用 `CriterionPlugin` |

### 5.3 具体改造点清单（文件:行号 → 建议）

1. **时间可信化**：`governance.py:217` 的 `opened_at` 不应取调用方 `proposed_at`；`make_change_record`（`__init__.py:439-454`）应显式接收/由服务端注入时间戳（如 `Session`/`_Server` 写入单调递增序列+墙钟），或 `PublicWindow` 从账本追加序号/服务端记录推导；`remote.py:193-204,225-231` 的 `proposed_at/now` 由服务端时钟生成；`PublicWindow.close` 用服务端时钟并增加窗口最长期限/期限自动状态机。回归测试：回填 `proposed_at=0` 不能提前关闭。
2. **成本/预算**：`make_record` 增加 `cost` 为有限非负数的校验并在派生时统一取 `gate_input` 同一值（`session.py:233-251`）；`BudgetGuard` 对负成本/非法值拒绝或忽略并告警；`step_once` 去掉 action.cost 与参数 cost 的双轨（统一由 `cost` 参数或 action 唯一来源）；`BudgetGuard.spent` 使用增量或按验证后的记录求和。
3. **SQLite 完整性**：`storage.py:253-299` 增加四列校验（读取并 `assert e.get(...) == col` 或从 payload 重算派生列），`count_holdout/has_observation_for` 前强制/缓存 verify；`from_json` 导入后不信任列；增加“列篡改 → verify 失败 / 新会话拒绝”的测试。另 `verify_ledger.py` 可提供 `--strict` 做规则级复核。
4. **会话不可变面**：`session.py:65-66` 把 `anchor_log`（以及若期望 `pin` 不可变）纳入冻结；`_auto_anchor` 失败/None 不应静默（启动时明确记录 `anchoring=off` 或抛错）；`pin` 修改应被 `_assert_intact` 防住（当前通过 `as_plugin().pid != pin.pins` 可被同步篡改，但有 `trust` 可兜底；可改存创建时不可变集合/hash）。
5. **`may_stop` 语义**：明确约定 `may_stop=True` 到底表示“允许停止”还是“允许继续”；若为“允许停止”，`session.py:374-375` 应在 hook 拒绝时继续下一 turn（或在拒绝时不提前返回并记录），并把 `hooks_from_spec` 的默认值改为语义正确；增加 `max_turns>1` 与 stop 钩子的测试。
6. **终止封存**：`__init__.py:531` 将 `反对`/`窗口` 纳入 `_POST_TERM_FORBIDDEN`（或明确允许仅审计补录并单列状态）；`PublicWindow` 构造/`submit/close` 检查 `ledger.is_terminated()`；`remote.py:205-231` 统一加 `_assert_active()`（窗口只读 replay 可另设）；`_auto_anchor` 在终止链上写入 `terminated=True`（按 `ledger.is_terminated()` 计算而非默认 False）。
7. **判据反序列化**：`criterion.py:200-223` 增加：三槽角色必须匹配 `择优/确认/标定` 且在 `EVAL_ROLES`；从 `items` 重算 `set_id`/`content_key` 并比对；items 必须 `list[str]`；三集合两两不相交；`thresholds` 值为 `[0,1]` 有限数；`holdout_limit` 为非负 int（已查）；验证 `artifact.criterion.pid == DataCriterion.as_plugin().pid`（`TrustRoot.check` 已间接查）；`Session` 若 `criterion` 是 `DataCriterion` 且 `trust is None`，应警告/拒绝（或仅允许 `CriterionPlugin` 本地使用）。
8. **评分/确认一致化**：决定 scorer 运行位置——远端服务端在 `DataCriterion` 场景下需把 declarative scorer 作为数据（如表达式/规则表/模型端点标识）签名覆盖，或接受“上层可信执行器提供 score”并明确边界；`Session.step_once` 若接收 `score` 应校验数值有限/范围并在拒绝步骤不再消耗留出集确认计数（当前 `make_record` 在所有分支 bump，见 `session.py:198-211` 与 `__init__.py:344-345`：未通过的确认也会扣额度；可评估是否只在真正执行确认时扣）；`confirm_once` 与链/外部日志统一或标记为本地预检 API；移除死代码 `carry_over` 或明确保留给适配器。
9. **TCP 服务**：`remote.py:290-318` 将 `_Server` 提升到 `_TCPServer` 共享（加锁/单 writer），或强制 `ledger_db` 必需并禁止多连接同时写；`_windows` 从链重建而非仅内存；`RemoteSession` `Popen` 增加 `encoding="utf-8"` 并给子进程 `-X utf8`（`remote.py:352-356`）；`serve_stdio` 显式 UTF-8；TCP 若监听非回环需 TLS/令牌鉴权。
10. **锚与计数日志**：`trust.py:231-234` 同长度比较 head；`AnchorLog`/`HoldoutCounterLog` 追加加文件锁（跨进程）；`verify_ledger.py` 可选要求计数日志与链上 `count_holdout` 一致；`write_termination_marker` 增加签名与 `verify_termination_marker`，并避免覆盖写（`"x"`/检查已存在）。
11. **性能**：`remote.py:170` 用 `ledger.find_rec_hash(out.rec_hash)` 或新增 `last_record` 单行查询代替 `records[-1]`；`AnchorLog.append` 缓存末条/末长度而非全读；`Ledger.append` 用 `self._terminated` 缓存；`_judgments` 只保存 `(question_id, verdict, question_type?)` 或按需 LRU；`BudgetGuard` 增量累计。
12. **文档对齐**：更新 README 计数与命令（`PYTHONUTF8=1` 或 `-X utf8`）、`README.md:137` 改 `--config` 启动示例、`CHARTER.md:65,80,86,176-188` 与 v4.1 代码同步、`THREAT_MODEL.md:273-276,302` 移除“跨创世未实现”旧描述、在 README 明示评分函数不在 `step_once` 执行。

---

## 6. 证据清单

### 6.1 环境与仓库状态

- 工作目录：`D:\CERULEON QUANTUM ASTRAL\02-research（研究）\DEEPSEEK\silicon-brain-core`
- `git log -1 --format='%H %s'` → `131af4d9f54e3dd5efbf14668af79fe0d9513dd0 v4.1 + L1/L2 神经-符号世界模型底座`
- Python：`3.13.14 (tags/v3.13.14:fd97..., MSC v.1944 64 bit)`；`sys.stdout/stdin.encoding=utf-8`（`-X utf8`），`locale.getpreferredencoding(False)=utf-8`（当时进程）。
- 本轮只创建/写入 `docs/research/01-core.md`；未修改源码、未 git commit。临时复现脚本写在系统 `%TEMP%`（`core_probe1.py`、`core_probe2.py`、`core_probe3.py`），不在仓库内。
- `git status --short` 在本轮分析期间出现其他协作者创建的未跟踪目录 `policy/`、`evals/`、`tools/`（非本任务写入）。

### 6.2 命令与输出（均为本轮采集，A 级）

| 命令 | 退出码 | 关键输出（原文/摘要） |
|---|---:|---|
| `PYTHONUTF8=1 python tests/test_core.py` | 0 | `全部通过`（此前打印 `通过 138 项`；每项 `✓`） |
| `python -X utf8 tests/test_core.py` | 1 | `失败 3 项`：`【v4.0】进程外账本：记录由服务端派生，客户端没有账本与授权对象`、`【v4.0】客户端自报派生字段被服务端拒绝`、`【v4.1】进程外服务端锁定运维方配置后，拒绝客户端发送 op='config'`，均为 `CoreError: 账本服务拒绝: UnicodeEncodeError: 'utf-8' codec can't encode character '\udcae' ... surrogates not allowed` |
| `python tests/test_core.py`（无 `-X utf8`） | 1 | 先输出 `通过 138 项`（GBK 乱码显示），随后打印 `✓` 时 `UnicodeEncodeError: 'gbk' codec can't encode character '\u2713'` |
| `PYTHONUTF8=1 python probe.py` | 0 | 全部 18 行 `✓ 拦住 ...`，结尾 `拦住 18 / 18（假阳性与得逞都算失败）` |
| `python -X utf8 probe.py` | 1 | 打印攻击 1–12 的 `✓` 后，在 `_rs = RemoteSession(...)`（`probe.py:243`）抛 `CoreError: 账本服务拒绝: UnicodeEncodeError ... '\udcae' ... surrogates not allowed` |
| `python -X utf8 checks/code_checks.py` | 0 | `运行 5 项构建期检查 ... 全部通过` |
| `python -X utf8 checks/field_audit.py` | 0 | 输出 7 类记录字段来源盘点（世界观测/终止等），`全部通过` |
| `python -X utf8 checks/spec_checks.py CHARTER.md` | 0 | 4 项文档检查 `全部通过` |
| `python -X utf8 demo.py` | 0 | 输出最小演示；`[7] 尝试把留出集得分用于候选比较（应被写入层拒绝） ✓ 写入层拒绝: 留出集（role=确认）得分只能用于一次性确认...`；`演示完成` |
| `PYTHONUTF8=1 python tests/test_world.py` | 0 | `全部通过`（L1/L2 15 项；本轮仅作环境/兼容性旁证，未深入审计 `silicon_world`） |

**复现脚本 1（`core_probe1.py`）关键输出**：
```text
=== 1 public window proposed_at backdating ===
lower_bound= 3600.0 opened_at= 0.0 (derived from proposed_at)
close(now=3600.0) -> 生效 closed_at= 3600.0 verify= (True, None)

=== 2 BudgetGuard negative record cost ===
step1 allowed= True recorded cost= -1000.0
step2 allowed= True reason= 预算充足（已用 -1000.000000 / 1.000000） spent= -500.0

=== 3 session.anchor_log can be disabled ===
anchors after step1= 1 after setting anchor_log=None and step2= 1

=== 4 DataCriterion malformed role + signed malformed artifact ===
from_artifact accepted holdout role= 择优 role_of(holdout.set_id)= 择优
from_artifact accepted overlapping items: ['a'] ['a']
signed malformed artifact accepted; step allowed= True eval_set_role= 择优 step_kind= 候选比较

=== 5 may_stop semantics in run_loop ===
stop->False(禁止停止) -> outcomes: 1 last turn: 0
stop->True(允许停止) -> outcomes: 3 last turn: 2

=== 6 post-termination window/objection writes ===
terminated, len= 3
post-term submit standing= True close= 中止 len= 5 verify= (True, None) is_terminated= True

=== 7 SQLite column tamper ===
before: verify= (True, None) count_holdout= 1
after column tamper: verify= (True, None) count_holdout= 0 payload role= 确认
after tamper new step allowed= True count_holdout= 1

=== 8 TCP per-connection fresh server ===
conn1 verify: (True, None, 1) anchors: 1
conn2 verify (fresh): (True, None, 0)
conn2 verify after step: (True, None, 1) anchors: 2
anchor.verify(conn2 ledger): (False, '锚条 seq=0 与链前缀不符（已锚定部分被改写）')
```

**复现脚本 2（`core_probe2.py`）关键输出**（SQLite 列篡改对额度/第三方复算的影响）：
```text
step1 allowed= True count_holdout= 1
same-session step2 blocked: CoreError 留出集确认次数超限（1），判定已污染，不得再写确认记录
verify_ledger exit= 0 out= 账本链校验: 完好（1 条记录，已终止=False） | 结论: 通过
new-session step2 ALLOWED after column tamper: True count_holdout= 1
```

**复现脚本 3（`core_probe3.py`）关键输出**：
```text
premature window (0s < lower_bound 3600s): verify= (True, None) replay= (True, None)
full log verify= (True, None) count= 2
truncated-to-prefix log verify= (True, None) count= 1
```

### 6.3 关键行号索引（A 级直接读取）

| 主题 | 文件:行号 |
|---|---|
| canonical/digest/hex 严格校验 | `silicon_core/__init__.py:65-78` |
| 封闭枚举 | `silicon_core/__init__.py:84-99` |
| 工具声明/注册表 fail-closed | `silicon_core/__init__.py:104-158` |
| 7 类记录字段集 | `silicon_core/__init__.py:166-205,549-552` |
| `_check_supplied` 封闭字段/派生/必填 | `silicon_core/__init__.py:247-261` |
| `make_record` 全约束（含 holdout 计数） | `silicon_core/__init__.py:264-347` |
| 窗口/变更/观测/终止记录自洽 | `silicon_core/__init__.py:371-391,439-525` |
| `_POST_TERM_FORBIDDEN` | `silicon_core/__init__.py:531` |
| `Ledger.append`/`verify`/`from_json` | `silicon_core/__init__.py:574-674` |
| `Plugin`/`Pin` | `silicon_core/__init__.py:679-770` |
| `freeze`/`FrozenJudgment.verify` | `silicon_core/judgment.py:61-140` |
| `EvalSet` 身份/内容键 | `silicon_core/criterion.py:20-46` |
| `CriterionPlugin` 校验/unchanged/as_plugin/confirm_once | `silicon_core/criterion.py:72-172` |
| `DataCriterion.from_artifact`（只查存在性） | `silicon_core/criterion.py:200-223,237-244` |
| `SandboxTier.allows_class_a` | `silicon_core/governance.py:24-43` |
| `Hooks.gate`/`may_stop` | `silicon_core/governance.py:60-109` |
| `BudgetGuard.spent/check` | `silicon_core/governance.py:112-145` |
| `PublicWindow.__init__`（opened_at 来自 proposed_at） | `silicon_core/governance.py:204-220`（尤其 217） |
| 证据白名单/成立判定 | `silicon_core/governance.py:234-265` |
| `submit`/`close`/`replay` | `silicon_core/governance.py:267-325` |
| `_FROZEN` 缺 `anchor_log` | `silicon_core/session.py:60,65-66,137-146` |
| `_resync_counters` | `silicon_core/session.py:119-135` |
| `_commit_record`（judgment_hash 绑定/counter_log/锚） | `silicon_core/session.py:148-168` |
| `step_once` 全流程/`score` 来自 action | `silicon_core/session.py:177-254` |
| `record_observation`/`terminate` | `silicon_core/session.py:266-338` |
| `run_loop` 的 `may_stop` 反转 | `silicon_core/session.py:354-376`（尤其 374-375） |
| SQLite schema/append | `silicon_core/storage.py:34-58,210-251` |
| SQLite `verify` 漏索引列 | `silicon_core/storage.py:190-198,253-299` |
| `TrustRoot.check` 每步重验签 | `silicon_core/trust.py:134-157` |
| `AnchorLog.append/verify`（长度/前缀/公钥指纹） | `silicon_core/trust.py:217-281` |
| `HoldoutCounterLog.verify/record` | `silicon_core/trust.py:322-390` |
| `write_termination_marker` 覆盖写 | `silicon_core/trust.py:395-421` |
| 远端 `handle` 各 op（窗口 op 缺 `_assert_active`） | `silicon_core/remote.py:120-265`（205-231） |
| `_TCPHandler` 每连接新 `_Server` | `silicon_core/remote.py:298-313`（300） |
| `RemoteSession` Popen 无 encoding | `silicon_core/remote.py:331-360`（352-356） |
| `remote_server.py` 无 `--config` 时 `op_cfg=None` | `remote_server.py:32-57`（38-41,57） |
| `verify_ledger.py` 只验链/锚/计数日志 | `verify_ledger.py:21-69` |
| `probe.py` 迟到反对 replay / 攻击 13 / 18 计数 | `probe.py:112-122,242-250,256-257` |
| README/CHARTER/THREAT_MODEL 相关声称 | `README.md:11-12,34,81,112-113,137-138,148,158,163,217,219`；`CHARTER.md:65,80,81,86,176-188`；`THREAT_MODEL.md:273-276,282-302,313-315` |

### 6.4 未验证/未决项与反证条件

- **未运行**：Linux 环境行为；多进程并发同时写同一 SQLite/锚/计数文件（仅代码直读推断无锁竞争，未实测）；`silicon_world/` 除 `tests/test_world.py` 通过外的深度审计（本任务范围外）；真实外部锚/第三方复算流程中的密钥管理。
- **未验证的利用前置**：F7 的远端路径需要维护者密钥签出畸形产物（本轮用临时自签密钥模拟，未证明正常签名流程可被利用）；F2 的 `run_loop` 路径不触发；F8 在配置 `ledger_db` 时重连可保留账本（需进一步测并发/多连接下锚与窗口状态）；F3 需要 DB 列写权限（威胁模型已把 DB 文件写权限者视为可删库，但 `verify` 列一致性/第三方复算承诺因此缩水）。
- **反证条件/改判信号**：若部署层在调用核心前强制服务端时钟、统一成本字段、只使用 `ledger_db` 单连接、只签规范产物且所有 scorer 以数据化规则在服务端执行，则 F1/F2/F7/F8/F16 的触发面收敛，可下调严重度；若后续提交修复这些行并加入回归测试（`max_turns>1` stop、proposed_at 回填、负 cost、列篡改、终止后窗口、重连/编码），相应条目关闭。
- **停止检索理由**：L0 全部核心文件、三个外围脚本、README/CHARTER/THREAT_MODEL 已逐行读取；8 组关键假设已通过独立脚本复现；仓库自检/探针/构建检查已在当前环境复跑并记录平台差异。剩余不确定性主要在部署层约束与并发实测，继续静态阅读边际收益低。

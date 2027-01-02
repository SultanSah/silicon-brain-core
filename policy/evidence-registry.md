# 证据台账（Evidence Registry）

> 本文件把 `policy/PRINCIPLES.md` 里的 `EV-*` 编号映射到仓库内**可回读、可定位**的真实记录。
> 规则：证据必须能由第三方回到原始位置复算；没有证据的句子只能写成「临时偏好」，不得写成硬原则。
> 基线测量日期：2027-01-03（Asia/Shanghai），仓库提交 `131af4d`（2026-12-28 `v4.1 + L1/L2 神经-符号世界模型底座`）。

## 一、历史拍板记录（来自仓库文档，可回读原文）

| 证据 ID | 记录内容 | 原始位置 |
|---|---|---|
| EV-2026-1228-01 | 147 条条款规范三轮红队 FAIL；结论「条款数量本身就是缺陷来源」；改为「先写能跑的代码，再从代码长出宪章」 | `README.md:24-30` |
| EV-2026-1228-02 | 三条元规则：不可判定的事实不能承重；同一枚举只在一处定义；自称机械可判定的规则必须说出它读哪个字段 | `CHARTER.md:13-19` |
| EV-2026-1228-03 | 第三条：放宽走公开窗口，「独立复核方同意」降级为增强项；闸门只认可数事实（有无成立的可复算反对） | `CHARTER.md:71-90` |
| EV-2026-1228-04 | 第一条/第二条：身份靠链不靠判据不可变；判据是版本化插件、会话钉住、升级须开新会话 | `CHARTER.md:23-68`；`README.md:40-49` |
| EV-2026-1228-05 | 第七轮红队证明「源码摘要是评分行为的不可靠代理」；v1.6 选择「放弃声称覆盖代码」，签名收缩为只签载荷与工具表 | `THREAT_MODEL.md:183-204` |
| EV-2026-1228-06 | 连续多轮红队同一失败模式；「守卫所依赖的状态本身可改」是语言天花板；v4.0 把账本与闸门移出进程（`remote.py` / `remote_server.py`） | `THREAT_MODEL.md:145-155`、`THREAT_MODEL.md:282-302` |
| EV-2026-1228-07 | 「不要先做七层。L0–L7 是架构，不是必须一次建完的东西；先让判据插件、钩子、窗口三件事可用，再按需加层」 | `README.md:93-104` |
| EV-2026-1228-08 | 不可逆动作走机械钩子与沙箱谱系；钩子失败即 fail-closed；第 5 档（无沙箱）禁 A 类动作 | `CHARTER.md:94-112`；`silicon_world/sandbox.py:297-332` |
| EV-2026-1228-09 | v4.1 新增 L1/L2 世界模型底座：显式 `WorldState`、Platt 校准、OpenAI 兼容适配器、沙箱、三库记忆、主循环 | `THREAT_MODEL.md:306-316`；`silicon_world/engine.py:1-12` |
| EV-2026-1228-10 | 世界模型主循环完整实现：提议 → 候选比较 → 校准 → L0 闸门 → 沙箱执行 → 预测误差 → 观测记录 → 记忆 | `silicon_world/engine.py:177-337` |
| EV-2026-1228-11 | 诚实边界：core 是骨架不是实现；四条语言天花板写进自检；公开窗口不能保证有人看 | `README.md:152-170`；`CHARTER.md:135` |
| EV-2026-1228-12 | 三集合纪律：选择集冻结、留出集一次性确认、确认计数上限 K 以内容哈希为键 | `CHARTER.md:53-67` |
| EV-2026-1228-13 | 免疫印记机械禁止注入留出集（`target_role == "确认"` 即 `EnumViolation`） | `silicon_world/memory.py:60-65`；`tests/test_world.py:307-322` |

## 二、2027-01-03 实测基线（本机 Python 3.13.14 / Windows / UTF-8 模式）

| 证据 ID | 实测内容 | 复现命令 / 位置 |
|---|---|---|
| EV-2027-0103-01 | L0 核心自检通过 138 项；L1/L2 世界模型自检通过 15 项；对抗探针拦住 18/18；3 个构建期检查全部通过 | `python tools/measure_baseline.py`；`policy/metrics.json` |
| EV-2027-0103-02 | 端到端世界模型演示：预测误差 0.1667；ECE 0.2400→0.1249；Brier 0.0912→0.0477；账本 7 条记录第三方复算通过 | `python world_demo.py`（输出见 `docs/research/03-verify.md`） |
| EV-2027-0103-03 | 选优得分 `selection_score` 来自模型 JSON（`llm.py` 135-148 行），引擎按它排序（`engine.py` 203-208 行）→ 当前「候选选择」实质是模型自报 | `silicon_world/llm.py:135-148`；`silicon_world/engine.py:202-208` |
| EV-2027-0103-04 | `OpenAICompatibleBackend` 的 system prompt 只让模型输出 `set_facts/remove_facts`，`set_entities/add_relations/set_uncertainties` 未被提示；`StatePatch.from_dict` 支持它们 | `silicon_world/llm.py:221-243`；`silicon_world/state.py:93-134` |
| EV-2027-0103-05 | 记忆更新只在进程内 `Session` 分支执行：`if isinstance(self.session, Session)`；`RemoteSession` 路径不写记忆、不生成免疫印记 | `silicon_world/engine.py:301-321` |
| EV-2027-0103-06 | 校准演示仅 8 个样本；`fitted=False` 时恒等返回；斜率下限 0.05 保单调 | `world_demo.py:52-58`；`silicon_world/calibration.py:132-183` |
| EV-2027-0103-07 | README 多处仍写旧数字：131 项自检 / 13 条探针，实测为 138 项与 18 条 | `README.md:34`、`:97`、`:112`、`:114` |
| EV-2027-0103-08 | Windows 默认 GBK 控制台运行自检/探针，打印 `✓` 触发 `UnicodeEncodeError` 并崩溃；设 `PYTHONUTF8=1` 后通过；CI 仅 Ubuntu 3.11 | 实测；`.github/workflows/ci.yml` |
| EV-2027-0103-09 | 仓库无任何学习型动力学模型/训练循环/数据管线：`silicon_world` 仅 6 个模块，无 dataset/trainer/dynamics/planner 模块 | `silicon_world/` 文件清单 |
| EV-2027-0103-10 | 对抗探针覆盖：派生字段自报、留出集进选择、无证据反对、截断链尾、跨创世计数重置、终止后写入、远端配置覆盖、免疫印记污染留出集等 18 条 | `probe.py` 输出 |
| EV-2027-0103-11 | L0 六处可稳定复现的规则级缺陷：①公开窗口 `proposed_at` 可回填→零等待关闭；②`BudgetGuard` 负成本/双来源 `cost` 绕过；③SQLite `verify()` 漏校验 4 个索引列→篡改后仍「通过」且留出集额度可重置；④`run_loop` 的 `may_stop` 语义反转；⑤终止后仍可写反对/窗口记录；⑥TCP 每连接新建服务端→重连丢账本与锚冲突 | `docs/research/01-core.md` 第 3 节 F1–F18（396–419 行）；`governance.py:217,291-294`；`session.py:374-375`；`storage.py:253-299`；`remote.py:298-313` |
| EV-2027-0103-12 | 评分函数不进入 `Session.step_once` 裁决链（`score` 由调用方提供）；`DataCriterion.from_artifact` 无语义校验；`carry_over` 未被会话调用 | `docs/research/01-core.md` C9/C12/F7/F16；`session.py:177-254`；`criterion.py:200-244` |
| EV-2027-0103-13 | 独立验证：编码规避后逻辑全绿（138/15/18、5 项代码检查、4 项文档检查、49 字段/7 类）；但按 README 原样在 Windows 默认 GBK 控制台直接跑 5/8 脚本 exit 1；`-X utf8` 下 test_core 3 项失败；CI 仅 Ubuntu/3.11；README 5 处行号含旧数字；红队 8 轮无原始产物不可独立核验 | `docs/research/03-verify.md` 第 2、4、5、6、9 节 |
| EV-2027-0103-14 | **Phase 0 修复完成**：F1–F9 + 世界模型 4 个 P0 + Windows 编码/CI 矩阵/README 对齐 + 复核补丁（TCP 连接归属、校准 n_samples、强制 --config、judge_hash 不可覆盖）；自检 146+19=165 全过、对抗探针 26/26、README 旧数字 0 处、默认 Windows 控制台 8/8 脚本 exit 0、UTF-8 模式全过；`goals-check` 仅剩 S6 FAIL 与 3 项 UNMEASURED | `docs/PHASE0-REPORT.md`；`policy/metrics.json`（2027-01-03T04:17:14+08:00）；`THREAT_MODEL.md` 第 11 节 |
| EV-2027-0103-15 | **Phase 0 未做/残余**：S6 ECE 0.1249>0.10（8 样本演示集）；北极星/S9 真实基准误差/S10 治理开销 UNMEASURED；`StateStore`、`spec.py`、`dynamics.py`、`planner.py`、E1/E2 属 Phase 1–2；远程路径三库记忆与 HITL 未接；本地受信任代码仍可直接伪造时间（进程内天花板） | `docs/PHASE0-REPORT.md` 第三节；`THREAT_MODEL.md` 第 11 节 |

## 三、使用规则

1. `policy/PRINCIPLES.md` 的每条原则至少引用一个 `EV-*`；引用必须指向本台账已登记且可回读的位置。
2. 新增原则前先新增证据：先在仓库里找到可回读的拍板记录（commit、issue、文档章节、测试、命令输出），登记到本台账，再写原则。
3. 单条记录只算「临时偏好」；同一立场至少由两条独立记录支撑，或由一条带完整推理链的正式记录支撑，才升级为硬原则。
4. `EV-2027-*` 是当日测量，会随代码变化失效；复测后更新本台账与 `policy/metrics.json`。
5. 本台账不进入「盲测」被测者的可见上下文（盲测只给原则与目标文件）。

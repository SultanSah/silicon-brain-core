# 02 · L1/L2 世界模型运行时（`silicon_world`）深度分析

> **状态说明（2027-01-03 后补）**：本报告是 **Phase 0 修复前** 的代码快照分析；文中世界模型 4 个 P0（校准门、择优自报、不启动误差、闸门 args）已在 `docs/PHASE0-REPORT.md` 中修复，当前基线以 `policy/metrics.json` 为准。

> 分析对象：`silicon_world/`（`state.py`、`calibration.py`、`llm.py`、`sandbox.py`、`memory.py`、`engine.py`、`__init__.py`）与 `world_demo.py`，并核对 L0 耦合点（`silicon_core/session.py`、`governance.py`、`judgment.py`、`criterion.py`、`remote.py`、`__init__.py`）与 `tests/test_world.py`。
> 版本：`git HEAD 131af4d`（本轮 `git rev-parse --short HEAD` 输出）。
> 方法：逐文件通读（行号以 `read` 工具计数为准）+ 本轮实际运行测试/演示/数值探针 + 静态检索关键调用点。**只写本文件，未改任何源码，未 git commit。**
> 证据分级（prism-ledger）：A＝本轮直接读取/复现；B＝一手材料但非本轮；C＝二手转述；D＝推断/假设。领域背景（学习型世界模型等）为一般知识，仅用于对照，不作本项目代码主张的证据。

---

## 0. 结论三行

1. **结论**：在 `silicon_world` 全部 8 个文件与 `world_demo.py` 范围内，这套系统**不是学习型世界模型**；它是一个**治理优先的"显式符号状态机 + LLM 候选提议器 + 离线 Platt 校准门 + 隔离沙箱 + 哈希链预测-观测账本"的预测—行动—观测闭环运行时**（可称为"世界模型外壳/测评夹具"或"治理型 model-based 决策框架"）。把握：**established**（A 级：逐行源码 + 15/15 测试 + 演示运行 + 数值复算）。
2. **最强反例/条件**：若采用最弱定义——"维护显式信念状态、对动作后果给出可检验预测、并用观测校正"——它**确实满足**（状态/补丁/动作前预测/确定性误差/入链）；但**改判为"学习型世界模型"的条件**是：存在从数据中拟合、并在留出转移上降低预测误差的动力学参数或表征，且该误差被回灌到预测器训练/校准中。当前代码中这两条均不成立（`engine.py:300-321` 只写记忆不入模；`llm.py:47-56` 的 `propose` 签名不含记忆/误差；`calibration.py` 的 `fit` 仅在演示/测试中手工调用）。
3. **未决与下一步**：未调用真实 LLM 服务（无 API key 请求，仅用 mock transport 测试证据）与未实测 Docker 沙箱；校准器是否在真实日志上跨域稳健未验证。最重要的下一步是先补"状态快照上链 + 误差入训练/自动校准"闭环，再谈训练型世界模型（详见第 9 节）。

### 关键发现速览（3–5 条）

- **F1（无学习）**：预测误差只走到「入账 + 可选内存印记」，**不回灌**给候选生成或校准器；`RemoteSession` 路径下连内存都跳过（`engine.py:302`），演示脚本正是远程路径，因此演示中三库记忆全程为空。
- **F2（择优自评）**：多候选排序直接用 LLM 自报的 `selection_score`/`estimated_cost`（`llm.py:134-137`、`engine.py:203-207`），**从未调用** `CriterionPlugin.selection.scorer`；"反事实择优"目前只是"按模型自评分排序 + 记账"。
- **F3（校准门是可选件）**：`WorldModelEngine` 未传校准器时默认构造**未拟合**的 `ProbabilityCalibrator`，`calibrate` 恒等返回（`engine.py:139`、`calibration.py:177-183`）；且 `CalibrationSample.correct` 标签无运行时来源，校准集 `CriterionPlugin.calibration` 在 `silicon_world` 内从未被引用。
- **F4（误差语义混杂）**：L0 拒绝动作时误差对比的是"预测状态 vs 未变环境"；而结论为「不启动」时 `pred_for_error=prior_state`，**误差恒为 0**（`engine.py:263-273`；演示周期 2 实测 `0.0000`）——弃权被计为完美预测。
- **F5（远程治理缺口）**：`hooks_from_spec` 只装配 deny 列表 + 预算，**不装配 HITL**（`remote.py:44-60`），演示中高风险的 `apply_step` 经远程路径 `allowed=True`；且引擎传给闸门的动作**不含 `args`**（`engine.py:224-232`），即便本地 HITL 也看不到具体工具参数。
- **F6（可复现性 bug）**：`python -X utf8 world_demo.py` 在本轮 Windows/Python 3.13 环境下**退出码 1**（`subprocess.run(..., text=True)` 跨编码解码失败 → `r.stdout=None` → `AttributeError`）；`python world_demo.py` 退出码 0。`tests/test_world.py` 虽 15/15 通过，但读取线程也抛同一 `UnicodeDecodeError`。

---

## 1. 范围、规模与复现证据

### 1.1 文件规模（`read` 工具总行数）

| 文件 | 行数 | 角色 |
|---|---:|---|
| `silicon_world/state.py` | 350 | 不可变世界状态、`StatePatch`、`StatePrediction`、预测误差 |
| `silicon_world/calibration.py` | 218 | Platt 校准、ECE、Brier、一致性频率 |
| `silicon_world/llm.py` | 412 | OpenAI 兼容适配器、JSON 解析 fail-closed、离线仿真后端 |
| `silicon_world/sandbox.py` | 332 | 子进程/Docker 沙箱、`GovernedExecutor`、HITL 钩子 |
| `silicon_world/memory.py` | 194 | 三库记忆、免疫印记、带句柄洗髓 |
| `silicon_world/engine.py` | 337 | `WorldModelEngine` 主循环、`SimulatedWorkspaceEnv` |
| `silicon_world/__init__.py` | 46 | 导出与红线声明 |
| `world_demo.py` | 174 | 端到端演示（TCP 守护 + SQLite WAL + 校准 + 沙箱） |

依赖核对：`silicon_world` 全部模块仅导入标准库（`math`、`json`、`os`、`urllib.*`、`subprocess`、`tempfile`、`concurrent.futures`、`dataclasses`、`collections` 等）与 `silicon_core`；`__init__.py:4-9` 声明的"零第三方依赖、单向依赖 L0"与代码一致（A）。

### 1.2 本轮实际运行结果（A）

| 命令 | 结果 |
|---|---|
| `python --version` | `Python 3.13.14` |
| `python -X utf8 tests/test_world.py` | 输出「通过 15 项 / 全部通过」；但 `subprocess` 读取线程抛 `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xd5`（测试未断言 stdout 内容，故未失败） |
| `python -X utf8 world_demo.py` | **失败，exit code 1**：`[1]` 校准、`[3]` 周期 1、`[4]` 周期 2、`[5]` 终止均完成；`[6]` 在执行 `r.stdout.strip()` 时 `AttributeError: 'NoneType' object has no attribute 'strip'` |
| `python world_demo.py` | **成功，exit code 0**：`[6]` 第三方复算「账本链校验：通过；锚校验：通过；跨创世计数日志校验：通过；结论：通过」（控制台中文因 GBK 显示为乱码，但流程正确） |

演示关键输出（两种运行方式数值一致，A）：

- `[1]` 校准集标定：`ECE 0.2400 → 0.1249 | Brier 0.0912 → 0.0477`
- `[2]` 进程外 L0 守护已启动，沙箱档位 `3 (规则)`
- `[3]` 周期 1：`胜出候选=sim-apply | 比较记录=2 | 放行=True | 预测误差=0.1667`
- `[4]` 周期 2：`结论=不启动 | 放行=True | 预测误差=0.0000`
- `[5]` 终止：`chain_ok=True | 记录总数=7 | 外部标记=terminated.json`

数值探针（`python -X utf8 -` 内联，不落盘，A）：

```
FIT CalibrationReport(n_samples=8, slope=2.180338, intercept=-1.53818,
    ece_before=0.24, ece_after=0.124942, brier_before=0.091175, brier_after=0.047718)
PARAMS {'slope': 2.180338285907817, 'intercept': -1.5381804078245982, 'fitted': True}
calibrate(0.90)=0.962763  calibrate(0.92)=0.977838  calibrate(0.15)=0.004868
UNFITTED identity: fitted=False calibrate(0.92)=0.92
DEMO CYCLE1 err=0.166667 diffs={'fact_diffs': {'measured_noise': {'predicted': None, 'observed': 0.12, 'err': 1.0}}, ...}
INT-FLOAT err=1e-06 diffs={'fact_diffs': {}, 'entity_diffs': [], 'relation_diffs': [], 'uncertainty_diffs': {}} hash_equal=False
ENTITY+REL err=0.666667 {'entity_diffs': ['e1'], 'relation_diffs': ['e1->r->e2'], ...}
```

---

## 2. 世界状态图谱数据模型、StatePatch 与确定性预测误差

### 2.1 实体、关系、状态（`state.py:26-79`, `148-254`）

- **`Entity`**（`state.py:26-52`）：冻结 dataclass，字段 `entity_id: str`、`kind: str`、`attrs: Tuple[Tuple[str, Any], ...]`。`make()` 校验 `entity_id`/`kind` 为非空字符串，属性按键排序；`_check_json_scalar` 仅拒绝**非有限 float**（NaN/Inf），不校验属性的 JSON 类型、单位或 schema（`state.py:21-23`, `34-45`）。
- **`Relation`**（`state.py:55-78`）：冻结 dataclass，`src`、`rel`、`dst` 非空字符串，`weight: float` 有限（拒绝 bool）。`key() = (src, rel, dst)`。**`weight` 只参与相等比较，不参与误差加权或推理**（见 2.4）。
- **`WorldState`**（`state.py:148-254`）：冻结 dataclass，四类内容 `entities / relations / facts / uncertainties` 均为排序后的元组，另有 `version: int` 与 `parent_hash: str`。
  - `create()`（`159-189`）对 facts、entities、relations、uncertainties 排序并校验：facts 值不得为 NaN/Inf；uncertainties 必须为 `[0.0, 1.0]` 有限数且拒绝 bool。
  - `content_dict()`（`203-210`）只含语义本体四类，**不含 `version` 与 `parent_hash`**。
  - `state_hash`（`218-221`）= `digest(content_dict())`；`digest = sha256(canonical(obj).encode("utf-8")).hexdigest()`，`canonical = json.dumps(sort_keys=True, ensure_ascii=False, separators=(",", ":"))`（`silicon_core/__init__.py:65-72`）。因此**语义一致的状态必得同一 64 位十六进制哈希，跨分支可比较**；反之 `version`/`parent_hash` 不改变哈希。
  - `apply(patch)`（`223-254`）：语义为"先删后设"——facts 先 `remove_facts` 再 `set_facts`；entities 先 `remove_entities` 再 `set_entities`；relations 先 `remove_relations` 再 `add_relations`；uncertainties 仅支持 `set_uncertainties` 覆盖，**没有删除不确定度的补丁字段**。返回新状态：`version=self.version+1`，`parent_hash=self.state_hash`。

**结构特征与局限（A/推断）**：

1. 无 schema / 类型系统 / 不变量约束：`fact` 是扁平键值，`Entity.attrs` 无类型声明，`Relation` 无基数与语义约束；关系 `weight` 目前是"装饰字段"。
2. 无时序/来源/置信度随状态字段保存：状态本体不含观测时间、证据句柄或来源；这些只在 L0 账本与 `CycleOutcome` 中。
3. `version` 与 `parent_hash` 不参与哈希：同一语义内容的不同历史分支 `state_hash` 相同，`version` 仅分支本地递增；L0 也未强制跨周期 `prior_state_hash == 上一周期 observed_state_hash`（见 7.5）。
4. 无多值事实、无分布/区间、无删除不确定度；`apply` 无冲突检测（同一键同时 set/remove 时 set 覆盖 remove）；不可变对象本身保证线程安全（冻结 dataclass + 元组），但 `to_dict()` 每次构造新字典。

### 2.2 `StatePatch`（`state.py:81-145`）

七个字段：

| 字段 | 语义 |
|---|---|
| `set_facts: Tuple[(str, Any), ...]` | 设置/覆盖事实 |
| `remove_facts: Tuple[str, ...]` | 删除事实 |
| `set_entities: Tuple[Entity, ...]` | 新增/覆盖实体（按 `entity_id`） |
| `remove_entities: Tuple[str, ...]` | 删除实体 |
| `add_relations: Tuple[Relation, ...]` | 新增/覆盖关系（按 `(src,rel,dst)`） |
| `remove_relations: Tuple[Tuple[str,str,str], ...]` | 删除关系 |
| `set_uncertainties: Tuple[(str, float), ...]` | 设置不确定度 `[0,1]`（无 remove） |

- `from_dict()`（`93-134`）校验：facts 值不得 NaN/Inf；uncertainties 必须有限且 `0.0 <= u <= 1.0` 且非 bool；entities/relations 元素可为 dataclass 或 dict；错误抛 `CoreError`。返回的元组已排序（entities 按 `entity_id`，relations 按 `key()`）。
- `to_dict()`（`136-145`）回转成 dict/list。
- **补丁是"绝对设值"而非"相对增量"**：没有 `+delta`、没有条件前置（precondition）、没有 per-field 置信度、没有随机/分布转移、没有时间戳；LLM 预测的就是一个符号 diff。
- **静默 fail-open 点**：`llm.py:104-107` 中，模型给出的 `expected_patch` 若 `from_dict` 抛 `CoreError`，被吞掉并替换为**空 `StatePatch()`**，而不是像选项越界那样降级 `Noul`。空补丁意味着"预测世界不变"，若环境也确实未变则误差为 0，容易制造"预测正确"的假象。

### 2.3 `StatePrediction`（`state.py:257-269`）

字段：`prior_state_hash`、`expected_patch`、`predicted_state`、`confidence`、`rationale`；属性 `predicted_state_hash`。引擎中由确定性补丁应用构造（`engine.py:214-221`）：

```python
predicted_state = prior_state.apply(winner.expected_patch)
prediction = StatePrediction(
    prior_state_hash=prior_hash,
    expected_patch=winner.expected_patch,
    predicted_state=predicted_state,
    confidence=getattr(cal_judgment, "prob", 0.0),
    rationale=winner.rationale,
)
```

即 `confidence` 是**校准后的"判断概率"**，并非"转移预测正确概率"；`predicted_state` 是"模型的符号补丁作用于符号状态"的确定性结果，不是环境模型/动力学模型输出。

### 2.4 确定性预测误差度量（`state.py:272-350`）

**（1）标量/值距离** `_value_distance(a, b)`（`272-280`）：

$$
d(a,b)=
\begin{cases}
0, & a=b \ \text{且类型相同}\\
\min\!\left(1,\ \dfrac{|a-b|}{\max(|a|,|b|,1)}\right), & a,b\text{ 均为非 bool 数值}\\
1, & \text{其他}
\end{cases}
$$

注意：`int(1)` 与 `float(1.0)` 走数值分支得到距离 0，但 `canonical` 序列化 `1` 与 `1.0` 不同 → 哈希不同 → 最终触发 `1e-6` 保底（探针实测，见 2.6）。

**（2）总误差** `compute_prediction_error(predicted, observed)`（`283-350`）：

- 若 `predicted.state_hash == observed.state_hash` → 直接返回 `(0.0, 全空 diffs)`（`292-294`）。
- 否则对四个族取**并集槽位**：
  - 事实：`k ∈ keys(pf) ∪ keys(of)`，每个键 1 个槽位；任一侧缺失记 `1.0`；否则记 `d(pf[k], of[k])`（`304-314`）。
  - 实体：`eid ∈ keys(pe) ∪ keys(oe)`，每个 ID 1 个槽位；缺失或 `to_dict()` 不等记 `1.0`（`316-321`）。
  - 关系：`rk ∈ keys(pr) ∪ keys(or_)`，每个三元组 1 个槽位；缺失或 `to_dict()` 不等记 `1.0`（`323-328`）。
  - 不确定度：`uk ∈ keys(pu) ∪ keys(ou)`，每个键 1 个槽位；缺失记 `1.0`，否则记 `|pu-ou|`（`330-340`）。

$$
E=\operatorname{round}\!\left(\operatorname{clip}\!\left(\frac{\sum_{f} e_f+\sum_{e} e_e+\sum_{r} e_r+\sum_{u} e_u}{N_F+N_E+N_R+N_U},\ 0,\ 1\right),\ 6\right),\qquad
E \leftarrow \max(10^{-6}, E)\ \text{（当两状态哈希不等时）}
$$

若 `total_slots == 0` 且哈希不等（理论边界）→ `raw = 1.0`（`342`）。最终 `err = max(1e-6, min(1.0, round(raw, 6)))`（`344`）。

**（3）数学不变量**

- `error == 0.0 ⟺ predicted.state_hash == observed.state_hash`；哈希不等时 `0 < error <= 1.0`（`286-291`, `343-344`）。
- 与 L0 `make_observation_record` 的内部自洽强制**严格对齐**：`silicon_core/__init__.py:491-495` 强制同哈希 ⇒ `prediction_error == 0.0`，异哈希 ⇒ `prediction_error != 0.0`；`prediction_error` 必须有限且在 `[0,1]`（`487-489`）。
- 误差对 `predicted/observed` 对称（哈希不等分支的四族并集与 `_value_distance` 均对称）；有界 `[0,1]`；确定性（纯函数、无随机/时间依赖，排序遍历保证输出 diffs 稳定）。

**（4）实测复算（A）**

| 场景 | 槽位（N） | 误差 | diffs |
|---|---:|---:|---|
| 演示周期 1 预测 `{goal_achieved:True, load:0.4, step_applied:True}` + 实体 `grid-1` + 关系 `grid-1→feeds→bus-a`；观测多出扰动事实 `measured_noise=0.12` | 4 facts + 1 entity + 1 relation = 6 | `1/6 = 0.166667`（演示打印 `0.1667`） | `fact_diffs.measured_noise={predicted:None, observed:0.12, err:1.0}` |
| 事实 `x:1` vs `x:1.0` | 1 fact | `1e-6`（保底） | 四族 diffs 全空（`d=0` 不记录） |
| 实体属性 `v:1→2` + 关系权重 `1.0→2.0`，事实不变 | 1 fact + 1 entity + 1 relation = 3 | `2/3 = 0.666667` | `entity_diffs=['e1']`, `relation_diffs=['e1->r->e2']` |

**（5）度量弱点（A 级代码事实 + 推断）**

1. **分母包含未变化槽位**：状态越大，单点偏差被稀释越厉害；一个错误事实在 100 个事实的状态里误差仅约 0.01。
2. **四族等权、槽位等权**：一条关系权重微调与整条事实缺失都记 `1.0`；未按业务重要性/判错代价加权（虽然 `uncertainties` 字段存在，却**不参与加权或门控**）。
3. **实体/关系是"全有或全无"**：任一 attr 变化整实体槽记 1.0；关系 `weight` 变化整关系槽记 1.0。
4. **数值距离是相对归一化**（分母 `max(|a|,|b|,1)`），量纲混合时意义有限；`bool` 与非数值一律 1.0。
5. **类型严格性仅体现在哈希**：`1` vs `1.0` 落入 1e-6 幽灵误差且无 diff 解释，对审计可读性不友好。
6. **误差是标量入链**：L0 观测记录只有四个哈希与 `prediction_error`；`diffs` 只进入内存摘要/`detail`，**状态本体不上链**，第三方仅能校验"哈希相等⇔误差 0"的一致性，**无法独立复算误差数值**。
7. **语义混杂**：`compute_prediction_error` 本身只比较两个状态；但引擎在动作被闸门拒绝时用"预测状态 vs 未变环境"、"不启动"时强行用 `prior_state`（见 3.7），把**治理/策略结果**混入"世界动力学预测误差"。

---

## 3. 主循环拆解：Predict → Compare → Calibrate → Gate → Execute → Observe

入口 `WorldModelEngine.run_cycle()`（`engine.py:177-337`）。`WorldModelEngine.__init__`（`121-142`）接受 `session: Session|RemoteSession`、`backend: ModelBackend`、`executor: GovernedExecutor`、`env: WorldEnvironment`、可选 `calibrator`（默认 `ProbabilityCalibrator()` 未拟合）、可选 `memory`（默认 `CausalMemory()`）、可选 `selection_eval_set_id`、`judge_hash`（默认 `digest({"calibrator": calibrator.to_dict()})`，**仅在初始化时算一次**）。

```
环境 env.current_state()
   │  prior_state / prior_hash
   ▼
[1] Predict: backend.propose(state, goal, question_id, options, available_tools, n_candidates)
   │  List[CandidateProposal]（judgment + action + expected_patch + raw_prob + cost + selection_score + rationale）
   ▼
[2] Compare: sorted by (-selection_score, estimated_cost, candidate_id) → winner
   │  _record_comparisons() → L0 候选比较记录（只允许 role=择优）
   ▼
[3] Calibrate: calibrator.calibrate_judgment(winner.judgment) → cal_judgment
   ▼
[4] Predict-state: predicted_state = prior_state.apply(winner.expected_patch)
   │  StatePrediction(confidence=cal_judgment.prob)
   ▼
[5] Gate: clean_action → session.step_once / RemoteSession.step
   │  L0：阈值查表 → freeze（固化+哈希）→ 阈值判定（Noul 恒拒）→ 沙箱档位检查 → hooks.gate（is_risky 从注册表派生）→ 记录
   │  allowed / verdict / action_rec_hash
   ▼
[6] Execute: GovernedExecutor.execute_if_allowed(allowed, verdict, tool_name, args)
   │  仅 allowed 且 verdict!="不启动" 且有 tool 才真正调用沙箱
   ▼
[7] Observe: 执行成功/允许 → env.apply_execution(...)；否则环境不变
   │  pred_for_error 选择 → compute_prediction_error → L0 record_observation（绑定 action_rec_hash）
   ▼
[8] Memory（仅本地 Session）：add_summary + ingest_observation（可能生成免疫印记）+ push_working_item
   ▼
CycleOutcome(...)
```

### 3.1 [1] Predict：模型生成候选提案（`engine.py:187-200`）

```python
prior_state = self.env.current_state()
prior_hash = prior_state.state_hash
proposals = self.backend.propose(
    state=prior_state, goal=goal, question_id=question_id,
    options=options, available_tools=self.executor.tool_names(),
    n_candidates=max(1, int(n_candidates)),
)
if not proposals:
    raise CoreError("模型后端未返回任何候选提案")
```

- `CandidateProposal`（`llm.py:30-41`）：`candidate_id`、`judgment`（`Choice/Score/Noul`，含**原始概率**）、`action`（`name/tool/args/step_kind`，不得含派生字段）、`expected_patch`、`raw_prob`、`estimated_cost`、`rationale`、`selection_score`。
- 两个后端：`OpenAICompatibleBackend`（`llm.py:151-302`）与 `DeterministicSimBackend`（`llm.py:305-412`）。
- 注意：`backend.propose()` 的入参**不含** `memory`、`imprint`、历史误差或校准器状态；`goal`/`options` 为字符串，`available_tools` 仅工具名列表。模型看不到"上次错在哪"。

### 3.2 [2] Compare：多候选择优与候选比较记录（`engine.py:144-175`, `202-208`）

```python
ranked = sorted(
    proposals,
    key=lambda p: (-float(p.selection_score), float(p.estimated_cost), p.candidate_id),
)
winner = ranked[0]
comp_count = self._record_comparisons(proposals, winner)
```

- `_record_comparisons`（`144-175`）：仅当 `len(proposals) >= 2` **且** `selection_eval_set_id is not None` 时写入，否则返回 0（**静默跳过**）。
- 对**每个候选**（含胜出者）写一条记录：`提案哈希 = digest({id, action, patch})`、`候选全体哈希 = digest([{id, score, cost} ...])`、`候选ID`、`eval_set_id`、`得分`、`cost`、`淘汰理由`（胜出者为空串）、`判定器哈希 = self.judge_hash`；本地调 `session.record_comparison(**fields)`，远程调 `session.compare(**fields)`。
- L0 侧 `make_comparison_record`（`silicon_core/__init__.py:350-368`）强制 `eval_set_role` 必须为 `择优`（`role != "择优"` 抛 `EnumViolation`），且 `eval_set_id` 必须在判据三集合登记哈希内（`SetNotRegistered`）。

**关键判断（A）**：排序依据 `selection_score`、`estimated_cost` 都是**候选自报字段**。`llm.py:130-137`：

```python
est_cost = max(0.0, float(obj.get("estimated_cost", 0.0)))
...
sel_score = float(obj.get("selection_score", raw_prob))
```

- `selection_score` 无范围/有限性校验；模型可输出任意大值以自我抬升。
- `silicon_world` 内**没有任何位置调用** `CriterionPlugin.selection.score(...)` 或使用 `criterion.selection` 的 `EvalSet` 评分函数（本轮 `grep` 仅见 docstring/引用，无调用）；演示/测试只传 `crit.selection.set_id`。
- 因而"反事实比较"的实质 = **按 LLM 自评分 + 自报成本稳定排序 + 把分数入账**；选择集评分器未参与选择，仅作为登记的集合身份被校验。`judge_hash` 只写进候选比较记录，未写进裁决留痕或观测记录；若 `selection_eval_set_id` 为空，账本上没有任何校准器指纹。

### 3.3 [3] Calibrate：概率校准（`engine.py:210-211`）

```python
cal_judgment = self.calibrator.calibrate_judgment(winner.judgment)
```

- **只校准胜出候选**的判断对象（`Choice/Score/Noul` 的 `prob` 字段被替换为校准值，`calibration.py:185-207`）；其余候选的概率在比较阶段已用完并被丢弃。
- `engine.py:139`：`self.calibrator = calibrator or ProbabilityCalibrator()`；未拟合校准器的 `calibrate()` **恒等返回原概率**（`calibration.py:177-183`），且引擎不检查 `fitted`、不报错、不告警。演示显式传入了已拟合 `cal`（`world_demo.py:52-61, 124`）；`tests/test_world.py` 的两个端到端循环（`342-378`, `406-468`）**未传校准器**，走恒等路径。
- `raw_prob` 字段在引擎中未被使用（`CandidateProposal.raw_prob` 只在 `llm.py` 一致性聚合内使用；引擎直接用 `judgment.prob`）。

### 3.4 [4] 动作前状态预测（`engine.py:213-221`）

`predicted_state = prior_state.apply(winner.expected_patch)`。这是**符号补丁应用**，不是学习到的转移函数；预测完整保留 `expected_patch`、`prior_state_hash`、`confidence`（=校准后的 `prob`）与 `rationale`。

### 3.5 [5] Gate：L0 治理微内核裁决（`engine.py:223-255` + `silicon_core/session.py:177-254`）

引擎先收敛动作字段（`engine.py:223-232`）：

```python
clean_action = {
    "name": winner.action.get("name", ""),
    "tool": winner.action.get("tool"),
    "step_kind": winner.action.get("step_kind", "候选比较"),
}
if "eval_set_id" in winner.action:
    clean_action["eval_set_id"] = winner.action["eval_set_id"]
if "score" in winner.action:
    clean_action["score"] = winner.action["score"]
```

**注意：`clean_action` 没有 `args`**（`args` 在 `engine.py:259` 单独取出，仅用于执行器）。

随后 `Session.step_once`（本地，`session.py:177-254`）或 `RemoteSession.step`（远程 `remote.py:162-175`, `382-385`）执行 L0 裁决：

1. **派生字段守卫**：`action` 不得含 `is_risky` / `eval_set_role` / `status`（`session.py:180-182`；`silicon_core/__init__.py:211`）。
2. **阈值查表**：`threshold = criterion.threshold_of(question_id)`；未登记 → `CoreError`（`session.py:187-190`；`criterion.py:120-125`）。`question_id` 在演示中为 `next_step`，阈值 `0.65`（`world_demo.py:49`）；测试中为 `world_action`，阈值 `0.6/0.75`。
3. **固化**：`freeze(judgment, threshold=threshold)`（`judgment.py:91-140`）：生成 `FrozenJudgment`，`content` 用 `MappingProxyType` 包装，`product_hash = digest(body)`；`passed = prob >= threshold`；**`Noul` 无论概率多少一律 `passed=False`、`verdict="弃权"`**（`judgment.py:125-128`）；未过阈值 `verdict="未达阈值"`（`129-130`）；否则 `verdict = picked`（Choice）或数值字符串（Score）。随后 `fj.verify()` 重算产物哈希（`session.py:193-195`）。
4. **未通过分支**：写留痕（`choice=fj.verdict`, `gate_allowed=False`），`status` 派生为 `中止`（`make_record` `silicon_core/__init__.py:318-321`），返回 `allowed=False`，原因「判断未通过（…），不得执行」（`session.py:198-211`）。
5. **沙箱档位**：若工具声明 `is_irreversible` 且 `not SandboxTier.allows_class_a(sandbox_tier)` → 拒绝（`session.py:216-231`）。**`allows_class_a` 对档位 1、2、3、4 都返回 True，仅第 5 档拒绝**（`governance.py:35-43`）→ 规则档（3）与步数档（4）仍允许不可逆动作。演示 `rm_world` 是"不可逆"，被远程 `deny_tools` 拦截，而非档位拦截（`world_demo.py:67, 80`）。
6. **机械闸门**：`is_risky` 由**工具注册表**派生（`decl.is_risky if decl else False`），`gate_input = {**action, "is_risky": is_risky}`，`cost` 补入；`hooks.gate(gate_input)`（`session.py:233-237`；`governance.py:74-97`）。`is_risky=False` 直接放行且不调用钩子；`is_risky=True` 必须有 `pre_tool_use` 且返回合法 `HookResult`，缺失/异常/非 bool 均 fail-closed。若工具未在注册表声明 → `decl=None` → `is_risky=False`（`session.py:233`），**非高风险放行**（这是一个显著的"声明不一致"耦合风险，见 9.1 G7）。
7. **记录**：写留痕记录（`judgment_hash`、`question_id`、`choice`、`action`、`tool`、`step_kind`、`eval_set_id`、`score`、`cost`、`duration`、`gate_allowed`、`turn/step`），派生 `eval_set_role`、`is_risky`、`status`；`status = "完成" if gate_allowed else "中止"`（`make_record` `silicon_core/__init__.py:302-347`）。返回 `allowed=gate.allow`、`reason=gate.reason`、`rec_hash`。
8. **远程路径**：`RemoteSession.verify()` 返回 `(chain_ok, where, length)`；`step` 返回 `outcome.allowed/reason/rec_hash` 与 `record.choice`；**服务端** `build_judgment` 把 wire JSON 还原为类型化判断后再 `Session.step_once`（`remote.py:63-79, 162-175`），固化在服务端完成。服务端钩子由 `hooks_from_spec` 构造（`remote.py:44-60`）——**只有 `deny_tools` 守卫 + `BudgetGuard` + stop 钩子，没有 HITL**。

### 3.6 [6] Execute：隔离沙箱执行（`engine.py:257-262` + `sandbox.py:297-332`）

```python
tool_name = clean_action.get("tool")
tool_args = winner.action.get("args") if isinstance(winner.action.get("args"), dict) else {}
exec_res = self.executor.execute_if_allowed(
    allowed=allowed, verdict=verdict, tool_name=tool_name, args=tool_args,
)
```

`GovernedExecutor.execute_if_allowed`（`sandbox.py:310-332`）：

- `not allowed` → 返回 `ok=False`，错误「L0 闸门拒绝，未执行任何工具」，**零副作用**（`315-319`）；
- `verdict == "不启动" or tool_name is None` → 返回 `ok=True, output="不启动"` 的无操作结果（`320-324`）；
- `tool_name` 不在自身 `_specs` → `ok=False`，fail-closed（`325-331`）；
- 否则 `self.sandbox.execute(spec, args or {})`。

**注意工具注册表双轨**：Session/RemoteSession 用 `ToolRegistry` 判风险，`GovernedExecutor` 用自己的 `_specs: Dict[str, ToolSpec]` 判可执行；`WorldModelEngine.__init__` 不校验两者一致。若某工具只在 `_specs` 而不在 `ToolRegistry`，L0 会按 `is_risky=False` 放行，随后执行器照常执行（详见 9.1 G7）。

### 3.7 [7] Observe：观测、误差与入链（`engine.py:263-298` + `session.py:266-301`）

```python
if allowed and verdict != "不启动" and tool_name is not None:
    observed_state = self.env.apply_execution(
        tool_name=tool_name, args=tool_args, exec_result=exec_res,
    )
    pred_for_error = prediction.predicted_state
else:
    observed_state = self.env.current_state()
    pred_for_error = prior_state if verdict == "不启动" else prediction.predicted_state

err, diffs = compute_prediction_error(pred_for_error, observed_state)
```

**三种分支语义（A）**：

| 分支 | 是否执行沙箱 | observed_state | pred_for_error | 误差含义 |
|---|---|---|---|---|
| `allowed=True` 且 `verdict != "不启动"` 且 `tool` 非空 | 是（由 `execute_if_allowed` 决定） | `env.apply_execution(...)`（工具成功且有 `observed_patch` 才应用，再叠加扰动） | `prediction.predicted_state` | 预测补丁 vs 真实环境反馈（但含执行失败/未注册 spec 情形：执行失败时环境常不变，误差反映"预测改变但没改成"） |
| `allowed=True` 且 `verdict == "不启动"` | 否（返回 no-op ok=True） | `env.current_state()`（不变） | `prior_state` | **恒 0**（除非环境自行漂移，但 `SimulatedWorkspaceEnv` 只在 `apply_execution` 里变） |
| `allowed=False`（阈值未过/闸门拒绝/档位拒绝） | 否 | `env.current_state()`（不变） | `prediction.predicted_state` | 模型预测要变但被闸门拦下 → 正误差；模型预测不变则 0 |

- 观测入链（`engine.py:278-298`）：本地 `session.record_observation(...)`，远程 `session.observe(...)`；字段 `action_rec_hash`、`prior_state_hash`、`predicted_state_hash`（用 `pred_for_error.state_hash`）、`observed_state_hash`、`prediction_error`、`exec_ok=bool(exec_res.ok and allowed)`、`observed_at`。
- L0 `record_observation`（`session.py:266-301`）强制：
  1. `action_rec_hash` 必须在账本中（`find_rec_hash` 非空），且目标记录字段集必须等于"留痕"字段集（`273-279`）；
  2. 若原裁决 `status != "完成"` 则 `exec_ok` 不得为 True（`280-282`）——注意 `status` 仅由 `gate_allowed` 派生，**门放行即"完成"**，与工具是否实际执行成功无关；
  3. 每条留痕最多一条观测记录，重复写入抛错（`283-289`）；
  4. `make_observation_record`（`silicon_core/__init__.py:471-503`）校验四个哈希为 64 位小写十六进制、`prediction_error ∈ [0,1]` 有限、同哈希⇔误差 0、异哈希⇒误差>0、`exec_ok` 真 bool、`observed_at` 非负有限，最后 `rec_hash = digest(record)`。
- 观测记录**不包含** `diffs`、动作参数、工具输出、沙箱档位或状态内容；`diffs` 只传给内存 `ingest_observation(detail=...)`。
- 关键语义缺陷（A）：`不启动` 时 `pred_for_error` 被直接替换为 `prior_state`，而演示/仿真环境不执行就不变，因此**任何弃权都记 0 误差**；即便模型本来为 `不启动` 候选预测了非空补丁也会被忽略。演示周期 2 实测 `预测误差=0.0000`、`结论=不启动`、`放行=True`（`world_demo.py:137-142` 输出）。这等于给"不预测/不行动"发满分，长期会鼓励模型用弃权刷低误差。

### 3.8 [8] Memory：三库更新（`engine.py:300-321`）

```python
imprint = None
if isinstance(self.session, Session):
    self.memory.add_summary(
        text="goal=%s cand=%s allowed=%s err=%.4f" % (...),
        evidence_handles=(action_rec_hash, obs_rec["rec_hash"]),
        tags=("cycle", winner.candidate_id), created_at=obs_ts,
    )
    imprint = self.memory.ingest_observation(
        ledger=self.session.ledger, obs_record=obs_rec, detail=canonical(diffs),
    )
    self.memory.push_working_item(
        text="step=%s action=%s err=%.4f" % (...),
        kind="observation", rec_hash=obs_rec["rec_hash"], created_at=obs_ts,
    )
```

- **仅 `Session`（进程内）执行**；`RemoteSession` 路径整段跳过。演示使用 `RemoteSession`（`world_demo.py:117-126`），因此演示全程 `memory.summaries == []`、`memory.imprints == []`，三库记忆在演示中未被展示/验证。
- 即使本地路径，`add_summary` 写入的两条句柄在后续 `verify_status(ledger)` 时会被核验为「证据」（都是账本内哈希）；这条摘要文本只含 goal/候选/allowed/err，不含状态或动作细节。
- 默认 `surprise_threshold=0.25`；演示周期 1 误差 0.1667 < 0.25 且 `exec_ok=True`，即便本地路径也不会生成免疫印记（见 6.3）。测试 `tests/test_world.py:342-378` 用额外扰动使误差 ≥ 0.25，从而断言 `imprint is not None`。

### 3.9 返回与两条真实轨迹

`CycleOutcome`（`engine.py:83-99`）：`allowed`、`reason`、`verdict`、`winning_candidate_id`、`comparison_count`、`action_rec_hash`、`observation_rec_hash`、`prior_state_hash`、`predicted_state_hash`、`observed_state_hash`、`prediction_error`、`exec_result`、`imprint`。

| 轨迹 | 输入 | 结果（A） |
|---|---|---|
| 演示周期 1（远程 + 扰动 `measured_noise=0.12`） | `goal="stabilize-bus-a"`, `question_id="next_step"`, `options=("执行","不启动")`, `n_candidates=2` | 候选：`sim-probe`(0.86, cost .01) vs `sim-apply`(0.91, cost .02) → 胜出 `sim-apply`；比较记录 2；L0 放行 True；工具 `apply_step`（高风险）在无 HITL 的远程闸门下执行；观测多出 `measured_noise` → 误差 `0.1667`（=1/6）；`action_rec_hash=73a1b0230fa02920…`、`obs=6bf8af56cb15066c…` |
| 演示周期 2（`goal_achieved=True` 后） | `n_candidates=1` | 后端返回 `sim-stop`（Choice 不启动 0.95，selection 1.0）；L0 `verdict=不启动`, `allowed=True`；`execute_if_allowed` 返回 no-op ok；`pred_for_error=prior_state`，观测不变 → 误差 `0.0000` |
| `tests/test_world.py:381-403`（校准拦截） | 阈值 0.75；校准器在 4 正/6 负样本上拟合（模型总报 0.90） | 校准后 0.90 被压低 < 0.75 → `allowed=False`，原因含「未达阈值」，沙箱未执行，环境 `goal_achieved` 仍为 False；观测仍入链（`exec_ok=False`） |

### 3.10 与 L0 的耦合点清单

| # | 耦合点 | 位置 | 说明 |
|---|---|---|---|
| 1 | 会话类型约束 | `engine.py:133-134` | 只接受 `Session` 或 `RemoteSession` 本体 |
| 2 | 判据阈值查表 | `engine.py:234-255` → `session.py:187-191` | `question_id` 未登记阈值直接 `CoreError`，周期中止 |
| 3 | 固化与哈希 | `judgment.py:91-140` | `freeze` 后 `passed` 由 `prob >= threshold` 决定；`Noul` 恒不过 |
| 4 | 派生字段防伪 | `llm.py:96-103`；`engine.py:224-232`；`session.py:180-182` | 模型 action 白名单剥离 `is_risky/status/eval_set_role`；L0 再拒 |
| 5 | 候选比较只许选择集 | `engine.py:144-175`；`silicon_core/__init__.py:350-368` | `record_comparison` 校验角色 `择优`；`selection_eval_set_id` 需为已登记集合 |
| 6 | 沙箱档位 | `session.py:216-231`；`governance.py:24-43` | 仅不可逆动作 + 档位 5 拒绝；高风险靠 HITL 钩子 |
| 7 | 工具风险派生 | `session.py:213-237` | `is_risky` 从 `ToolRegistry` 派生，不读 action 自报 |
| 8 | 观测记录绑定 | `engine.py:278-298`；`session.py:266-301`；`silicon_core/__init__.py:471-503` | 绑定 `action_rec_hash`、校验 status/exec_ok、去重、哈希-误差自洽 |
| 9 | 留出集防污染 | `criterion.py:89-110`, `165-172`；`session.py:119-135`；`memory.py:60-65` | 三集合不相交校验、留出集一次性确认与跨创世计数、免疫印记拒绝 `确认` |
| 10 | 账本与复算 | `world_demo.py:76-88`, `163-170`；`verify_ledger.py` | SQLite WAL + 锚文件 + 跨创世计数 + 外部终止标记 + 第三方离线复算（本轮普通模式通过） |

---

## 4. 校准器数学（`calibration.py` + `llm.py` 一致性聚合）

### 4.1 原始概率的两种来源

1. **模型口头概率**：`_parse_proposal_json` 读取 `prob`，非法/越界置 0.0（`llm.py:88-94`）。`deterministic` 后端也给出硬编码口头概率（0.85/0.88/0.95 等）。
2. **多样本一致性频率**：`estimate_consistency_prob(votes)`（`calibration.py:111-118`）取多数票及其出现频率；平票按选项字符串字典序确定性打破。`OpenAICompatibleBackend` 在 `consistency_draws > 1 且 n_candidates == 1` 时，用 K 次采样（`temperature=0.4`，`llm.py:259-265`）多数票及频率替换口头 `prob`（`llm.py:279-301`）。若多数票是 `"__NOUL__"`，直接返回 `raw_proposals[0]`（保留第一次提案原样，包括其口头概率）。
   - 语义提醒：投票频率衡量的是**自一致性**（self-consistency），不是"答对概率"；全票一致时频率=1.0，仍可能是系统性错误。且 `"__NOUL__"` 把不同弃权理由合并为一个桶。

### 4.2 Platt Scaling 实现（`calibration.py:121-218`）

- 输入：`CalibrationSample(raw_prob, correct)`（`50-60`）；至少 2 条（`135-136`）。
- 特征：`x = logit(p_raw) = ln(pc/(1-pc))`，其中 `pc = clamp(p_raw, 1e-6, 1-1e-6)`（`37-39`）。
- 映射：`p_cal = σ(a·x + b)`，`σ` 为数值稳定实现（`42-47`）；输出四舍五入到 6 位并夹在 `[0,1]`（`183`）。
- 目标：带 L2 正则的负对数似然（逻辑回归）：
  $$\mathcal{L}(a,b)=\frac{1}{n}\sum_{i=1}^{n}\left[\log(1+e^{a x_i+b})-y_i(a x_i+b)\right]+\frac{\lambda}{2}\left[(a-1)^2+b^2\right]$$
  梯度（`148-157`）：
  $$g_a=\lambda(a-1)+\frac{1}{n}\sum_i (p_i-y_i)x_i,\qquad g_b=\lambda b+\frac{1}{n}\sum_i (p_i-y_i)$$
- 优化：全批量梯度下降，初始化 `a=1, b=0`；默认 `l2=1e-2, steps=400, lr=0.1`（`132-133`, `146`）；每步后**硬夹 `a >= 0.05`**（`158-160`），保证校准映射单调不减（原始概率越高，校准后概率不降）；无早停/收敛阈值；无训练-验证划分；无样本权重。
- `fitted=False` 时 `calibrate` 恒等返回（`177-183`），`to_dict/from_dict` 可序列化 `slope/intercept/fitted`（`209-218`）。

### 4.3 ECE 与 Brier（`calibration.py:76-108`）

- **Brier Score**（`76-85`）：
  $$\mathrm{Brier}=\frac{1}{n}\sum_{i=1}^n (p_i-y_i)^2,\quad y_i\in\{0,1\}$$
  越低越好；范围 `[0,1]`。注意它与 ECE 不同，同时惩罚分辨率与校准（"全对且完美校准"才为 0 的说法在 docstring `77` 略不严谨：全对但报 0.5 时 Brier 非 0）。
- **ECE**（`88-108`）：等宽 `n_bins=10` 分箱，`idx = min(n_bins-1, int(p*n_bins))`（`p=1.0` 归末箱）；空箱跳过：
  $$\mathrm{ECE}=\sum_{b=1}^{B}\frac{|B_b|}{n}\left|\overline{p}_b-\overline{y}_b\right|$$
  越低越好。
- 拟合前后 ECE/Brier 在同一批 `samples` 上计算（`142-143`, `166-175`）——**样本内（in-sample）指标**，无留出/交叉验证，小样本下必然乐观。

### 4.4 实测数值与解读（A）

- 演示 8 条样本：4 条高概率正确（0.90/0.88/0.85/0.80），4 条低概率错误（0.70/0.30/0.20/0.15）。拟合结果 `a=2.180338, b=-1.53818`：
  - 校准前 `ECE=0.240000`、`Brier=0.091175`；校准后 `ECE=0.124942`、`Brier=0.047718`（与演示打印一致）。
  - `calibrate(0.90)=0.962763`、`calibrate(0.92)=0.977838`、`calibrate(0.15)=0.004868`。
  - **解读**：由于这批样本"高概率全对、低概率全错"高度可分，Platt 学到 `a>1`，是**锐化**而非压缩；印证校准方向完全由数据决定，不能假定 Platt 总是"打压过度自信"。
- `tests/test_world.py:129-145` 的"过度自信"数据（0.92 一半正确一半错误；0.30 多数错误）拟合后 `calibrate(0.92) < 0.70`，测试通过；`tests/test_world.py:381-403` 以 4 正 6 负样本把 0.90 压低到阈值 0.75 以下，从而拦截执行。
- 校准器只对 `Choice/Score/Noul` 的 `prob` 做映射（`calibrate_judgment`, `185-207`）；不校准 `selection_score`、`estimated_cost`、`prediction_error`。

### 4.5 校准器定位与局限（A + 推断）

1. **默认未拟合不拦截**：`engine.py:139` 默认 `ProbabilityCalibrator()` 为恒等；系统不要求 `fitted=True`，也不提供启动时 fail-closed。文档声称"拒信未校准口头置信度"（`calibration.py:2-9`）只在调用方显式传入已拟合校准器时成立。
2. **校准对象错位**：校准的是"判断概率（所选动作/选项正确的置信度）"，不是"状态转移预测 `expected_patch` 正确的概率"；`StatePrediction.confidence` 复用了判断概率（`engine.py:219`）。真正的世界模型校准应度量转移预测的可靠度（如 per-fact/区间覆盖）。
3. **标签来源缺失**：`CalibrationSample.correct` 是外部手填 bool；引擎运行时不产生"该判断是否正确"的标签（观测记录只有 `prediction_error` 与 `exec_ok`，没有 `correct` 映射）。`CriterionPlugin.calibration` 校准集从未被 `silicon_world` 读取（仅 `calibration.py:7` docstring 提及）；演示里 `cal-1/cal-2` 只是占位用例 ID，拟合用的 8 条样本是硬编码合成数据（`world_demo.py:46-58`）。
4. **样本内评估与样本量**：无 train/val 切分、无 bootstrap 置信区间、无最少样本量门槛（仅 ≥2）；8 条样本得到 `a=2.18` 方差极大。无可靠性图（reliability diagram）。
5. **无漂移监测/重校准**：校准器拟合一次即按对象持有（可变 `self.slope/intercept/fitted`），`engine.judge_hash` 仅在构造时 `digest` 一次（`engine.py:142`）；若运行中改校准器参数，`judge_hash` 过期且不会自动更新。无按工具/领域/时间窗的滑动重校准，无校准退化告警。
6. **未做多域拆分**：所有 `question_id` 共用一个校准器，不同问题难度混合会掩盖失准；按 `question_id` 分层校准是低成本改进。
7. **极端值处理**：`logit` 用 `eps=1e-6` clamp，`p=0/1` 被映射到约 ±13.8，Platt 后可输出极接近 0/1；对"完全错误的历史"无平滑。
8. **校准概率只用于 L0 阈值**：阈值 `threshold_of(question_id)` 在判据插件里静态登记，不从校准结果/判错代价推导；演示阈值 0.65 与校准器分开硬编码（`world_demo.py:49`, `52-58`），"阈值按判错代价设定 → 在真实日志上校准 → 固化"目前只实现了中间一环。

---

## 5. LLM 适配器与离线仿真后端（`llm.py`）

### 5.1 `CandidateProposal` 与 `ModelBackend`

- `CandidateProposal`（`30-41`）：`judgment` 为 `Choice/Score/Noul`（含未校准概率）；`action` 为 `name/tool/args/step_kind`；`expected_patch: StatePatch`；另有 `raw_prob`、`estimated_cost`、`rationale`、`selection_score`。全部 frozen。
- `ModelBackend.propose(...)`（`44-57`）签名固定：`state, goal, question_id, options, available_tools, n_candidates`——无记忆、无历史误差、无领域 schema、无预算/延迟约束。返回类型列表。

### 5.2 `OpenAICompatibleBackend`（`151-302`）

- 配置（`160-186`）：
  - `base_url`：`SILICON_LLM_BASE_URL` 或默认 `https://api.deepseek.com/v1`；
  - `api_key`：参数 > `SILICON_LLM_API_KEY` > `DEEPSEEK_API_KEY` > `OPENAI_API_KEY` > 空（本地 Ollama 可留空）；
  - `model`：`SILICON_LLM_MODEL` 或默认 `deepseek-chat`；
  - `timeout_s=30.0`、`consistency_draws=1`、可注入 `transport`（测试用 mock）。
- 请求（`200-219`, `188-198`）：`POST {base_url}/chat/completions`；头 `Content-Type: application/json`，有 key 时加 `Authorization: Bearer …`；体仅含 `model`、`messages`、`temperature`（默认 0.2；多采样时 0.4，`llm.py:264`）、`response_format={"type":"json_object"}`；`urllib.request.urlopen` + `json.loads`。
  - **无** `max_tokens`、`seed`、`top_p`、`logprobs`、流式、重试/退避/限流处理、代理/证书配置、成本/token 统计。
- 提示词（`221-243`）：
  - system：要求只返回严格 JSON、禁止 markdown 围栏、禁止在 `action` 中填 `status/is_risky/eval_set_role`；字段说明 `question_type ('Choice'|'Score'|'Noul')`、`picked`（须在 options 内）、`prob`、`rationale`、`estimated_cost`、`selection_score`、`action ({name, tool, args, step_kind})`、`expected_patch ({set_facts, remove_facts})`。
    - 注意提示词只列了 `set_facts/remove_facts`，未告知模型 `StatePatch` 还支持实体/关系/不确定度；也未给出 fact/entity/relation 的领域 schema 或示例。
  - user：`canonical({"goal", "question_id", "options", "available_tools", "world_state": state.content_dict(), "world_state_hash": state.state_hash})`——整份状态原样塞入，无长度裁剪/摘要。
- 多样本生成（`245-302`）：`draws = max(n_candidates, consistency_draws)`；每次调用 `_call_once` 并 `_parse_proposal_json`；任何 `URLError/TimeoutError/OSError/ValueError/CoreError` 都转成 `Noul(..., 0.0)` 提案（`269-277`）。
  - **当 `consistency_draws > 1` 且 `n_candidates > 1` 时**：实际发起 `max` 次调用，但只返回 `raw_proposals[:n_candidates]`（`302`），多余采样被丢弃且不做聚合；若想两候选都带一致性概率，做不到。
  - 仅当 `n_candidates == 1` 且 `consistency_draws > 1` 时聚合多数票（`280-301`）。

### 5.3 `_parse_proposal_json` 的失败语义（`60-148`）

| 情形 | 处理 | 行号 |
|---|---|---|
| JSON 非法 / 非对象 | `Noul(0.0)`，`action={"name":"不启动","tool":None,"step_kind":"候选比较"}`，空补丁 | `68-86` |
| `prob` 非法/越界 | `raw_prob = 0.0`，但仍按 `question_type` 构造（如 `Choice` prob=0.0） | `88-94` |
| `question_type` 缺省 | 默认 `"Choice"` | `88` |
| `question_type` 未知 | `Noul(0.0)` | `126-128` |
| `Choice.picked` 不在 `options` | `Noul(0.0)` + 动作清为「不启动」 | `117-123` |
| `action` 含 `is_risky/status/eval_set_role` 等 | 白名单只保留 `name/tool/args/step_kind`，多余字段丢弃（测试 `tests/test_world.py:156-187` 验证） | `96-103` |
| `expected_patch` 解析抛 `CoreError` | **静默替换为空 `StatePatch()`** | `104-107` |
| `estimated_cost` | `max(0.0, float(...))`，非法→0.0 | `130-133` |
| `selection_score` | `float(obj.get("selection_score", raw_prob))`，非法→0.0；无范围/有限性校验 | `134-137` |
| 传输异常等 | 生成 `Noul(0.0)`、`rationale="transport_error"` | `269-277` |

其他观察（A）：`tool` 未校验是否在 `available_tools` 内；`args` 非 dict 时置空；`name` 缺失默认「不启动」；`rationale` 直接 `str()`；`Score.value` 非法→0.0。`Choice` prob=0.0 在阈值 >0 时会被 L0 拒绝，但若判据登记 `threshold=0.0`（`freeze` 允许 `0 <= threshold <= 1`，`judgment.py:122-123`），则 `0.0 >= 0.0` 会放行——"越界概率→0.0"并非在所有阈值配置下都 fail-closed（A/推断）。

### 5.4 `DeterministicSimBackend`（`305-412`）

- 可注入 `planner` 完全自定义（`312-333`）。
- 内置启发式（`335-412`）：
  1. 若 `state.facts["goal_achieved"] is True`：有「不启动」选项 → `sim-stop`（Choice 不启动 0.95, selection 1.0, 成本 0）；否则 `sim-noul`（Noul 0.9, selection 0.0）。
  2. 若 `"probe_world" in available_tools` 且有 options：`sim-probe`，选 `options[0]`，prob 0.85，score 0.86，cost 0.01，`expected_patch={"last_probed": goal, "probed": True}`。
  3. 若 `"apply_step" in available_tools` 且有 options：`sim-apply`，选 `options[0]`，prob 0.88，score 0.91，cost 0.02，`expected_patch={"step_applied": True, "goal_achieved": True}`。
  4. 否则 `sim-abstain`（Noul 0.2, score 0.0）。
- 语义注意：内置启发式**把 `options[0]` 直接当作执行选项**，两候选都选 `options[0]`；`sim-apply` 以更高 selection_score 胜出并执行「高风险」`apply_step`，与注释"先低成本观测"（`378`）并不一致（高成本高风险候选反而分高）。仅识别固定工具名/固定事实键，只适合作为 CI 黄金路径，不代表通用规划能力。

---

## 6. 沙箱与 HITL（`sandbox.py` + `governance.py` + `remote.py`）

### 6.1 `ToolSpec` / `ExecutionResult`（`sandbox.py:76-104`）

- `ToolSpec`：`decl: ToolDecl`（必须是本体）、`script: str`（非空 Python 脚本字符串）、`timeout_s > 0`、`description`。`ToolSpec` 的 `decl` 仅用于存储/声明，**`GovernedExecutor` 与 `Session` 都不读取 `spec.decl` 做风险校验**（Session 读自己的 `ToolRegistry`）。
- `ExecutionResult`：`ok, output, error, exit_code, duration_s, sandbox_tier, observed_patch`。`observed_patch` 由 runner 输出中的 `result.observed_patch` 解析为 `StatePatch`（`116-148`）。

### 6.2 `SubprocessSandbox`（`151-187`，档位 `RULES=3`）

- 以 `[python, "-I", "-c", _ISOLATED_RUNNER]` 启动子进程；`_ISOLATED_RUNNER`（`37-59`）从 stdin 读 JSON，`exec(compile(script, "<sandbox_tool>", "exec"), ns, ns)`，调用 `run(args)`，stdout 输出 `{"ok": ..., "result": ...}` 或 `{"ok": false, "error": traceback}`；非 dict 结果包成 `{"output": res}`。
- 隔离手段：新子进程（内存隔离）、`-I` 隔离模式、`cwd=临时目录`（`tempfile.TemporaryDirectory`，用后清理）、`_clean_env()` 仅保留白名单 `PATH/SYSTEMROOT/WINDIR/COMSPEC/LANG/LC_ALL/TMP/TEMP/TMPDIR` 并设置 `PYTHONNOUSERSITE=1/PYTHONUTF8=1`（`62-73`），**不把 API Key/Token 漏给子进程**（测试 `tests/test_world.py:231-252` 验证 `SILICON_LLM_API_KEY` 不可见）；`communicate(timeout=timeout_s)` 超时 `proc.kill()`。
- **隔离边界（A 级代码事实 + 推断）**：子进程与主进程同用户、同文件系统、同网络命名空间；临时 cwd 不是 chroot，工具脚本理论上可读写任意用户可访问路径、发起网络请求；仅环境变量被清洗。文档 `153-155` 也诚实声明"不提供内核级网络/命名空间隔离"。适合"防误操作/防凭据泄漏/防死循环"的规则级隔离，不适合作为对抗恶意代码的强隔离。
- 超时强杀后 `proc.communicate()` 回收输出；`ExecutionResult(ok=False, exit_code=-1, error="沙箱执行超时…")`。

### 6.3 `DockerSandbox`（`190-254`，档位 `NATIVE=1`）

- `is_available()`（`204-213`）：`shutil.which("docker")` 且 `docker info` 3 秒内返回码 0。
- 启动参数（`223-234`）：`docker run --rm -i --network=none --cap-drop=ALL --security-opt=no-new-privileges:true --user=nobody --read-only --memory=128m --cpus=0.5 python:3.11-alpine python -I -c <runner>`；通过 stdin 传 JSON，零命令行拼接。
- 不可用 → `ok=False, exit_code=-2`，fail-closed 拒绝执行（`216-221`）；超时 `timeout_s + 5.0` 后 kill 进程（`241-250`）。
- 注意：默认镜像 `python:3.11-alpine` 未按 digest 钉住；`--read-only` 下若工具需写临时文件会失败（runner 只在内存执行）；未加 `--pids-limit`/seccomp 自定义；远程主机需预拉镜像。
- `detect_best_sandbox()`（`257-261`）：Docker 可用 → `DockerSandbox`（tier 1），否则 `SubprocessSandbox`（tier 3）。

### 6.4 `GovernedExecutor`（`297-332`）

见 3.6。要点：只有 L0 明确 `allowed=True` 且 `verdict != "不启动"` 且 `tool_name` 非空且工具在自身 `_specs` 注册时才调用沙箱；否则零副作用短路/失败。`tool_names()` 把自身 specs 的键排序后提供给后端作为 `available_tools`（`307-308`）。

### 6.5 HITL：`make_hitl_guard`（`264-294`）

- 输入 `approver: Callable[[dict], bool]`、`timeout_s > 0`（拒绝 bool/≤0）。
- 每次审批新建单线程 `ThreadPoolExecutor`，`fut.result(timeout=timeout_s)`：
  - 超时 → `HookResult(False, "HITL 审批超时…→ fail-closed 自动否决")`，`shutdown(wait=False, cancel_futures=True)`（`281-283`）；
  - 异常 → `HookResult(False, "HITL 审批异常 → fail-closed…")`（`284-286`）；
  - 返回值非 `bool`（如字符串 `"yes"` 或 `0/1`）→ 拒绝（`288-289`）；
  - `False` → 拒绝；`True` → 放行（`290-292`）。
- 测试 `tests/test_world.py:270-279` 覆盖超时/异常/非 bool/批准四种情形，均通过。
- **推断（未实测，D 级）**：`shutdown(wait=False)` 不会终止已在线程池中运行的 `approver`；`ThreadPoolExecutor` 工作线程在 CPython 中由退出钩子 join，若审批回调永久阻塞，可能拖住进程退出。属于工程健壮性隐患，非核心事实。
- **接入现实**：
  - 本地引擎不自动装 HITL；需调用方 `compose_hooks(BudgetGuard(...).check, make_hitl_guard(...), stop=...)` 并构造 `Session`（见 `tests/test_world.py:343-351`）。
  - 远程服务端 `hooks_from_spec` 没有 HITL 分支；`gate` 配置只支持 `deny_tools` 与 `max_budget`（`remote.py:44-60`）。
  - 审批回调收到的是 `gate_input = {**clean_action, "is_risky": True}`；由于 `clean_action` 不含 `args`，**审批者看不到工具参数/目标路径/命令内容**，只能看到动作名、工具名与 `step_kind`。测试里的 `lambda a: True` 也未检查参数。
  - 因此"高风险动作必须人工确认"目前只在本地自定义钩子场景成立；演示采用的远程配置下高风险 `apply_step` 直接放行（`world_demo.py:76-85, 99-100, 127-132` 输出 `放行=True`）。

### 6.6 L0 沙箱档位与执行层一致性

- 档位语义（`governance.py:24-43`）：`NATIVE=1`、`REVIEW_MODEL=2`、`RULES=3`、`STEP_LIMIT=4`、`NONE=5`；`allows_class_a` 只对 5 返回 False。`Session.step_once` 仅当工具 `is_irreversible` 且档位不允许时拒绝（`session.py:216-231`）；高风险但可逆工具在任意档位（包括 5）只要 HITL 放行即可执行；不可逆工具在 3/4 档可执行。
- 客户端执行器使用的沙箱与 L0 宣告的 `sandbox_tier` **没有绑定校验**：远程 `attach` 返回 `sandbox_tier`（`remote.py:158-159`），但 `WorldModelEngine` 不读取、不比对；演示之所以一致是因为 `op_cfg["sandbox_tier"] = sandbox.tier` 由客户端探测后写入配置（`world_demo.py:75-79`）。在真实部署中运营方配置的档位与客户端实际使用的沙箱可能不一致，且账本未记录实际沙箱档位/镜像摘要。

---

## 7. 三库记忆、污染免疫与"洗髓"（`memory.py`）

### 7.1 三库 + 工作上下文

| 库 | 实现 | 持久性 | 说明 |
|---|---|---|---|
| 原始因果库 | L0 `Ledger`/`SQLiteLedgerStore` | 持久（SQLite WAL + 锚 + 计数日志） | 只读证据源，记忆层不改 |
| 知识摘要库 | `SummaryEntry`，`CausalMemory._summaries: List` | **仅内存** | 每条带 `evidence_handles`；地位由 `verify_status(ledger)` 实时派生 |
| 免疫印记库 | `ImmuneImprint`，`CausalMemory._imprints: List` | **仅内存** | 高误差/执行失败反例；仅允许 `择优`（禁 `确认`） |
| （附加）工作上下文 | `_working_context: List[Dict]` | 仅内存 | 滑动窗口，`prune_working_context` 做带句柄洗髓 |

### 7.2 摘要证据地位（`memory.py:23-45`, `87-114`）

`SummaryEntry.verify_status(ledger)`（`33-45`）：

1. 无句柄 → `"线索"`；
2. `ledger.verify()` 失败（链或字段被篡改）→ `"线索"`；
3. 任一句柄不是 64 位 `str` 或 `ledger.find_rec_hash(h) is None` → `"线索"`；
4. 全部通过 → `"证据"`。

`add_summary`（`87-106`）不自行声明地位，`summary_id = digest({text, handles, t})[:16]`；`valid_evidence(ledger)` / `clues_only(ledger)`（`108-114`）按实时核验分流。测试 `tests/test_world.py:284-304` 验证：有效句柄=证据，伪造 64 位哈希/空句柄=线索，账本被篡改（改 `cost`）后原"证据"摘要**立即降级**为线索。设计上这是 fail-closed 的证据溯源，很扎实。

局限（A）：`verify_status` 每次都调 `ledger.verify()`，`valid_evidence` 遍历每条摘要各调一次 → 复杂度 `O(摘要数 × 账本校验)`，大账本上性能差（推断）；`summary_id` 截 16 hex 有理论碰撞可能；摘要不持久化，进程重启即丢失；无去重/容量上限。

### 7.3 免疫印记（`memory.py:48-65`, `116-151`）

- 字段：`imprint_id`、`action_rec_hash`、`observation_rec_hash`、`prediction_error`、`failure_mode`、`target_role="择优"`、`detail`。
- `__post_init__`（`60-65`）：`target_role` 不在 `EVAL_ROLES` → `EnumViolation`；**`target_role == "确认"` → `EnumViolation("免疫印记禁止注入留出集，只能用于选择集或回归集")`**。测试 `tests/test_world.py:307-320` 验证构造与导出两端都拒绝 `确认`。
- `ingest_observation`（`116-145`）：
  1. `obs_hash = obs_record["rec_hash"]`、`act_hash = obs_record["action_rec_hash"]`；
  2. `ledger.find_rec_hash(obs_hash) is None` → `CoreError("观测记录尚未入链，不得生成免疫印记")`（`127-128`）；
  3. 读取 `prediction_error` 与 `exec_ok`；**若 `exec_ok and err < surprise_threshold` → 返回 `None`**（`129-132`）；即触发条件为 `not exec_ok or err >= surprise_threshold`；
  4. `mode = failure_mode or ("exec_failed" if not exec_ok else "high_prediction_error")`；
  5. `imprint_id = digest({act, obs, mode})[:16]`；`target_role` 固定 `"择优"`；追加到 `_imprints`。
- 默认 `surprise_threshold=0.25`（构造校验 `0 < t <= 1`，`71-74`）。
- `export_selection_counterexamples(target_role="择优")`（`147-151`）：校验 `target_role in EVAL_ROLES and target_role != "确认"`，返回 `["imprint-<id>", ...]`（只有 ID，不含 detail/误差/哈希）；**`target_role="标定"` 实际被允许**，与模块 docstring（`10-11` 行"仅允许…选择集（role=择优）或回归测试集"）存在轻微口径不一致。
- **演示未触发印记**：演示走 `RemoteSession` → `engine.py:302` 跳过整个 memory 段；即使改为本地 Session，周期 1 误差 `0.1667 < 0.25` 且 `exec_ok=True` → `ingest_observation` 返回 `None`。所以演示脚本并未展示"免疫印记"。测试 `tests/test_world.py:342-378` 用 `unexpected_sensor_drift=42` 制造 ≥0.25 误差才断言 `imprint is not None`。

### 7.4 带句柄"洗髓"：`prune_working_context`（`memory.py:153-194`）

- `push_working_item(text, kind="log", rec_hash=None, created_at=0.0)` 追加条目（`155-161`）。
- `prune_working_context(ledger, max_items=8)`（`163-191`）：
  - 若 `len(working) <= max_items` 返回 `{pruned:0, archived_evidence:0, archived_clues:0}`；
  - `overflow = working[:-max_items]`，保留最后 `max_items` 条；
  - 对每条被挤出项：`handles = (rec_hash,) if 64位str else ()`；`add_summary(text[:200], handles, tags=("pruned", kind), created_at)`；调用 `entry.verify_status(ledger)` 统计 `archived_evidence` / `archived_clues`（`174-186`）。
- 测试 `tests/test_world.py:323-337`：一条带有效句柄 + 一条裸日志被挤出，`max_items=1`，结果 `{"pruned":2, "archived_evidence":1, "archived_clues":1}`，通过。
- 设计意义：用"带证据句柄的摘要归档"替代粗暴截断；无句柄内容只降级为线索，不伪装成证据。局限（A/推断）：`max_items` 未校验正数/非负；`text[:200]` 截断可能丢失细节；被归档条目仍永久留在 `_summaries` 无上限；每条都做一次 `ledger.verify()` 性能差；`prune_working_context` 在引擎主循环中**从未被调用**（`engine.py` 只 `push_working_item`），窗口会无限增长——除非调用方手动 prune。

### 7.5 污染免疫机制评估

**已经做实的部分（A）**：

1. **留出集隔离**：`CriterionPlugin.__post_init__` 校验三集合槽位角色正确且用例集合两两不相交（`criterion.py:89-110`）；`set_id` 由角色+用例内容派生、`content_key` 仅由用例内容派生（`criterion.py:29-43`），防改名重置计数。
2. **写入侧强制角色**：`make_comparison_record` 只允许 `role=择优`（`silicon_core/__init__.py:350-368`）；`make_record` 禁止 `确认` 角色用于非「一次性确认」的 `step_kind`（`329-333`），并在写入时原子消耗计数器（`335-345`）；`Session._resync_counters` 取链上计数与跨创世外部计数日志的最大值（`session.py:119-135`）。
3. **运行期反例隔离**：`ImmuneImprint` 构造与导出口双双拒绝 `target_role="确认"`（`memory.py:60-65`, `147-151`）；`CausalMemory` 默认导出只到 `择优`。
4. **观测绑定**：每条观测必须绑定一条已存在的裁决留痕，每条留痕至多一条观测（`session.py:266-301`）。
5. **账本锚定与第三方复算**：演示中 SQLite WAL + 锚文件 + 跨创世计数日志 + `terminate` 外部终止标记，`verify_ledger.py` 独立复算通过（普通模式）。

**缺口与风险（A + 推断）**：

1. **记忆与免疫是"只写不读"**：引擎在 `propose`、排序、校准、L0 闸门中均不读取 `memory`（`grep` 仅见写入点 `engine.py:303/310/315`）。免疫印记不会影响下一周期预测或候选，属于**被动档案**而非主动免疫；跨进程/跨会话也不存在。
2. **远程路径完全不记**：`engine.py:302` 只在本地 `Session` 写记忆；演示/生产更可能的远程部署下三库为空。
3. **内存态**：`SummaryEntry`/`ImmuneImprint`/工作上下文均为 Python list，无落盘/恢复；账本才是唯一持久证据。
4. **校准集与留出集保护未闭环**：`CriterionPlugin.calibration` 未接入任何拟合流程；免疫印记导出允许 `标定` 角色（虽不违反留出集隔离，但与"只去择优"的文档口径不一致）；印记只导出 ID，无法直接作为评测样本回放（需另接状态/动作详情）。
5. **反例生成依赖内存 `surprise_threshold`**：阈值可任意构造（`0<t<=1`），不同阈值会改变印记集合；未入账、未版本钉住。
6. **跨周期状态连续性未强制**：L0 `record_observation` 不校验本周期 `prior_state_hash` 等于上一条观测的 `observed_state_hash`，无法仅凭账本证明状态轨迹连续。

---

## 8. 关键判断：这算不算"世界模型"？

### 8.1 判定

**严格意义（机器学习/强化学习社区）：不算。**
**弱意义（"维护状态 + 预测动作后果 + 用观测纠偏"的决策闭环）：算一个符号化的、非学习的雏形。**

它当前究竟是什么，用一句话概括：

> **符号状态机（显式 WorldState + 确定性 StatePatch 应用 + 确定性误差）+ LLM 候选提议器（神经部分仅此）+ 离线 Platt 概率校准门 + L0 治理闸门/隔离沙箱 + 哈希链预测-观测记录 + 被动三库记忆** 的"世界模型外壳/审计运行环境"。

"神经-符号"的说法仅在以下意义成立：神经 LLM 负责生成候选动作与预期的符号补丁（把自然语言/世界状态转成符号变更），符号层负责状态更新、误差计算、阈值裁决与审计。**"世界"本身目前是工作区记账状态，不是被感知/被学到的环境。**

### 8.2 能力对照矩阵

| 世界模型核心能力 | 本实现 | 证据 |
|---|---|---|
| 显式信念/世界状态 | ✅ 有（扁平事实+实体+关系+不确定度，不可变、内容哈希） | `state.py:148-254` |
| 动作条件转移预测 | ⚠️ 弱：LLM 一次性给出符号补丁，无参数化转移函数、无概率分布 | `llm.py:60-148`；`engine.py:214` |
| 预测与观测比较 | ✅ 有确定性结构误差 `[0,1]`，与 L0 自洽约束对齐 | `state.py:283-350`；`silicon_core/__init__.py:471-503` |
| 从误差中学习/改进 | ❌ 无：误差→账本+内存，不回灌预测器/校准器/排序 | `engine.py:300-321`；`llm.py:47-56` |
| 多步 rollout / 前瞻规划 | ❌ 无：单步 `run_cycle`；`run_cycle` 不循环，无 rollout/beam/MCTS | `engine.py:177-337`；`world_demo.py:127-142` 手工调两次 |
| 候选反事实评估 | ⚠️ 名义有：排序用模型自报 `selection_score`/`cost`，未用选择集评分器/模拟 | `engine.py:203-207`；`llm.py:130-137` |
| 不确定性量化与传播 | ❌ 形式有 `uncertainties` 字段，但误差/门控/排序均不使用；无分布、无区间 | `state.py:155, 330-340`；`engine.py` 无读取 |
| 表征/感知学习 | ❌ 无编码器、无嵌入、无像素/传感器输入；观测来自手写工具脚本返回的 `observed_patch` | `sandbox.py:116-148`；`engine.py:68-80` |
| 概率校准 | ⚠️ 有 Platt/ECE/Brier，但只校准"判断概率"、默认可不拟合、离线手工拟合、无标签闭环 | `calibration.py`；`engine.py:139, 211` |
| 安全治理与审计 | ✅ 强：阈值固化、派生字段防伪、fail-closed 解析、沙箱、HITL 钩子（本地）、留出集防污染、哈希链 | 第 6、7 节 |

### 8.3 与"真正的学习型世界模型"的差距

> 以下为领域一般知识（B/C 级背景，仅作对照，非本项目代码证据）。

| 范式 | 核心做法 | 与 `silicon_world` 的差距 |
|---|---|---|
| **学习动力学模型**（PILCO、神经 ODE、Dreamer/RSSM 等） | 从交互轨迹学习 `f_θ(s,a)→s'`（或潜变量转移），用最大似然/MSE 训练，可多步 rollout，在潜空间规划 | 这里没有可训练参数；转移=LLM 文本补丁 + `WorldState.apply`；无轨迹数据集/训练循环/损失函数；无多步展开 |
| **视频世界模型**（生成式视频/世界模拟器） | 从大规模视频学习时空生成/预测，输出未来帧或潜表示，支持交互式条件生成 | 这里无像素/视觉输入，无生成模型，状态是扁平符号 KV；观测由工具脚本合成 |
| **JEPA / 联合嵌入预测架构** | 在表征空间预测目标（EMA target encoder），不重建像素，学习可预测的抽象表征；用于自监督表征学习 | 这里没有编码器/目标编码器/表征/能量函数；"预测"是显式符号 diff；不存在表示学习 |
| **基于模型的强化学习**（MuZero、Dreamer 系列等） | 学动力学 + 价值/奖励/策略，在学到的模型内做搜索/想象 rollout，策略随经验改进 | 这里无价值/奖励/策略网络，无搜索，无策略改进；候选排序是启发式/自评分；"动作"是外部工具的符号调用而非控制量 |
| **模型预测控制 / 数字孪生** | 有领域机理模型或高保真仿真器，多步预测+优化控制 | 这里的 `SimulatedWorkspaceEnv` 是手写 perturb/工具脚本，非机理/物理仿真；单步、无优化求解器 |

**差距的根因（A 级证据）**：
1. **没有"学习"的闭环**：`prediction_error` 是已观测事实的准确度量，但只写入 L0 观测记录与内存；`WorldModelEngine.run_cycle` 结束后没有任何参数更新、数据回流、提示词更新或策略改进。所谓"训练"仅存在于 `calibration.fit`（离线、手工样本）与下一代判据插件的外部人工流程。
2. **神经与符号的耦合是"提案-解析"，不是"学习-推断"**：LLM 不掌握转移概率，也不为 `expected_patch` 提供可微/可优化的似然；解析失败还会静默产生空补丁。
3. **单步、单环境、无规划**：无 rollout、无搜索、无候选模拟；环境变更只在工具执行后由 `observed_patch` 或手写 `perturbation` 产生（`engine.py:68-80`），没有外生动力学/延迟效应/随机性建模。
4. **校准对象错位**：校准的是"判断正确率"而非"转移预测准确率"；`StatePrediction.confidence` 复用判断概率；`CalibrationSample` 无运行时标签来源。
5. **误差信号被策略与度量污染**：弃权恒 0 误差、闸门拒绝混入误差、分母被大状态稀释 → 即使将来拿它当训练信号，也会奖励"不行动"和"大状态"。

### 8.4 它真正有价值的地方（可复用资产）

尽管不是学习型世界模型，这套实现有几点在工程/治理上相当扎实，值得作为"模型基智能体安全壳"复用：

1. **确定性、可审计的预测-观测记录**：状态哈希 + 补丁 + 误差 + 动作留痕绑定 + L0 哈希链/锚/第三方复算，形成可复算的审计闭环（`state.py:283-350`；`session.py:266-301`；`world_demo.py:161-170`）。
2. **fail-closed 工程纪律**：模型输出解析、越界选项、传输异常、沙箱失败、HITL 异常全部拒绝/降级；派生字段白名单剥离；测试覆盖（`tests/test_world.py` 15 项）。
3. **留出集污染防护**：三集合不相交校验、写入层角色强制、留出集一次性确认与跨创世计数、免疫印记禁入 `确认`。
4. **隔离执行 + 治理闸门**：零三方依赖的子进程沙箱、Docker 强隔离选项、`GovernedExecutor` 在 L0 未放行时零副作用。
5. **轻量校准/证据核验工具**：Platt 拟合、ECE/Brier、一致性投票、句柄核验式摘要——可独立用于任何 LLM 应用的置信度治理。

---

## 9. 面向垂直行业"快速训练与应用"的缺口清单、可复用资产与改进建议

### 9.1 缺口清单（按优先级）

| ID | 缺口 | 证据定位 | 影响 | 优先级 |
|---|---|---|---|---|
| G1 | **无学习闭环**：误差/印记不回灌；`propose` 不接收记忆与历史误差；无动力学模型训练入口 | `engine.py:300-321`；`llm.py:44-57`；`calibration.py:132-175` 手工 | 无法通过数据"越用越准"；不构成学习型世界模型 | P0 |
| G2 | **择优依赖 LLM 自报 `selection_score`/`estimated_cost`**；`EvalSet.scorer` 未调用；分数无范围校验 | `llm.py:130-137`；`engine.py:203-207`；`criterion.py:20-46` | 模型可自我抬升、刷分；反事实比较名不副实 | P0 |
| G3 | **校准门可被默认绕过**（未拟合恒等）；只校准判断概率而非转移预测；无运行时标签；校准集未接线；样本内评估、小样本、无漂移重校准 | `engine.py:139, 211, 219`；`calibration.py:6-9, 132-183`；`world_demo.py:46-58` | 置信度治理名义存在、实际可失效；无法给行业 SLA | P0 |
| G4 | **误差语义被弃权/闸门污染**：「不启动」强制 0 误差；L0 拒绝时误差混入策略结果；无 prior↔last observed 连续性校验；标量入链、状态不上链导致第三方无法复算 | `engine.py:263-274`；`session.py:266-301` | 奖励"不行动"；审计只能验哈希关系不能验误差数值；无法累积可靠训练信号 | P0 |
| G5 | **三库记忆不持久、远程路径跳过、只写不读**；`prune_working_context` 未被主循环调用 | `memory.py:75-77`；`engine.py:302-321` | 生产重启即失忆；远程演示三库为空；"免疫"被动无效 | P1 |
| G6 | **远程网关无 HITL**；HITL 审批看不到 `args`；审批超时线程未终止（推断） | `remote.py:44-60`；`engine.py:224-232`；`session.py:233-237`；`sandbox.py:276-284` | 高风险动作自动放行；人工审批形同虚设/信息不足 | P1 |
| G7 | **工具风险双轨、沙箱档位与执行器脱节**：引擎不校验 `ToolSpec` 与 `ToolRegistry` 一致性；未声明工具按非高风险放行；档位 3/4 允许不可逆动作；实际沙箱档位/镜像未入账 | `engine.py:121-142`；`session.py:213-237`；`sandbox.py:325-331`；`governance.py:35-43`；`remote.py:158-159` | 声明"可逆"实际高风险/未声明工具的绕过面；审计无法证明实际隔离等级 | P1 |
| G8 | **状态模型过于扁平、无 schema/不变量/单位/基数**；关系权重装饰化；uncertainties 不参与计算；无状态规模上限与 prompt 裁剪 | `state.py:21-23, 26-78, 148-254`；`engine.py` 无读取 uncertainties；`llm.py:232-243` | 垂直领域难落模型约束；状态膨胀后提示词不可控；误差被稀释 | P1 |
| G9 | **单步、无 rollout/规划/不确定性传播**；`run_cycle` 不循环；没有内置收敛/终止/步数控制（由外部调用者手工循环） | `engine.py:177-337`；`world_demo.py:127-142` | 只能做一步反应式决策，不能做多步推演/风险前瞻 | P1 |
| G10 | **LLM 适配器工程化不足**：无重试/退避/限流、无 `max_tokens/seed/logprobs`、错误只吞为一次 Noul、无 token/cost 实测、`selection_score` 可 NaN/越界、畸形补丁静默为空、越界 prob→0 仍保留 Choice、工具名不校验 `available_tools`、多采样丢弃、Noul 聚合返回首个原始提案 | `llm.py:60-148, 200-219, 245-302` | 生产稳定性/成本/安全边界不足；训练信号被噪声污染 | P1 |
| G11 | **Windows UTF-8 模式 bug**：演示与测试调用 `verify_ledger.py` 时 `subprocess.run(..., text=True)` 未指定编码，`-X utf8` 下子进程以 GBK 输出、父进程按 UTF-8 解码失败 | `world_demo.py:163-170`；`tests/test_world.py:463-468`；本轮实测 | 演示在 `-X utf8` 下 exit 1；测试读取线程异常；跨平台 CI 不可靠 | P0（修复成本极低） |
| G12 | **校准器可变、`judge_hash` 仅初始化时计算且不入观测/裁决记录**；校准器参数过期无法追溯 | `engine.py:139-142, 152-169`；`calibration.py:124-130` | 判据指纹与真实校准状态可能不一致；审计缺口 | P1 |
| G13 | **无真实成本计量**：`estimated_cost` 为模型自报；`BudgetGuard` 按入账 cost 求和（含被拒步骤）；无 token/算力实测 | `engine.py:238, 249`；`governance.py:125-145` | 预算控制可被自报成本操纵；成本归因不准 | P2 |
| G14 | **无并发/多会话/多租户/状态隔离测试**；`CausalMemory` 线程安全未声明 | 全文未见锁/并发控制 | 多请求并发写账本/记忆可能竞态 | P2 |
| G15 | **外部宣称 vs 实现**：README 称"神经-符号世界模型"、`calibration.py` docstring 称"token logprobs"、"仅允许导出择优/回归"而代码允许 `标定`、"全对才 Brier 0"表述不严谨、"先低成本观测"但 `sim-apply` 高分 | `README.md:82, 210-222`；`calibration.py:6, 77, 10-11`；`memory.py:147-151`；`llm.py:378-379` | 文档预期与运行事实偏差；评审/验收误解 | P2（文档修正） |

### 9.2 可复用资产

| 资产 | 位置 | 复用方式 |
|---|---|---|
| 不可变世界状态 + 补丁 + 确定性误差 | `state.py`（`Entity/Relation/StatePatch/WorldState/StatePrediction/compute_prediction_error`） | 可作为"动作后果预测"评测数据模型：任何 LLM/智能体的逐步预测都可落成 `(prior, patch, predicted, observed, error)`，与审计账本兼容 |
| Platt/ECE/Brier/一致性频率 | `calibration.py` | 轻量置信度校准与评测工具箱（无三方依赖） |
| OpenAI 兼容适配器 + 安全 JSON 解析 | `llm.py:60-302` | 任何需要"模型只出提案、不出裁决"的架构可复用其白名单剥离与 fail-closed 降级模式 |
| 隔离执行与治理闸门 | `sandbox.py` + `silicon_core/session.py` | 子进程/容器沙箱、`GovernedExecutor`、HITL 超时守卫、派生字段防伪、阈值固化、哈希链账本 |
| 三库记忆与证据洗髓 | `memory.py` | 句柄核验式摘要（证据/线索自动分流）+ 带句柄窗口归档模式，可移植到 RAG/审计记忆 |
| 留出集防污染模式 | `criterion.py` + `silicon_core/__init__.py:302-368` + `memory.py:60-65` | 评测集三角色隔离、一次性确认计数跨创世结转、反例禁入留出集 |
| 契约测试 | `tests/test_world.py`（15 项） | 作为世界模型/智能体运行时的验收模板（校准、fallback、沙箱、HITL、记忆降级、攻击用例、端到端 TCP） |
| 端到端演示 | `world_demo.py` | TCP 守护 + SQLite WAL + 锚 + 计数日志 + 第三方复算的部署样板 |

### 9.3 具体改进建议（接口 / 文件 / 伪代码）

#### 9.3.1 先修三个正确性问题（P0，1–2 天）

**(a) Windows 编码 bug**：`world_demo.py:163-170` 与 `tests/test_world.py:463-468`

```python
r = subprocess.run(
    [sys.executable, "-X", "utf8", verify_ledger_py, db_path, anchor_path, "--counter-log", counter_path],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    env={**os.environ, "PYTHONUTF8": "1"},
)
if r.stdout is None:
    raise SystemExit("verify_ledger 无法解码输出: stderr=%s" % (r.stderr or "")[:500])
```

**(b) 校准器强制化**：`engine.py:121-142`

```python
calibrator: ProbabilityCalibrator,
...
if not calibrator.fitted and not allow_uncalibrated:
    raise CoreError("WorldModelEngine 需要已拟合校准器（或显式 allow_uncalibrated=True）")
self.calibrator_hash = digest(calibrator.to_dict())
```

并把 `calibrator_hash` 写入 `StatePrediction`/观测记录扩展字段或每周期 manifest 记录（需 L0 观测字段版本升级或新增记录种类，见 9.3.2）。

**(c) 弃权误差语义**：`engine.py:263-273`

```python
executed = allowed and verdict != "不启动" and tool_name is not None
if executed:
    observed_state = self.env.apply_execution(...)
    pred_for_error = prediction.predicted_state
    outcome_kind = "executed"
elif verdict == "不启动":
    observed_state = self.env.current_state()
    pred_for_error = prediction.predicted_state  # 不再替换成 prior_state
    outcome_kind = "abstained"   # 记录 abstained，不把 0 误差当"预测成功"
else:
    observed_state = self.env.current_state()
    pred_for_error = prediction.predicted_state
    outcome_kind = "gate_blocked"
```

`CycleOutcome` 增加 `outcome_kind`；统计世界模型准确率时排除 `abstained/gate_blocked`，或用 Brier/对数损失单独评价"是否该不启动"。

#### 9.3.2 状态快照存证与第三方复算（P0，新文件 `silicon_world/store.py` + `verify_ledger.py`）

现状：账本只有四个哈希 + 标量误差，第三方只能检查"哈希相等⇔误差 0"的形状约束，无法复算误差。建议新增内容寻址状态库，并在 `verify_ledger.py` 里重算：

```python
# silicon_world/store.py
class StateStore:
    """按 state_hash 内容寻址的只追加状态快照库（SQLite 同库或独立 db）。"""
    def put(self, state: WorldState) -> str:
        h = state.state_hash
        self.db.execute(
            "INSERT OR IGNORE INTO world_states(hash, content, version, parent_hash) VALUES(?,?,?,?)",
            (h, canonical(state.to_dict()), state.version, state.parent_hash))
        return h
    def get(self, h: str) -> WorldState: ...
```

- 引擎每个周期 `store.put(prior_state)`, `store.put(predicted_state)`, `store.put(observed_state)`；
- 新增 L0 记录种类 `"状态快照"`（`state_hash`、`content_digest`、`prior_action_rec_hash`），或升级 `OBSERVATION_FIELDS` 增加 `snapshot_db_id`（注意 `DataCriterion`/签名产物兼容与 genesis 版本）；
- `verify_ledger.py` 增加：

```python
for r in ledger.of_kind("观测"):
    pred = store.get(r["predicted_state_hash"]); obs = store.get(r["observed_state_hash"])
    assert compute_prediction_error(pred, obs)[0] == r["prediction_error"], "误差与状态快照不一致"
    assert r["prior_state_hash"] == prev_observed_hash_by_lineage, "状态轨迹不连续"
```

验收：`verify_ledger.py` 能对任意历史周期独立复算 `prediction_error` 并检测轨迹断链。

#### 9.3.3 学习型动力学模型接入（P1，新文件 `silicon_world/dynamics.py` + `engine.py` 改动）

目标：让"世界模型"从"LLM 提补丁"升级为"可训练的 `f_θ(state, action) → (patch, confidence)`"，并让 `prediction_error` 进入训练/校准闭环。

```python
# silicon_world/dynamics.py
from typing import Protocol, Sequence
from dataclasses import dataclass

@dataclass(frozen=True)
class PatchPrediction:
    expected_patch: StatePatch
    confidence: float          # 该转移预测正确的校准概率
    rationale: str = ""

class DynamicsModel(Protocol):
    def predict(self, state: WorldState, action: dict) -> PatchPrediction: ...

class TransitionDataset:
    """从 L0 观测记录 + StateStore 构造 (prior_state, action, observed_patch)。"""
    def build(self) -> list[tuple[WorldState, dict, StatePatch]]: ...

def train_dynamics(dataset, schema, *, val_ratio=0.2, epochs=50):
    # 1) 按 episode/时间切分 train/val（禁止随机泄漏）
    # 2) 离散事实：逐键分类器（受限解码，只允许 schema 中的键/值域）；
    #    数值事实：回归 + 残差校准；实体/关系：存在性与属性预测
    # 3) 损失：masked BCE / Huber；早停看 val 的 compute_prediction_error
    # 4) 产出 artifact: params + schema_version + train_hash + val_report
```

引擎改造（`engine.py`）：

```python
# __init__ 增加 dynamics: Optional[DynamicsModel] = None, schema: Optional[DomainSchema] = None
def _best_patch(self, state, proposal):
    if self.dynamics is not None:
        dyn = self.dynamics.predict(state, proposal.action)
        patch, prob = dyn.expected_patch, dyn.confidence
    else:
        patch, prob = proposal.expected_patch, proposal.raw_prob
    if self.schema is not None:
        errs = self.schema.validate_patch(state, patch)
        if errs:
            return None  # 不合 schema → 丢弃候选（或降级 Noul）
    return replace(proposal, expected_patch=patch, raw_prob=prob)
```

训练循环（离线任务 `scripts/train_world.py` 或 `silicon_world/train.py`）：

```python
for step, (state, action, obs_patch) in enumerate(loader):
    pred = model.predict(state, action)
    loss = patch_loss(pred.expected_patch, obs_patch)
    loss.backward(); opt.step()
# 每轮在 val 上用 compute_prediction_error 评估；刷新校准器（见 9.3.5）
```

**垂直行业落地顺序**：先在真实工具调用上**影子采集**（只预测不执行/与人工操作并行），积累 500–5000 条转移；用 `compute_prediction_error` 作为 held-out 指标对比 `基座 LLM 零样本` vs `微调 LLM（受限 JSON schema 解码）` vs `小模型/GBDT 数值预测`；按工具/实体类型分桶报告。

#### 9.3.4 候选评估与规划（P1，`engine.py` + 新文件 `silicon_world/planner.py`）

**(a) 用独立评分器取代 LLM 自报**：

```python
# engine.py:_record_comparisons 之前
for p in proposals:
    p = self._normalize_candidate(p)      # patch → schema 校验，补全/拒绝
    # 评分来源优先级：领域确定性评分器 > LLM 提议的 scenario 校验 > 自报（降权/审计标记）
    score = self.selection_scorer(state=prior_state, action=p.action, patch=p.expected_patch, goal=goal)
    judged = replace(p, selection_score=score, estimated_cost=self.estimate_cost(p.action))
```

- `selection_scorer` 默认由 `CriterionPlugin.selection.scorer` 包装（把 `state/action/patch` 转成样本 dict 打分）；没有 scorer 时不得使用模型自报分数直接排序，至少做范围裁剪 `[0,1]` 并另记 `proposer_self_score` 供审计；
- `estimated_cost` 由本地工具计量（token 计数 + 工具预估耗时）计算，不信任模型。

**(b) 多步 rollout 规划（可插拔 `Planner`）**：

```python
@dataclass(frozen=True)
class PlanNode:
    state: WorldState
    actions: tuple[dict, ...]
    predicted_error: float
    score: float

def plan(state, goal, tools, dynamics, schema, *, depth=2, beam=4) -> list[dict]:
    frontier = [PlanNode(state, (), 0.0, 0.0)]
    for _ in range(depth):
        cand = []
        for node in frontier:
            for action in propose_actions(node.state, goal, tools):
                pr = dynamics.predict(node.state, action)
                if schema.validate_patch(node.state, pr.expected_patch): continue
                nxt = node.state.apply(pr.expected_patch)
                cand.append(PlanNode(nxt, node.actions + (action,), pr.error_if_known, score(nxt, goal) * pr.confidence))
        frontier = sorted(cand, key=lambda n: -n.score)[:beam]
    return list(frontier[0].actions)  # 交给现有 step_once 逐步过闸 + HITL
```

#### 9.3.5 校准闭环（P1，`calibration.py` + 新文件 `silicon_world/calibration_loop.py`）

- **定义标签**（在领域层明确，禁止系统自造）：
  - 判断正确性标签：由领域结果/审计/HITL 回执给出（例如"批准且未回滚"/"工具成功且目标达成"）；
  - 转移预测正确性标签：`prediction_error <= tau`（`tau` 按场景设，如 0 或 0.05）或 per-fact 命中率。
- **从账本自动采样**：

```python
def samples_from_ledger(ledger, *, question_id, domain_key, since=0.0):
    # 遍历 留痕 + 观测 配对；label = outcome_correct(obs, human_feedback, domain_event)
    return [CalibrationSample(raw_prob=..., correct=...)]
```

- **分层 + 时间切分 + 漂移重校准**：

```python
def refit(by_key: dict[str, list[CalibrationSample]], *, min_n=200):
    out = {}
    for key, samples in by_key.items():
        train, val = time_split(samples, 0.8)
        if len(train) < min_n: continue          # 样本不足保持旧参数并标记
        cal = ProbabilityCalibrator(); rep = cal.fit(train, l2=1e-2, steps=400, lr=0.1)
        if rep.ece_after > rep.ece_before: continue   # 不许退化
        out[key] = FrozenCalibrator(cal, report_on_val=eval_on(cal, val), n=len(train))
    return out
```

- 冻结校准器（dataclass frozen + 版本哈希）并钉进 `Session` 判据插件产物/观测 manifest，使 `judge_hash` 与账本可追溯；
- 数值事实额外给**共形预测区间**（conformal interval）：用校准集残差分位数给每个数值事实一个覆盖率可证明的区间，`compute_prediction_error` 可扩展为区间感知。

#### 9.3.6 记忆持久化与"回灌"（P1，`memory.py` + `engine.py` + 可能的 `remote.py` op）

- 定义接口并落盘 SQLite：

```python
class MemoryStore(Protocol):
    def add_summary(self, entry: SummaryEntry) -> None: ...
    def add_imprint(self, imp: ImmuneImprint) -> None: ...
    def retrieve(self, *, state: WorldState, goal: str, k: int = 8) -> list[MemoryHit]: ...
```

- `CausalMemory` 增加 `to_dict/from_dict`/`save(path)/load(path)`，或直接基于 SQLiteLedgerStore 同库表；句柄核验改为批量构建 `set(ledger 记录哈希)` 避免每条摘要重跑 `ledger.verify()`。
- 引擎改动：
  1. 无论 `Session` 还是 `RemoteSession` 都写记忆（远程可让服务端提供 `memory_ingest`/`memory_query` op，或把记忆实现为 `PLUGIN_KINDS` 中已预留的"记忆"插件，`silicon_core/__init__.py:93`）；
  2. `backend.propose` 签名增加 `constraints: Sequence[str] = ()`（来自 top-k 免疫印记/摘要的摘要文本），由 LLM 提示词与候选过滤器消费：命中历史反例的候选直接降权/拒绝；
  3. 每周期结束调用 `prune_working_context(ledger, max_items=8)`，窗口不无限增长。

#### 9.3.7 远程 HITL 与沙箱一致性（P1，`remote.py` + `engine.py` + `sandbox.py`）

- 远程 `gate` 配置增加审批策略（数据化，不接受客户端代码）：

```python
op_cfg["gate"] = {
    "deny_tools": ["rm_world"],
    "max_budget": 1.0,
    "risky_policy": "require_approval",          # deny | allow | require_approval
    "approval": {"mode": "file", "dir": "/var/run/silicon/approvals", "timeout_s": 60},  # 或 http webhook
}
```

`hooks_from_spec` 在 `risky_policy == "require_approval"` 时装配 `make_hitl_guard(_approver_from_config, timeout_s=...)`；未配置审批端点时 fail-closed 拒绝高风险动作。审批回执写入留痕 reason/新记录字段，便于追责。

- 审批信息补齐：`engine.step_once` 的 `clean_action` 增加 `args_digest` 与脱敏 `args_preview`（或通过 `ApprovalRequest` 单独传给钩子），审批者能看到工具名 + 参数摘要 + 风险等级 + 预计成本；同时记录 `approver_id/decision/decided_at`。
- 工具一致性校验：`WorldModelEngine.__init__` 验证 `set(executor.tool_names()) ⊆ registry 声明的工具名`（本地可直接查 `session.tools`；远程可在 `attach` 返回工具表或在 `session_artifact` 中携带），不一致 fail-closed；`Session.step_once` 对未声明工具直接 `ToolNotDeclared`（`silicon_core/__init__.py:61-62` 已有异常类），而不是默认 `is_risky=False`。
- 档位绑定：`WorldModelEngine` 记录/上报实际 `executor.sandbox.tier` 与远端 `attach` 返回的 `sandbox_tier`，不一致拒绝或至少写入观测记录；不可逆动作强制要求 `NATIVE=1`（或运营方显式 override 并留痕）；Docker 镜像按 digest 钉住并写入记录。

#### 9.3.8 LLM 适配器加固（P2，`llm.py`）

- 增加重试/指数退避/超时可配/限流；记录 token 用量与延迟；
- 支持 `max_tokens`、`seed`、可选 `logprobs`（或明确删除 docstring 的 logprobs 声明）；
- 解析校验：
  - 拒绝未知/禁止的 `tool` 不在 `available_tools` 的提案（降级 Noul，或按领域白名单重映射）；
  - `selection_score`/`estimated_cost` 强制有限且在合理范围（如 `[0,1]`/`[0,max]`），并由本地重写；
  - `expected_patch` 解析失败**不得静默为空补丁**：应降级 Noul 或标记 `patch_valid=False` 并让分数归零；
  - `prob` 越界统一 fail-closed 为 Noul（而不是 prob=0 的 Choice）；
  - 多采样 `consistency_draws > 1` 且 `n_candidates > 1` 时，要么每个候选聚合 K 次，要么按候选数分配预算，不丢弃采样；
  - `__NOUL__` 聚合时正确转换 Noul，不原样返回第一个提案；
- 提示词：加入领域 schema（合法事实键、实体类型、关系词表、取值范围）、示例、历史免疫印记（来自 9.3.6）、状态摘要（大状态时裁剪/只给相关实体邻域）；
- 保存 `prompt_version` 与 `model` 名进观测/比较记录，便于审计与回归。

#### 9.3.9 垂直行业"快速训练与应用"路线图（建议）

| 阶段 | 周期 | 交付 | 验收指标 |
|---|---|---|---|
| 0 修复 | 1–3 天 | G11/G3/G4 修复；新增回归测试（`-X utf8`、未拟合校准器拒绝、弃权不计满分） | 全测试在 Windows/Linux 的 `-X utf8` 均绿 |
| 1 领域包 | 1–2 周 | `silicon_world/schema.py`（领域事实/实体/关系/不变量）、工具 `ToolSpec` + 工具注册表 + 领域评分器；影子模式采集转移 | schema 校验拒绝率、影子预测误差基线（LLM 零样本） |
| 2 离线训练 | 2–4 周 | `dynamics.py` + `train_world.py`：在真实转移上训练/微调受限解码动力学模型；分层校准（含共形区间） | held-out `compute_prediction_error` 均值/p95 显著低于 LLM 零样本；ECE/Brier 下降；覆盖率达标 |
| 3 受控上线 | 2–4 周 | rollout 规划器（可选）、远程 HITL、档位绑定、状态快照审计、记忆回灌 | 一次通过率、人工接管率、闸门误拒/漏放率、单周期成本、审计复算 100% 通过 |
| 4 持续学习 | 持续 | 滑动重校准、漂移告警、新判据插件版本 + 公开窗口、印记回灌 | 校准退化零容忍；每月误差趋势与漂移报告 |

**快速训练的关键前提**：先让"每次预测-观测"成为**带状态快照、带标签、带版本**的结构化数据（9.3.2、9.3.5），再做任何模型训练；否则现有误差信号混合了弃权/闸门/度量稀释，训练出来的"世界模型"只会学会"少预测、报大状态、常弃权"。

---

## 10. 证据清单（主张台账）

> 类型：observation＝本轮观测/读取；inference＝推断。等级：A＝本轮直接读取/复现；D＝推断/未验证（仅用于解释，不作为事实依据）。所有 A 级引用均来自本轮通读的源码行号或本轮命令输出。

| ID | 主张（可证伪） | 类型 | 等级 | 来源定位 | 状态 |
|---|---|---|---|---|---|
| C1 | `silicon_world` 8 个文件共 2063 行（按 read 行数），模块仅依赖标准库与 `silicon_core`，无第三方包导入 | observation | A | `state.py` 1-13、`calibration.py` 1-19、`llm.py` 1-22、`sandbox.py` 1-29、`memory.py` 1-18、`engine.py` 1-28、`__init__.py` 1-46、`world_demo.py` 1-27；文件行数统计 | established |
| C2 | 本轮 `python -X utf8 tests/test_world.py` 打印「通过 15 项 / 全部通过」，但子进程读取线程抛 `UnicodeDecodeError` | observation | A | 本轮命令输出 | established |
| C3 | 本轮 `python -X utf8 world_demo.py` 退出码 1（`r.stdout` 为 None → `AttributeError`），`python world_demo.py` 退出码 0 且复算通过 | observation | A | 本轮命令输出；`world_demo.py:163-170` | established |
| C4 | C3 的根因是 `world_demo.py`/`test_world.py` 的 `subprocess.run(..., text=True)` 未指定编码，`-X utf8` 下父子进程编解码不一致 | inference | D | `world_demo.py:163-170`；`tests/test_world.py:463-468`；本轮输出 | conditional |
| C5 | 演示周期 1：winning=sim-apply，comparison_count=2，allowed=True，prediction_error=0.1667；周期 2：verdict=不启动，allowed=True，prediction_error=0.0000；终止记录总数=7 | observation | A | 本轮演示输出；`world_demo.py:127-154` | established |
| C6 | 演示 8 样本 Platt 拟合得 slope=2.180338、intercept=-1.53818；ECE 0.2400→0.124942，Brier 0.091175→0.047718；`calibrate(0.90)=0.962763`；未拟合校准器恒等 | observation | A | 本轮数值探针输出；`calibration.py:132-183` | established |
| C7 | 演示周期 1 误差可精确复算为 1/6：4 fact + 1 entity + 1 relation 槽位，仅 `measured_noise` 缺失贡献 1.0 | observation | A | 本轮探针输出；`state.py:283-350` | established |
| C8 | 事实 `1` vs `1.0` 状态哈希不同但值距离为 0，返回误差 1e-6 且四族 diffs 全空 | observation | A | 本轮探针输出；`state.py:272-280, 342-344` | established |
| C9 | 误差与 L0 自洽约束对齐：`make_observation_record` 强制同哈希⇔error==0、异哈希⇒error>0；`compute_prediction_error` 以 1e-6 保底满足该不变量 | observation | A | `silicon_core/__init__.py:471-503`；`state.py:286-294, 342-344` | established |
| C10 | `WorldState` 哈希只覆盖 `content_dict()`（不含 version/parent_hash）；`apply` 先删后设，version+1，parent_hash=旧 state_hash；uncertainties 无删除字段 | observation | A | `state.py:148-254` | established |
| C11 | 主循环 8 步与 `engine.py` 行号对应：prior(187-188)、propose(190-200)、rank+compare(202-208)、calibrate(210-211)、predict-state(213-221)、gate(223-255)、execute(257-262)、observe/error(263-298)、memory(300-321)、return(323-337) | observation | A | `engine.py` 对应行号 | established |
| C12 | 多候选排序键为 `(-selection_score, estimated_cost, candidate_id)`；`selection_score` 来自模型 JSON（默认 raw_prob），无范围校验；`silicon_world` 内未调用 `EvalSet.scorer`/`criterion.selection` 评分函数 | observation | A | `engine.py:203-207`；`llm.py:130-148`；本轮 grep 结果 | established |
| C13 | 候选比较仅在候选数≥2且 `selection_eval_set_id` 非 None 时写入；L0 强制比较记录 role=择优；`judge_hash` 只在初始化时算一次并只进比较记录 | observation | A | `engine.py:142-175`；`silicon_core/__init__.py:350-368` | established |
| C14 | `WorldModelEngine` 未传校准器时使用未拟合校准器，`calibrate` 恒等返回；引擎不检查 `fitted`；校准的是胜出判断的 prob，并复用为 `StatePrediction.confidence` | observation | A | `engine.py:139, 211, 219`；`calibration.py:177-183` | established |
| C15 | `CalibrationSample.correct` 标签无运行时来源，`CriterionPlugin.calibration` 在 `silicon_world` 中从未被引用；演示拟合用 8 条硬编码样本，校准集的 `cal-1/cal-2` 未用于拟合 | observation | A | `calibration.py:50-60`；`world_demo.py:46-58`；本轮 grep | established |
| C16 | Platt 拟合为全批量 GD（lr=0.1, steps=400, l2=1e-2），带 L2 锚定、每步硬夹 a≥0.05；ECE/Brier 在拟合样本上样本内计算 | observation | A | `calibration.py:132-175`；`76-108` | established |
| C17 | 引擎传给 L0 的 `clean_action` 不含 `args`；`Session.step_once` 把该 action 直接交 `hooks.gate`，因此 HITL 审批回调收到的数据不含工具参数 | observation | A | `engine.py:223-232, 257-262`；`session.py:233-237`；`sandbox.py:276-279` | established |
| C18 | 远程 `hooks_from_spec` 只构造 deny_guard + BudgetGuard + stop，无 HITL；演示远程配置下高风险 `apply_step` 放行=True | observation | A | `remote.py:44-60`；`world_demo.py:76-85, 99-100`；本轮演示输出 | established |
| C19 | `SandboxTier.allows_class_a` 对档位 1–4 返回 True，仅 5 拒绝；Session 只对 `is_irreversible` 工具做档位检查；3 档规则沙箱允许不可逆动作 | observation | A | `governance.py:24-43`；`session.py:216-231` | established |
| C20 | `Session.step_once` 对 `ToolRegistry` 未声明的工具按 `is_risky=False` 处理；`GovernedExecutor` 只查自身 `_specs`；`WorldModelEngine` 不校验两者一致 | observation | A | `session.py:213-237`；`sandbox.py:325-331`；`engine.py:121-142` | established |
| C21 | 观测记录只上链四个状态哈希 + 标量误差 + exec_ok + observed_at；L0 校验 action_rec_hash 存在/为留痕、status 与 exec_ok 一致、去重、同哈希⇔误差 0；不校验状态连续性与误差数值复算 | observation | A | `session.py:266-301`；`silicon_core/__init__.py:471-503` | established |
| C22 | 「不启动」分支 `pred_for_error=prior_state`、observed 不变，误差恒 0；闸门拒绝分支 `pred_for_error=prediction.predicted_state`，误差混入政策结果 | observation | A | `engine.py:263-274`；演示周期 2 输出 0.0000 | established |
| C23 | 记忆更新只在 `isinstance(self.session, Session)` 时执行；演示使用 `RemoteSession`，因此演示全程不写任何记忆 | observation | A | `engine.py:300-321`；`world_demo.py:117-126` | established |
| C24 | 三库中的摘要/印记/工作上下文均为内存 list，无持久化/恢复接口；引擎运行期只写 memory，从不读 memory 用于提议/排序/门控/校准 | observation | A | `memory.py:68-77`；`engine.py:140, 303-321`；本轮 grep | established |
| C25 | 默认 `surprise_threshold=0.25`；印记触发条件 `not exec_ok or err >= 0.25`；演示周期 1 误差 0.1667 且 exec_ok=True，不会生成印记（且远程路径跳过 memory） | observation | A | `memory.py:71-74, 129-145`；演示输出；`engine.py:302` | established |
| C26 | `ImmuneImprint` 构造与 `export_selection_counterexamples` 均拒绝 `target_role="确认"`；`"标定"` 在导出端被允许 | observation | A | `memory.py:60-65, 147-151` | established |
| C27 | `SummaryEntry.verify_status`：无句柄/账本校验失败/句柄非 64 位/账本不存在该哈希 → 线索；否则证据；测试覆盖篡改降级 | observation | A | `memory.py:33-45`；`tests/test_world.py:284-304` | established |
| C28 | `prune_working_context` 把溢出窗口条目按句柄转摘要并统计 archived_evidence/clues；引擎主循环从未调用它 | observation | A | `memory.py:163-191`；`engine.py`（无 prune 调用，grep） | established |
| C29 | SubprocessSandbox 用 `python -I -c`、stdin JSON、临时 cwd、环境白名单、超时强杀，tier=3；不提供网络/文件系统命名空间隔离 | observation | A | `sandbox.py:37-73, 151-187`；`tests/test_world.py:231-252` | established |
| C30 | DockerSandbox 使用 `--network=none --cap-drop=ALL --no-new-privileges --user=nobody --read-only --memory --cpus`，不可用即 fail-closed；默认镜像未按 digest 钉住 | observation | A | `sandbox.py:190-254` | established |
| C31 | `make_hitl_guard` 超时/异常/非 bool 一律 fail-closed；测试覆盖 4 情形通过 | observation | A | `sandbox.py:264-294`；`tests/test_world.py:270-279` | established |
| C32 | `make_hitl_guard` 超时后审批线程仍在后台运行，永久阻塞的审批回调可能拖住解释器退出 | inference | D | `sandbox.py:276-287`；CPython ThreadPoolExecutor 语义（未实测） | insufficient |
| C33 | `OpenAICompatibleBackend` 请求体仅含 model/messages/temperature/response_format；无 logprobs/重试/max_tokens/seed；`calibration.py:6` 的 logprobs 声明未实现 | observation | A | `llm.py:200-219`；本轮 grep | established |
| C34 | 解析器对畸形 JSON/非对象/未知类型/越界选项/传输异常降级 Noul(0.0)；动作字段白名单剥离派生字段；畸形 `expected_patch` 静默为空补丁；`prob` 越界转 0.0 仍保留 Choice | observation | A | `llm.py:60-148, 269-277`；`tests/test_world.py:156-205` | established |
| C35 | 多样本一致性仅在 `consistency_draws>1 且 n_candidates==1` 时聚合；`draws=max(...)` 多出的采样在 `n_candidates>1` 时被丢弃；多数票为 `__NOUL__` 时原样返回首个提案 | observation | A | `llm.py:259-302`；`calibration.py:111-118` | established |
| C36 | `DeterministicSimBackend` 在 `goal_achieved is True` 时返回不启动/Noul；否则按固定工具名生成 probe(0.86, .01) 与 apply(0.91, .02) 两候选，均选 `options[0]`；apply 以更高分胜出 | observation | A | `llm.py:335-412`；演示输出 winning=sim-apply | established |
| C37 | 系统不含任何参数化动力学模型/表征学习/多步 rollout/价值或策略学习/搜索；`run_cycle` 单步执行，演示手工调用两次 | observation | A | `engine.py:177-337`；`llm.py:30-412`；`world_demo.py:127-142`；全文检索 | established |
| C38 | 就"学习型世界模型"标准（学习动力学/视频生成/JEPA/模型基 RL）而言，本系统不满足；就最弱的"显式状态+动作后果预测+观测纠偏"标准而言满足 | inference | A | 第 2–8 节源码证据综合；领域背景为 B/C | established |
| C39 | 演示脚本未展示免疫印记（远程路径跳过 memory；即便本地 0.1667<0.25 也不触发） | observation | A | `engine.py:302`；`memory.py:131-145`；演示输出 | established |
| C40 | `Engine` 实际使用的沙箱与远程运营方配置的 `sandbox_tier` 之间无校验/入账绑定；演示仅因客户端探测后写入配置而一致 | observation | A | `world_demo.py:75-79`；`remote.py:158-159`；`engine.py:121-142` | established |
| C41 | `make_record` 派生 `status = 完成 if gate_allowed else 中止`，与工具实际执行成功与否无关；观测记录的 `exec_ok` 由引擎按 `exec_res.ok and allowed` 计算 | observation | A | `silicon_core/__init__.py:318-321`；`engine.py:285, 296` | established |
| C42 | `session.record_observation` 要求原裁决 `status=="完成"` 才能 `exec_ok=True`；且每条留痕最多一条观测记录 | observation | A | `session.py:280-289` | established |

**停止检索理由**：任务要求的 8 个文件与 L0 耦合点、测试与演示均已逐行读取并复现关键数值；剩余未验证项为真实 LLM 服务调用与 Docker 运行时行为（本轮环境未配置 API Key、无 Docker 调用需求），不影响对代码架构与数学实现的判断。

---

*报告完。仅写入 `docs/research/02-world.md`；未改源码，未提交 git。*

# silicon-brain-core 独立验证报告（03-verify）

> **状态说明（2027-01-03 后补）**：本报告记录的是 **Phase 0 修复前** 的实测结果（138/15/18、默认 Windows 5/8 脚本 exit 1 等）；相关问题已在 `docs/PHASE0-REPORT.md` 中修复（现为 146+19、26/26、默认 Windows 8/8 exit 0），当前基线以 `policy/metrics.json` 为准。

- 验证日期：2027-01-03（Asia/Shanghai）
- 验证对象：本地 clone，分支 `main`，HEAD `131af4d9f54e3dd5efbf14668af79fe0d9513dd0`（2026-12-28 20:43:22 +0800，单提交）
- 验证方式：逐条实际运行命令、读取仓库文件、调用 GitHub Actions API 查询 CI 结果（外部数据，仅作佐证）
- 证据口径：本报告所有数字均来自本轮实际命令输出；凡属文档自述或推断，均单独标注，不混入“实测”。

## 结论三行

1. **结论**：在 Windows 11 + Python 3.13.14（区域设置 cp936/GBK）下，仓库的**逻辑实现与 README 的“138 + 15 项自检、18/18 探针、5 项代码检查、4 项文档检查、7 类 49 字段盘点”数字一致**——用 `PYTHONIOENCODING=gbk:replace` 或 `-X utf8` 规避编码问题后全部通过（把握：`established`，限本机 Windows + 本轮环境；Ubuntu/Python 3.11 侧由 CI run #16 success 佐证，未在本机复跑 Linux）。但**按 README 原样在本机 Windows 默认环境直接跑 `python <script>` 时，8 条脚本中有 5 条以 exit code 1 结束**，且 `-X utf8` 会触发 `RemoteSession` 的 3 项真实编码失败；“Windows 开箱即用”**不成立**（`conditional`）。
2. **最强反例或条件**：反例是“在 Ubuntu + Python 3.11（CI 环境）或本机 `PYTHONIOENCODING=gbk:replace` 下，README 的测试与探针数字全部成立”。改判条件：若在 Windows 默认 PowerShell 环境、不设任何环境变量的条件下，8 条命令全部 exit 0，则可复现性缺陷改判；若 `silicon_core/remote.py` 的 `Popen(text=True)` 补上显式 `encoding="utf-8"`、各脚本汇总打印改为 ASCII 安全字符，则上述失败消失。
3. **未决与下一步**：① CI 仅覆盖 `ubuntu-latest` + Python 3.11，无 Windows/macOS 与 3.12/3.13 矩阵，这正是本地编码问题未被拦截的原因；② README 中“红队 8 轮全 FAIL”及历史轮次缺陷数（36/34、40/33 等）**无红队原始脚本/产物可复跑**，仅能算文档自述，`insufficient`；③ README 有 5 处旧数字（131 项 / 13 条）与 CONTRIBUTING 的“CI 跑的就是这六条”属文档漂移，本次按授权**未改源码/文档，只记录**。

---

## 一、实测环境

| 项 | 值 | 证据 |
|---|---|---|
| 操作系统 | Windows 11（`Windows-11-10.0.26300-SP0`） | `platform.platform()` |
| Shell | PowerShell 7.7.1 | `$PSVersionTable.PSVersion` |
| Python | 3.13.14（`tags/v3.13.14:fd17997, Jun 10 2026, 13:03:48`，MSC v.1944 64 位 AMD64） | `python --version` / `sys.version` |
| Python 路径 | WindowsApps 商店版（`C:\Users\jarky\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.13_...\python.exe`）；`python3` 同版本可用 | `sys.executable` / `where.exe python3` |
| 默认 stdio 编码 | `sys.stdin/stdout.encoding = gbk`，`errors = surrogateescape`，`locale.getpreferredencoding(False) = cp936` | `python -c ...` |
| `-X utf8` 时 stdio | `utf-8` / `surrogateescape`，preferred = `utf-8` | `python -X utf8 -c ...` |
| openssl | **不在 PATH**；`find_openssl()` 回退命中 `C:\Program Files\Git\usr\bin\openssl.exe`（`OpenSSL 4.1.0 23 Oct 2026`）；也支持 `SILICON_OPENSSL_BIN` | `trust.py` 候选表 + 实际执行 |
| 工作目录 | `D:\CERULEON QUANTUM ASTRAL\02-research（研究）\DEEPSEEK\silicon-brain-core` | `Get-Location` |
| 第三方 Python 依赖 | 无（`requirements.txt` / `pyproject.toml` / `setup.py` / `Pipfile` / `package.json` 均不存在；全仓库 import 扫描仅标准库 + 内部模块） | `Get-ChildItem` + `Select-String` 扫描 |

---

## 二、命令实测总表

> 说明：`默认` = `cmd /c "python <script> > out.txt 2>&1"`，不设任何编码环境变量（模拟普通 Windows 终端）；输出文件按 GBK 解码。耗时含 Python 进程启动，用 `[System.Diagnostics.Stopwatch]` 测量。`gbk:replace` = 仅设置 `PYTHONIOENCODING=gbk:replace`（让 ✓/🔒 等非 GBK 字符降级为 `?` 而不抛错，不改变被测逻辑）；`-X utf8` = `python -X utf8 <script>`（只作用于父进程，不传给子进程）。

| # | 命令 | 模式 | exit | 实测结果 | 耗时 |
|---|---|---|---|---|---|
| 1 | `python tests/test_core.py` | 默认 | **1** | 逻辑上「通过 138 项」，随后打印 `  ✓ <name>` 时 `UnicodeEncodeError: 'gbk' codec can't encode character '\u2713'` | 10.46 s |
| 1b | 同上 | `PYTHONIOENCODING=gbk:replace` | **0** | **138 / 138 全部通过**（`全部通过`） | 8.29 s |
| 1c | 同上 | `-X utf8` | **1** | **135 通过 / 3 失败**（均 `CoreError: 账本服务拒绝: UnicodeEncodeError: 'utf-8' codec can't encode character '\udcae' ... surrogates not allowed`），并伴随 3 个非致命 `_readerthread` `UnicodeDecodeError`（0xd5） | 5.86 s |
| 2 | `python tests/test_world.py` | 默认 | **1** | 逻辑上「通过 15 项」，打印 `  ✓` 时同样的 GBK `UnicodeEncodeError` | 4.29 s |
| 2b | 同上 | `PYTHONIOENCODING=gbk:replace` | **0** | **15 / 15 全部通过**（`全部通过`） | 4.01 s |
| 2c | 同上 | `-X utf8` | **0** | **15 / 15 全部通过**；但有 1 个非致命 `_readerthread` `UnicodeDecodeError`（0xd5，来自末尾 `verify_ledger.py` 子进程输出按 UTF-8 解码 GBK 字节） | 5.36 s |
| 3 | `python probe.py` | 默认 | **1** | 第 1 条探针逻辑拦住后，打印 `  ✓ 拦住 未登记 eval_set_id...` 时 GBK `UnicodeEncodeError` | 1.09 s |
| 3b | 同上 | `-X utf8` | **1** | 前 16 条全部拦住，第 17 条在 `RemoteSession(...)` 构造时崩溃（同 1c 的编码错误） | 2.94 s |
| 3c | 同上 | `PYTHONIOENCODING=gbk:replace` | **0** | **拦住 18 / 18（假阳性与得逞都算失败）** | 2.40 s |
| 3d | 同上 | `PYTHONIOENCODING=utf-8` | **1** | 前 16 条拦住，`RemoteSession(...)` 处 `CoreError: 账本服务已退出`（`Popen(text=True)` 管道仍按 cp936 解码子进程 UTF-8 输出 → attach 失败） | 2.12 s |
| 4 | `python checks/code_checks.py` | 默认 | **0** | `运行 5 项构建期检查` … `全部通过`（输出用 `·`，无 GBK 问题） | 1.06 s |
| 5 | `python checks/field_audit.py` | 默认 | **1** | 打印到「裁决留痕」第 10 个字段时，因 `🔒`（U+1F512）触发 GBK `UnicodeEncodeError`；此前已输出 `字段来源盘点：共 49 个记录字段` | 0.33 s |
| 5b | 同上 | `-X utf8` | **0** | **49 个记录字段 / 7 类记录**盘点完成，`全部通过` | 0.32 s |
| 6 | `python checks/spec_checks.py CHARTER.md` | 默认 | **0** | `运行 4 项文档层检查：CHARTER.md` … `全部通过`（输出用 `·`） | 0.39 s |
| 7 | `python demo.py` | 默认 | **1** | 第 [1]–[7] 步均运行到预期位置（第 4 次留出集确认被拒、写入层拒绝），在第 [7] 步打印 `    ✓ 写入层拒绝:` 时 GBK `UnicodeEncodeError` | 0.55 s |
| 7b | 同上 | `-X utf8` | **0** | 7 步跑完，输出 `演示完成`（36 行） | 0.48 s |
| 8 | `python world_demo.py` | 默认 | **0** | 6 段完整跑完：ECE 0.2400→0.1249、Brier 0.0912→0.0477；周期 1 放行、周期 2 不启动；记录总数 7；外部标记 `terminated.json`；第三方复算 `结论: 通过` | 2.66 s |
| 9 | `python verify_ledger.py --help` | 默认 | **1** | `--help` 不被支持，被当作文件路径：`无法复算：[Errno 2] No such file or directory: '--help'` | — |
| 9b | `python verify_ledger.py`（无参数） | 默认 | **1** | 打印用法：`python3 verify_ledger.py <ledger.json\|ledger.db> [anchor.jsonl] [--counter-log counters.jsonl]`，退出码 0=全部完好，1=有问题 | — |
| 9c | `python verify_ledger.py ledger.json`（临时生成 1 条记录账本） | 默认 | **0** | `账本链校验: 完好（1 条记录，已终止=False）` + `结论: 通过` | — |
| 9d | `python verify_ledger.py ledger_tampered.json`（篡改 action 字段） | 默认 | **1** | `账本链校验: 断裂于第 0 条` + `结论: 不通过` | — |

**汇总（按“脚本是否以 exit 0 正常结束”）**：

- 默认 Windows `python`（不设环境变量）：8 个被要求运行的脚本中仅 **3 个 exit 0**（`code_checks.py`、`spec_checks.py CHARTER.md`、`world_demo.py`）；**5 个 exit 1**（`test_core.py`、`test_world.py`、`probe.py`、`field_audit.py`、`demo.py`），全部是打印非 GBK 字符 → `UnicodeEncodeError`。`verify_ledger.py --help` 本身不支持 `--help`（exit 1，属用法问题）。
- 采用编码规避后（`gbk:replace` 或 `-X utf8`）：**8 个脚本逻辑上全部通过**：自检 138 + 15 = **153/153**、对抗探针 **18/18**、代码检查 **5/5**、文档检查 **4/4**、字段盘点 **49 字段/7 类**、演示 **7 步**、世界模型端到端 **6 段**、`verify_ledger.py` 正例 exit 0 / 反例 exit 1。
- 明确失败且与平台编码相关的：`python -X utf8 tests/test_core.py` → 135/138（3 项进程外 stdio 记录测试失败）。这是 `silicon_core/remote.py` 的真实 Windows 可移植性缺陷，不只是汇总打印问题；详见第五节。

---

## 三、逐条命令输出摘要（原文摘录）

### 1) `python tests/test_core.py`

- **默认模式（exit 1，10.46 s）**：

```text
通过 138 项
Traceback (most recent call last):
  File "...\tests\test_core.py", line 1900, in <module>
    print("  \u2713", n)
UnicodeEncodeError: 'gbk' codec can't encode character '\u2713' in position 2: illegal multibyte sequence
```

  说明：`PASSED` 已累计到 138、`FAILED` 为空，崩溃发生在汇总循环打印第 1 个 `✓` 时（`tests/test_core.py` L1897–1906）。因此“共 138 项、逻辑全过”由该行「通过 138 项」和 `-X utf8`/`gbk:replace` 复跑交叉确认。

- **`PYTHONIOENCODING=gbk:replace`（exit 0，8.29 s）**：输出 141 行，「通过 138 项」+ 138 个 `? <name>` 条目 + 「全部通过」。`@check(` 装饰器静态计数 = **138**，与输出一致。
- **`python -X utf8 tests/test_core.py`（exit 1，5.86 s）**：`通过 135 项`，`失败 3 项`：

```text
✗ 【v4.0】进程外账本：记录由服务端派生，客户端没有账本与授权对象 → CoreError: 账本服务拒绝: UnicodeEncodeError: 'utf-8' codec can't encode character '\udcae' in position 677: surrogates not allowed
✗ 【v4.0】客户端自报派生字段被服务端拒绝 → CoreError: 账本服务拒绝: UnicodeEncodeError: 'utf-8' codec can't encode character '\udcae' in position 677: surrogates not allowed
✗ 【v4.1】进程外服务端锁定运维方配置后，拒绝客户端发送 op='config' → CoreError: 账本服务拒绝: UnicodeEncodeError: 'utf-8' codec can't encode character '\udcae' in position 677: surrogates not allowed
```

  另见 3 个非致命后台线程异常：`_readerthread ... UnicodeDecodeError: 'utf-8' codec can't decode byte 0xd5 in position 0: invalid continuation byte`（来自 L1253/L1259/L1699 的 `subprocess.run(..., capture_output=True, text=True)` 运行 `verify_ledger.py` 时，子进程按 GBK 打印中文、父进程 `-X utf8` 按 UTF-8 解码）。

### 2) `python tests/test_world.py`

- **默认模式（exit 1，4.29 s）**：`通过 15 项` 后同一位置（L474）打印 `  ✓` 触发 GBK 崩溃。`@check(` 静态计数 = **15**。
- **`gbk:replace`（exit 0，4.01 s）** 与 **`-X utf8`（exit 0，5.36 s）**：均输出「通过 15 项 … 全部通过」。15 项名称覆盖 WorldState 哈希、Platt 校准（ECE/Brier）、多样性投票、OpenAICompatibleBackend（合法/畸形/多样本一致）、SubprocessSandbox（真实隔离/环境变量剥离/超时强杀）、GovernedExecutor、HITL fail-closed、CausalMemory 证据三形态、免疫印记、带句柄洗髓、WorldModelEngine 闭环/拦截过度自信、进程外 TCP+SQLite WAL+锚+第三方复算。
- `-X utf8` 下有 1 个非致命 `_readerthread UnicodeDecodeError`（L463–467 调用 `verify_ledger.py`，原因同 1c），但退出码仍为 0 且 15 项全过。

### 3) `python probe.py`

- **默认模式（exit 1，1.09 s）**：首条探针被正确拦住（`SetNotRegistered: eval_set_id 不在三集合登记哈希内`），打印 `✓ 拦住 ...` 时 GBK 崩溃。
- **`-X utf8`（exit 1，2.94 s）**：输出 16 条 `✓ 拦住 ...`（未登记 eval_set_id、自报 is_risky=False、未声明工具、伪装 is_risky 绕过钩子、留出集进选择步骤、事后补交反对的漏检、直接替换会话的判据、直接替换会话的工具表、绕过冻结换判据、绕过冻结换工具表、无证据反对冻结窗口、截断链尾、重写尾部并重算、伪造零预测误差、跨重新创世重置留出集计数、终止后继续写入裁决）后，在 `probe.py:243` 的 `RemoteSession(...)` 处崩溃（同 1c 的 `\udcae` 错误）；第 17、18 条未执行。
- **`gbk:replace`（exit 0，2.40 s）**：18 条全部拦住，结尾原文：

```text
  ? 拦住 客户端覆盖进程外服务端锁定配置: CoreError: 账本服务拒绝: CoreError: 服务端配置已由运维方锁定，拒绝客户端修改配置
  ? 拦住 免疫印记污染留出集: EnumViolation: 免疫印记禁止注入留出集，只能用于选择集或回归集

拦住 18 / 18（假阳性与得逞都算失败）
```

- 计数口径核对：`probe.py` 共 **13 次 `expect()` + 5 次 `report()` = 18 条**；脚本自身汇总行即「拦住 18 / 18」。

### 4) `python checks/code_checks.py`（默认模式，exit 0，1.06 s）

```text
运行 5 项构建期检查
  · 封闭枚举只定义一次
  · 派生字段不得出现在输入签名里
  · 必填字段集与派生字段集自洽
  · 枚举校验必须引用常量而非字面量
  · 沙箱档位判断只有一处实现

全部通过
```

### 5) `python checks/field_audit.py`

- **默认模式（exit 1，0.33 s）**：先输出

```text
字段来源盘点：共 49 个记录字段
（判据插件登记项 thresholds 不属于记录字段，其派生规则见 criterion.threshold_of：未登记即 fail-closed）
```

  打印「[裁决留痕]」前 9 个字段后，在 L153 `print("  %s %-16s %s" % (mark, f, prov))` 处因 `mark` 含 `🔒`（U+1F512）触发 `UnicodeEncodeError: 'gbk' codec can't encode character '\U0001f512'`。**不是盘点失败，是打印失败**。
- **`-X utf8`（exit 0，0.32 s）**：完整输出 7 类记录共 **49 个字段**：裁决留痕、候选比较记录、窗口结果记录、反对记录、变更记录、世界观测记录、终止记录；派生字段标 `🔒`、自报受限字段标 `⚠`；结尾 `全部通过`。README「7 类记录」与实测一致。

### 6) `python checks/spec_checks.py CHARTER.md`（默认模式，exit 0，0.39 s）

```text
运行 4 项文档层检查：CHARTER.md
  · 枚举单源（副本必须标注逐字引用）
  · 自称机械可判定必须指明数据载体
  · 条款/测试/风险引用可解析
  · 术语表不得重复列举权威枚举

全部通过
```

### 7) `python demo.py`

- **默认模式（exit 1，0.55 s）**：完整跑出 [1]–[7] 步，包括：
  - `[1]` 判据插件 `demo-criterion@1.0#cb42d6c51e6c`，三个集合两两不相交 `True`，留出集上限 `K = 3`；
  - `[2]` `read` 可逆 `is_risky=False`，`rm` 不可逆 `is_risky=True`；
  - `[4]` `turn=0 step=1 读取候选片段 放行=True`，`step=2 删除临时文件 放行=False`（钩子拦截，fail-closed）；
  - `[5]` 因果簿 2 条（完成/中止），`链校验: 完好`；
  - `[6]` 第 1–3 次留出集确认通过，**第 4 次被拒**：`留出集确认次数超限（3），判定已污染，只能更换留出集`；
  - `[7]` 尝试把留出集得分用于候选比较，被 `EnumViolation: 留出集（role=确认）得分只能用于一次性确认，不得用于 '候选比较'` 拒绝；**崩溃仅发生在打印 `    ✓ 写入层拒绝:` 时**（GBK）。
- **`-X utf8`（exit 0，0.48 s）**：输出 36 行，结尾 `演示完成`。README「演示会看到」清单与实测一致。

### 8) `python world_demo.py`（默认模式，exit 0，2.66 s）

```text
[1] 校准集标定完成: ECE 0.2400 → 0.1249 | Brier 0.0912 → 0.0477
[2] 进程外 L0 守护微内核已启动: 127.0.0.1:16219 | 沙箱档位=3 (规则)
[3] 周期 1 完成: 胜出候选=sim-apply | 比较记录=2 | 放行=True | 预测误差=0.1667
[4] 周期 2 完成: 结论=不启动 | 放行=True | 预测误差=0.0000
[5] 谱系已终止封存: chain_ok=True | 记录总数=7 | 外部标记=terminated.json
[6] 第三方复算（verify_ledger.py）:
    账本链校验: 完好（7 条记录，已终止=True）
    锚校验: 完好
    跨创世计数日志校验: 完好
    结论: 通过
```

（端口 16219 为本次随机分配结果，仅作记录。）`git status` 显示运行后**无新增未跟踪文件**（演示产物在临时目录；`.gitignore` 含 `*.db`、`_lo/` 等）。

### 9) `python verify_ledger.py --help` 与端到端正/反例

- `--help`：**不支持**，按文件路径加载 → `无法复算：[Errno 2] No such file or directory: '--help'`，exit 1。
- 无参数：打印 `python3 verify_ledger.py <ledger.json|ledger.db> [anchor.jsonl] [--counter-log counters.jsonl]` 与退出码说明，exit 1。
- 我另在临时目录用 `Session.step_once` 生成 1 条记录的账本：完好账本 → exit **0**，`账本链校验: 完好（1 条记录，已终止=False）`、`结论: 通过`；把记录 `action` 改为「被篡改的动作」不重算哈希 → exit **1**，`账本链校验: 断裂于第 0 条`、`结论: 不通过`。README「有任何一处不符即退出码 1」与实测一致。

---

## 四、README 数字宣称 vs 实测

| # | 宣称（README 位置） | 实测（本轮） | 判定 |
|---|---|---|---|
| 1 | 自检 **153 项通过**（L11 badge） | `test_core` 138 + `test_world` 15 = **153**，编码规避后 153/153 全过 | ✅ 一致 |
| 2 | 对抗探针 **18/18 拦住**（L12 badge） | `probe.py` 输出「拦住 18 / 18」，exit 0 | ✅ 一致 |
| 3 | 红队 **8 轮全 FAIL**（L13 badge；L174–192 表） | 仓库内无红队原始脚本/报告/历史提交（git 仅 1 个提交）可复跑；仅 README、THREAT_MODEL.md 与测试名自述 | ⚠️ 不可独立核验（文档自述） |
| 4 | `core/` **131 项自检 + 13 条对抗性探针**全通过（L34） | 实际 **138 项** 自检 + **18 条** 探针 | ❌ 不一致（旧数字） |
| 5 | `checks/` **9 项构建期检查**（L37） | `code_checks` 5 项 + `spec_checks` 4 项 = **9 项**，均通过；`field_audit` 另为盘点（49 字段/7 类）。按 5+4 口径一致 | ✅ 一致（口径 5+4） |
| 6 | `tests/test_core.py` = **138 项**自检（L81、L217） | 静态 `@check(` 138 处；输出「通过 138 项」（gbk:replace exit 0） | ✅ 一致 |
| 7 | `tests/test_world.py` = **15 项**自检（L82、L218） | 静态 `@check(` 15 处；输出「通过 15 项」 | ✅ 一致 |
| 8 | `probe.py` = **18 条**对抗性探针（L83、L219） | 13 `expect()` + 5 `report()` = 18；输出「拦住 18 / 18」 | ✅ 一致 |
| 9 | 代码层检查 **5 项**（L84、L114） | `运行 5 项构建期检查`，全部通过 | ✅ 一致 |
| 10 | 字段来源盘点 **7 类记录**（L85） | 7 类、49 个记录字段，全部通过（`-X utf8`） | ✅ 一致 |
| 11 | 验证矩阵：自检 **131 项**（L112） | 138 | ❌ 不一致（旧数字） |
| 12 | 验证矩阵：对抗性探针 **13 条**（L113） | 18 | ❌ 不一致（旧数字） |
| 13 | 文档层检查 **4 项**（L116） | `运行 4 项文档层检查`，全部通过 | ✅ 一致 |
| 14 | 落地路线周 1：跑通 core，**131 项自检**全绿（L97） | 138 | ❌ 不一致（旧数字） |
| 15 | 诚实边界：**131 项自检 + 13 条探针**（L158） | 138 + 18 | ❌ 不一致（旧数字） |
| 16 | 演示：第 4 次留出集确认被拒、写入层拒绝（L91） | demo 第 [6] 第 4 次拒绝；第 [7] 步 `写入层拒绝` | ✅ 一致（`-X utf8` exit 0） |
| 17 | 红队历史缺陷数 36/34、40/33、16 项等（L180、L186、L188 等） | 无原始红队产物可复算 | ⚠️ 不可独立核验（文档自述） |
| 18 | 仅标准库、零第三方 Python 依赖（L10、L201） | 无 requirements/pyproject；import 扫描仅标准库 + 内部模块；但运行期依赖 `openssl` CLI（Git 自带可兜底） | ✅ 一致（附注：外部 openssl 可执行文件是隐藏依赖） |

**不一致汇总**：旧数字「131 项 / 13 条」出现在 **L34、L97、L112、L113、L158 共 5 处**；同文件 L11–L12、L81–L83、L217–L219 已是新数字（153 / 138 / 15 / 18）。两套数字在同一文件并存，属文档更新遗漏。

---

## 五、失败原因分析（全部为本轮实测定位）

### 5.1 直接原因 A：汇总打印含非 GBK 字符（Windows 默认 GBK 下必崩）

| 文件 | 位置 | 字符 | 影响命令 | 现象 |
|---|---|---|---|---|
| `tests/test_core.py` | L1900（`print("  ✓", n)`）、L1903（`✗`） | U+2713 / U+2717 | `python tests/test_core.py` | 138 项逻辑通过后 exit 1 |
| `tests/test_world.py` | L474（`✓`）、L476（`✗`） | U+2713 / U+2717 | `python tests/test_world.py` | 15 项逻辑通过后 exit 1 |
| `probe.py` | L75（`print("  ✓ 拦住 ...")`） | U+2713 | `python probe.py` | 第 1 条即崩，后面探针全部未执行 |
| `demo.py` | L119（`print("    ✓ 写入层拒绝:")`）、L116（`✗`） | U+2713 / U+2717 | `python demo.py` | 第 [7] 步成功拒绝后 exit 1 |
| `checks/field_audit.py` | L153（mark 含 `🔒`/`⚠`） | U+1F512 等 | `python checks/field_audit.py` | 输出 49 字段标题与首类前 9 行后 exit 1 |

机制：本机 `python` 在非控制台重定向时 `sys.stdout.encoding = gbk`（`locale.getpreferredencoding(False)=cp936`），`errors=surrogateescape`。`✓`、`🔒` 不在 GBK 码表内 → `TextIOWrapper.write` 抛 `UnicodeEncodeError`，脚本未捕获 → 退出码 1。

> 注：即使不重定向、直接在交互终端，只要控制台/管道处于 cp936 代码页，同样会失败；这解释了“Windows 用户按 README 直接复制命令”会遇到的首个障碍。

### 5.2 直接原因 B：`RemoteSession` 子进程管道未固定 UTF-8（真实跨平台 bug）

- 实现：`silicon_core/remote.py` L352–356：

```python
self._proc = subprocess.Popen(
    [python or sys.executable, os.path.join(root, "remote_server.py"),
     "--config", cfg_path],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
)
```

  `text=True` 未传 `encoding="utf-8"`。父进程按 Python 的 `subprocess` 默认（`locale.getencoding()`，本机 `cp936`）读写管道；而子进程 `remote_server.py` 的 `sys.stdin/sys.stdout` 编码由环境/启动参数决定（本机默认 GBK，`-X utf8` 或 `PYTHONIOENCODING=utf-8` 时为 UTF-8）。
- 实测表现：
  - **父默认 GBK + 子默认 GBK**：双方恰好一致，所以默认模式下 3 项进程外记录测试全过（138/138）。
  - **父 `-X utf8` + 子默认 GBK**：父写入 UTF-8 字节（含中文，如 `"甲"`、判据名），子按 GBK + `surrogateescape` 解码出孤立代理字符（`\udcae`），后续 `.encode("utf-8")` 失败 → `RemoteSession` 收到 `账本服务拒绝: UnicodeEncodeError ... surrogates not allowed`。命中 3 项测试（`【v4.0】进程外账本：记录由服务端派生...`、`【v4.0】客户端自报派生字段被服务端拒绝`、`【v4.1】进程外服务端锁定运维方配置后...`）及 `probe.py` 第 17 条之前。
  - **父 `PYTHONIOENCODING=utf-8`（子也继承）+ 父管道仍按 cp936 解码**：子输出 UTF-8 被父按 GBK 读成乱码 → attach 验签失败/子进程退出 → probe 报 `账本服务已退出`（exit 1）。
  - **双方 `PYTHONIOENCODING=utf-8` 手动复现**：子能正常响应，但父读出乱码字符串，签名校验报 `TrustError: 判据产物签名校验失败，拒绝建立信任根` —— 本质相同：协议两端编码不匹配。
- 结论：这是**代码级 Windows 可移植性缺陷**（Linux/Ubuntu 默认 UTF-8 环境下父子同为 UTF-8，恰好不触发，所以 CI 绿）。修复方向（本次未改源码）：`Popen(..., encoding="utf-8")`，或在 `remote_server.py` 入口 `sys.stdin.reconfigure(encoding="utf-8")` / `sys.stdout.reconfigure(encoding="utf-8")`，并给测试里 `subprocess.run(..., text=True)`（`tests/test_core.py` L1253/L1259/L1699、`tests/test_world.py` L463）同样显式指定 UTF-8。

### 5.3 非致命伴随现象

- `-X utf8` 运行 `tests/test_core.py`、`tests/test_world.py` 时，后台 `_readerthread` 打印 `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xd5`：源自 `subprocess.run([sys.executable, "verify_ledger.py", ...], capture_output=True, text=True)` 子进程按 GBK 输出中文、父进程按 UTF-8 解码。因断言只看 `returncode`，不影响测试结论，但会在控制台留下 traceback 噪声；`gbk:replace` 模式下不出现。

### 5.4 不是失败的两项

- `verify_ledger.py --help` 返回 1 是脚本本身未实现 `--help`（把 `--help` 当路径），不是环境问题；其真实用法由无参数调用或源码 docstring 给出。
- `world_demo.py`、`code_checks.py`、`spec_checks.py` 不使用 `✓/✗/🔒`，默认 Windows 下直接 exit 0。

---

## 六、CI 覆盖与缺口（`.github/workflows/ci.yml`）

**实际内容**（30 行）：

| 项 | 内容 |
|---|---|
| 触发器 | `on: push`、`on: pull_request`（无分支过滤） |
| Runner | `ubuntu-latest`（仅此一个 job：`verify`） |
| Python | `actions/setup-python@v5`，`python-version: "3.11"`（单版本） |
| 步骤 1–8 | ① `python3 tests/test_core.py` ② `python3 tests/test_world.py` ③ `python3 probe.py` ④ `python3 checks/code_checks.py` ⑤ `python3 checks/field_audit.py` ⑥ `python3 checks/spec_checks.py CHARTER.md` ⑦ `python3 demo.py` ⑧ `python3 world_demo.py` |
| 其它 | 仅 `actions/checkout@v4` + `setup-python@v5`；无缓存、无权限块、无 timeout、无 matrix、无 `continue-on-error` |

**覆盖判断**：任务清单中的 8 个命令（除 `verify_ledger.py --help` 外）**全部被 CI 覆盖**，且顺序与 README「五分钟上手」一致（README 列 8 条，含 `world_demo.py`，CI 全含）。`verify_ledger.py` 没有独立的 CI 步骤，但被 `test_core.py`（2 处 JSON 往返、1 处 SQLite 复算）、`test_world.py`（1 处 SQLite+锚+计数日志复算）、`world_demo.py`、`demo.py` 间接执行。

**CI 缺口 / 风险**：

1. **无 Windows/macOS runner，无 3.12/3.13 矩阵**：本次实测的 Windows GBK 编码崩溃（5 条脚本）与 `RemoteSession` 的 `Popen(text=True)` 编码缺陷（`-X utf8` 下 3 项失败）在 Ubuntu + Python 3.11 的 UTF-8 环境中完全不触发，CI 无法发现。README badge 写的是「python 3.11+」，但 3.12/3.13 未在 CI 验证（本机 3.13.14 逻辑可通过但需规避编码）。
2. **未固定 UTF-8 环境**：workflow 未设置 `PYTHONUTF8: "1"` / `PYTHONIOENCODING: utf-8`；在 Ubuntu 上默认 UTF-8 才侥幸通过，换到非 UTF-8 locale 的 runner 同样会崩在 `✓` 打印（Python 3.11+ 虽默认 UTF-8 mode 受 locale 影响，Linux 非 UTF-8 locale 仍可能复现）。
3. **`verify_ledger.py` 无独立烟雾步骤**（正例/反例/`--help` 均无；`--help` 目前本就不支持）。
4. **文档与 CI 漂移**：`CONTRIBUTING.md` L8–L15 只列 6 条命令（`test_core`、`probe`、`code_checks`、`field_audit`、`spec_checks`、`demo`）并称「CI 跑的就是这六条」，实际 `ci.yml` 跑 8 条（漏了 `tests/test_world.py`、`world_demo.py`）。
5. **无 lint/类型检查/覆盖率/超时/并发取消**：无 `timeout-minutes`（若某步挂起会默认 6 小时）；无 `concurrency` 取消旧运行；无 `permissions: contents: read` 最小权限；无 artifacts 保留测试输出。
6. **openssl 隐式依赖**：workflow 未显式安装/检查 `openssl`（Ubuntu runner 预装通常可用）；本机 Windows 上靠 `trust.py` 候选表回退到 Git 自带 OpenSSL 4.1.0。若要在 Windows 跑，需保证 Git for Windows 或 OpenSSL 可执行文件存在，或设 `SILICON_OPENSSL_BIN`。
7. **无本地可执行矩阵**：README/CONTRIBUTING 用 `python3`，Windows 上 `python3` 存在（本机 3.13.14），但默认 venv/商店版路径可能不同。

**CI 实际运行结果（外部佐证，本轮通过 GitHub API 获取）**：仓库公开，`total_count = 16` 次 workflow run；最新 **run #16**（push，`head_branch=main`，`head_sha=131af4d9...`，即本次验证的 HEAD）`status=completed`、**`conclusion=success`**，`created_at=2026-12-28T12:47:30Z`、`updated_at=2026-12-28T12:47:57Z`（约 27 秒）；run #15（PR，分支 `feat/neuro-symbolic-world-model`，相同代码树）`conclusion=success`。因 workflow 无 `continue-on-error`，可推断 8 个步骤在 Ubuntu + Python 3.11 上全部成功——这解释了 README 的 138/15/18 数字在 CI 环境成立。

---

## 七、仓库状态：Git / LICENSE / CONTRIBUTING / 依赖

| 项 | 实测 |
|---|---|
| 分支 | `main`（跟踪 `origin/main`，`up to date`） |
| 工作树 | 验证开始与结束 `git status` 均 clean（**未改源码、未 commit**）；`docs/research/` 目录由其他协作者创建，本报告写入 `docs/research/03-verify.md`；验证期间出现其他协作者的未跟踪目录 `policy/`、`tools/`，非本验证产生 |
| 提交 | **仅 1 个提交**：`131af4d9f54e3dd5efbf14668af79fe0d9513dd0`，`2026-12-28 20:43:22 +0800`，作者 `Sultan Sah`，提交信息「v4.1 + L1/L2 神经-符号世界模型底座」，35 files, 9677 insertions（根提交） |
| 历史可追溯性 | `git rev-list --count HEAD = 1`：v1.x/v2.x/v3.x 迭代与红队轮次无 git 历史可查（被压成单提交），因此「红队 8 轮」等历史陈述无法从版本历史独立核验 |
| Remote | `origin = https://github.com/SultanSah/silicon-brain-core.git`（公开仓库） |
| LICENSE | MIT License，`Copyright (c) 2026 深圳浑沌数字化实验室科技有限公司`（21 行，标准 MIT 正文）；与 README badge/L235 的 MIT 一致 |
| CONTRIBUTING | 存在（43 行）：先跑验证（列 6 条）、改动遵守六条宪章、签名/openssl 说明、禁止提交私钥、MIT 贡献许可。**漂移**：称「CI 跑的就是这六条」，实际 `ci.yml` 为 8 条 |
| 第三方 Python 依赖 | **无**：无 `requirements*.txt` / `pyproject.toml` / `setup.py` / `setup.cfg` / `Pipfile` / `package.json`；`silicon_core/`、`silicon_world/`、`tests/`、`checks/`、各脚本的 import 扫描结果为标准库（`argparse ast base64 binascii collections concurrent dataclasses hashlib inspect json math os random re shutil socket socketserver sqlite3 subprocess sys tempfile threading time types typing urllib`）+ 内部模块（`silicon_core`、`silicon_world`） |
| 外部可执行依赖 | `openssl`（Ed25519 签名/验签；本机不在 PATH，由 `trust.py::find_openssl()` 回退到 `C:\Program Files\Git\usr\bin\openssl.exe`，OpenSSL 4.1.0）；`DockerSandbox` 需 docker（演示未用，`SubprocessSandbox` 用当前 Python 子进程）；`sqlite3` 为标准库 |
| 安装方式 | 无可安装包元数据；脚本靠 `sys.path.insert(0, 仓库根)` 直接运行，README 用 `python3 <script>` |

---

## 八、可复现性观察

1. **平台差异是核心变量**：同一份代码在 Ubuntu + Python 3.11（CI run #16 success）全绿；在 Windows 11 + Python 3.13.14 + cp936 默认环境下直接运行，**5/8 条脚本 exit 1**（纯打印编码问题），且 `-X utf8` 会触发 **3 项真实测试失败**（`RemoteSession` 编码缺陷）。README 未声明 Windows 限制或 `PYTHONIOENCODING` 建议。
2. **本机可行的运行时规避**（不改源码）：
   - 仅想跑完自检/探针并拿到干净退出码：`set PYTHONIOENCODING=gbk:replace`（cmd）或 PowerShell `$env:PYTHONIOENCODING='gbk:replace'`，再运行 `tests/test_core.py`、`tests/test_world.py`、`probe.py`（实测 138/138、15/15、18/18，exit 0；✓ 显示为 `?`）。
   - `checks/field_audit.py` 用 `python -X utf8`（实测 exit 0）；`demo.py` 用 `python -X utf8` 或 `gbk:replace`（实测 exit 0）。
   - **不要**用 `python -X utf8` 跑 `tests/test_core.py` / `probe.py`（父子编码错位 → 3 项失败 / 第 17 条崩溃）；也不要用 `PYTHONIOENCODING=utf-8` 跑 `probe.py`（attach 失败）。真正修复需改 `remote.py`（见 5.2）。
3. **耗时**（Windows，含进程启动，单位秒）：`test_core` 默认 10.46 / gbk:replace 8.29 / -X utf8 5.86；`test_world` 4.29 / 4.01 / 5.36；`probe` 1.09 / 2.40（gbk:replace）/ 2.94（utf8）；`code_checks` 1.06；`field_audit` 0.33 / 0.32；`spec_checks` 0.39；`demo` 0.55 / 0.48；`world_demo` 2.66。全套 8 条逻辑通过路径合计约 **20–25 秒**量级，属轻量级纯标准库测试。
4. **未进行的直接实测**：Linux/Ubuntu 本机、Python 3.11、macOS 未亲跑；Ubuntu + 3.11 的通过性依据是 `ci.yml` 内容 + GitHub Actions API run #16 `success`（B 级外部证据，非本轮本地复现）。红队轮次、历史缺陷计数无原始产物，无法复现（C/D 级）。
5. **清理情况**：所有临时输出写在 `%TEMP%`（`sbc_*.txt`、`sbc_*.py` 等），未污染仓库；`git status` 中仅出现其他协作者的未跟踪目录与本报告文件；未执行 git commit。

---

## 九、证据台账（prism-ledger）

| ID | 主张 | 类型 | 等级 | 来源定位 | 状态 |
|---|---|---|---|---|---|
| C1 | Windows 11 + Python 3.13.14 默认 GBK stdio 下，`test_core.py`/`test_world.py`/`probe.py`/`field_audit.py`/`demo.py` 均以 exit 1 结束，原因是打印 `✓`/`🔒` 等非 GBK 字符抛 `UnicodeEncodeError`（逻辑本身未失败） | observation | A | 本轮命令输出与 traceback（tests/test_core.py L1900、tests/test_world.py L474、probe.py L75、demo.py L119、checks/field_audit.py L153） | established |
| C2 | 设置 `PYTHONIOENCODING=gbk:replace` 后，`test_core` 138/138、`test_world` 15/15、`probe` 18/18 全部通过，exit 0 | observation | A | 本轮命令输出：`通过 138 项`+`全部通过`；`通过 15 项`+`全部通过`；`拦住 18 / 18` | established |
| C3 | `python -X utf8 tests/test_core.py` 为 135 通过 / 3 失败，3 项均因 `RemoteSession` 子进程 stdio 编码错位（`Popen(text=True)` 未指定 UTF-8）；`probe.py -X utf8` 在第 17 条前同样崩溃 | observation | A | 本轮输出；`silicon_core/remote.py` L352–356；`remote_server.py` L57；`probe.py` L243 | established |
| C4 | README 的 `131 项 / 13 条` 在 L34、L97、L112、L113、L158 共 5 处与实测 138 项 / 18 条不一致；同文件 L11–12、L81–83、L217–219 与实测一致 | observation | A | README.md 对应行号；本轮静态计数 `@check(` 138/15、`expect(` 13 + `report(` 5 | established |
| C5 | README badge「自检 153 项通过」= 138 + 15，实测一致 | observation | A | README.md L11；本轮输出 | established |
| C6 | 构建期检查合计 9 项 = `code_checks` 5 + `spec_checks` 4，均 exit 0；`field_audit` 盘点 49 字段 / 7 类记录，`-X utf8` 下 exit 0 | observation | A | 本轮三条命令输出 | established |
| C7 | `verify_ledger.py` 不支持 `--help`（当作路径，exit 1）；实测完好账本 exit 0「通过」、篡改账本 exit 1「断裂于第 0 条」 | observation | A | 本轮命令输出 + `verify_ledger.py` L28–62 | established |
| C8 | 仓库没有任何第三方 Python 依赖声明或导入；运行期外部依赖为 `openssl` 可执行文件（本机由 `find_openssl()` 回退到 Git 自带 OpenSSL 4.1.0） | observation | A | 文件系统扫描 + import 扫描 + `silicon_core/trust.py` 候选表 + 实际执行 openssl | established |
| C9 | 分支 `main`、单提交 `131af4d`（2026-12-28 20:43:22 +0800）、工作树干净；LICENSE 为 MIT；CONTRIBUTING 写「CI 跑的就是这六条」与 `ci.yml` 8 步不一致 | observation | A | `git status/log/rev-list`；LICENSE；CONTRIBUTING.md L8–15；`.github/workflows/ci.yml` | established |
| C10 | `ci.yml` 在 `ubuntu-latest` + Python 3.11 上跑全部 8 条命令，无 Windows/macOS、无 3.12/3.13 矩阵；GitHub Actions 最新 run #16（head 131af4d）conclusion=success（2026-12-28T12:47:30Z–12:47:57Z） | observation | A/B | `.github/workflows/ci.yml`；`https://api.github.com/repos/SultanSah/silicon-brain-core/actions/runs?per_page=10`（本轮抓取） | established |
| C11 | README「红队 8 轮全 FAIL」及历史轮次缺陷数字无法从仓库独立复现（无红队脚本/报告，git 历史仅 1 个提交） | observation | C | README.md L174–192、THREAT_MODEL.md；`git rev-list --count HEAD = 1` | insufficient |
| C12 | 在 Ubuntu + Python 3.11（CI 环境）上 README 的 138/15/18 全部通过；Windows 的失败不改变 CI 数字成立 | inference | B | C10 的 run #16 success + ci.yml 无 continue-on-error + 本轮 Windows 对照 | conditional |

**关键推断链**：C1（本地默认环境 5 脚本 exit 1，均为打印字符）→ 推断“逻辑通过但汇总打印不兼容 GBK”（C2 反证式确认：替换字符后 138/138、15/15、18/18）→ C3 证明另有一处真实跨平台 bug（RemoteSession Popen 编码）→ C10/C12 解释为何 CI 一直绿（Ubuntu UTF-8 + 仅 Python 3.11）→ C4 指出 README 旧数字，C11 把不可核验的红队叙述单列。以上观察均在当前 Windows 环境、当前 HEAD 131af4d 下取得；新鲜度满足，且没有用旧日志或记忆代替本轮实测。

---

## 十、未决项与建议（本轮未改任何源码/配置）

1. **建议给 `silicon_core/remote.py` L352 的 `Popen` 增加 `encoding="utf-8"`**（并考虑 `errors`），同步给 `tests/test_core.py` L1253/L1259/L1699、`tests/test_world.py` L463 的 `subprocess.run(text=True)` 显式 `encoding="utf-8"`；否则在 Windows 上开启 UTF-8 模式（`-X utf8` / `PYTHONUTF8=1` / 系统区域“Beta: 使用 Unicode UTF-8”）时，进程外账本/配置锁定测试会稳定失败。
2. **汇总打印改 ASCII 安全**（如用 `[OK]`/`[FAIL]`，或在脚本入口 `sys.stdout.reconfigure(errors="replace")`），可一并消除 5 条脚本在 GBK 控制台的 exit 1。
3. **CI 增补**：`strategy.matrix` 加入 `windows-latest` 与 Python 3.12/3.13（至少 `windows-latest` × 3.11/3.13）；在 Windows job 上显式测试 README 原始命令；加 `timeout-minutes`、`permissions: contents: read`；可选加 `verify_ledger.py` 独立正/反例步骤。
4. **文档同步**：README 五处旧数字改为 138/18；`CONTRIBUTING.md` 的验证清单与「CI 跑的就是这六条」改为 8 条（补 `tests/test_world.py`、`world_demo.py`）；`verify_ledger.py` 可加 `--help` 或 README 注明用无参数查看用法。
5. **未决证据缺口**：红队 8 轮与 v1.5/v1.9 攻击统计缺原始产物（脚本、日志、冻结快照），若要复核需作者提供；本报告只能标注“不可独立核验”。Linux 本机未亲跑，若需 A 级确认可在 WSL/Ubuntu 中按 CI 命令复跑 8 条。

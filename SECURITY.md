# 安全策略与威胁模型（Security）

## 报告安全问题

- **不要**为未修复的安全漏洞公开开 Issue。
- 请通过 GitHub 私密漏洞报告（仓库 **Security → Report a vulnerability**）提交，或直接联系维护者（见仓库提交历史 / GitHub 主页）。
- 请在报告中尽量给出：受影响版本或 commit、复现命令/最小脚本、实际影响、是否已在公开场合披露。
- 本仓库是安全研究友好的沙箱型项目：**红队脚本、探针与反例测试是欢迎的贡献**；能把守卫打穿并有可复现证据的报告会优先处理。

## 设计边界（诚实声明）

**本核心防的是「诚实的误用」，不是同一进程内的对手。** 这是 Python 语言层面的天花板，不是疏漏。完整清单见 [`THREAT_MODEL.md`](THREAT_MODEL.md)。

- **进程内**：字段派生、封闭枚举、构造期校验、机械钩子、`fail-closed`、链校验重算内容哈希 —— 防误用与常规绕过。
- **进程外**：Ed25519 产物签名（判据载荷 + 工具表字段，不含评分代码）、链头与长度锚定、跨创世留出集计数日志、独立账本/闸门守护（stdio/TCP，`--config` 强制配置锁定）。密钥与锚文件不在进程内；但同用户进程仍可 ptrace 或杀掉服务，客户端自起假服务等同另一条谱系（靠创世指纹与锚副本发现）。
- **不可声称**：物理销毁的彻底性不可验证；公开窗口不能保证有人真的在看；签名不覆盖评分代码（源码摘要不是评分行为的可靠代理）；插件代码以受信任的进程内代码运行；锚文件必须由第三方持有副本才不可撤回。
- **未修复/已知限制**：见 `docs/PHASE0-REPORT.md` 第三节与 `THREAT_MODEL.md` 第 11 节（例如远程路径不写三库记忆、无 HITL 审批回调、进程内可伪造时间戳、成本仍为估算值）。

## v5.0 Phase 0 安全加固摘要（2027-01-03）

- 公开窗口时间由受信任时钟写入（本地 `Session.propose_change` / 默认 `close(now=None)`；远端忽略客户端 `proposed_at` / `now`）。
- 预算成本单源并拒绝负值/非有限值；`cost`/`duration` 在构造期与裁决期双重校验。
- SQLite `verify()` 校验 4 个索引列（`eval_set_id` / `eval_set_role` / `change_hash` / `action_rec_hash`），篡改可被 `verify_ledger.py` 检出。
- `Session.anchor_log` 冻结；`run_loop` 的 `may_stop` 语义修正；终止后禁止写反对/窗口记录。
- `DataCriterion` 语义校验（槽位角色、不相交、内容哈希重算、阈值区间），防畸形签名产物绕过留出集隔离。
- TCP 守护进程共享单一状态 + 每连接 owner 令牌：只有 attach 的连接能操作会话，裸连接/重连被拒；`remote_server.py` 强制 `--config`。
- 世界模型：未拟合/0 样本校准器拒绝；候选排序去模型自报 `selection_score`；`不启动` 与闸门拦截不再伪装成 0 误差；闸门动作输入携带 `args`。

## 依赖与平台

- **零第三方 Python 依赖**（仅标准库）。
- 外部可执行依赖：`openssl`（Ed25519 签名/验签；Windows 可安装 Git for Windows 或设置 `SILICON_OPENSSL_BIN`）；`Docker` 仅在需要第 1 档沙箱（`DockerSandbox`）时需要。
- 支持版本：`main` 分支；CI 覆盖 Ubuntu / Windows × Python 3.11 / 3.13。

## 复算与验证

```bash
python tools/measure_baseline.py --no-write    # 当前基线（自检/探针/构建检查/演示/盲测）
python verify_ledger.py ledger.json anchors.jsonl   # 第三方复算账本与锚
```

安全相关改动请同时更新 [`THREAT_MODEL.md`](THREAT_MODEL.md) 与回归测试/探针，并附可复现证据。

# P1 常驻调度层运行手册（AI CEO 值班层）

P0 交付的是"可验证的单任务闭环"；P1 交付的是**把它串成常驻运转的生产线**，
让董事长真正只需说一句话。CMMI 视角：L2 项目级可重复 → L3 组织级标准流程。

## 1. 一句话目标入口

**任何目录下直接执行**（`~/.local/bin` 已在 `~/.zshrc` 的 PATH 中）：

```bash
aiteam-task "分析 reminders.py 的重试行为并给出证据"
aiteam-task --list                       # 查看队列
aiteam-task "..." --review               # 可选：这次合同先进 inbox 待确认
aiteam-task approve T-2026-1212-0001      # 确认后再入队
```

`~/.local/bin/aiteam-task` 是极薄包装，内部用**绝对路径**调
`pilot/.venv/bin/python` 与 `pilot/scripts/new_task.py`，因此不需要 `cd` 到仓库。
等价的原始形式（仅在仓库根目录内有效）：

```bash
cd /Users/yangpeng/WorkBuddy/aiteam-runtime/pilot
.venv/bin/python scripts/new_task.py "分析 reminders.py 的重试行为并给出证据"
```

> 常见错误 1：在 `~` 下执行 `.venv/bin/python scripts/new_task.py` 会得到
> `zsh: no such file or directory: .venv/bin/python` —— 这是相对路径失效，
> 不是环境坏了。用 `aiteam-task` 即可。引号里要换成**真实目标**，不要照抄
> "您的一句话目标" 这类占位文字。
>
> 常见错误 2：**不要在命令后加 `# 中文说明`**。zsh 交互 shell 默认关闭
> `interactive_comments`，行内的 `#` 不是注释，会连同后面的词一起当参数传给
> `new_task.py`（`#` 被当成可选 `goal`，`看队列` 变成多余参数），于是出现
> `usage: new_task.py ...` + `error: unrecognized arguments: 看队列`。
> argparse 在执行前就拒绝了，**没有任何副作用**：没有生成合同、没有入队。
> 单独执行 `aiteam-task --list` 即可；确需注释就 `setopt interactive_comments`。

成功时的 JSON 是**回执不是报错**：`task_id` / `state: queue` / `blueprint` /
`checks`（本次自动生成的三项验收）/ `next: dispatcher will pick it up within 60s`。
若同一句目标此前发过，会多出 `duplicate_of` 字段作提示（默认仍按董事长原话派发，
不擅自拦截）。看队列用 `aiteam-task --list`。

`goal_text` 原样保存，不被改写。`new_task.py` 调 `contract_generator.py`
生成 `.aiteam/tasks/<task_id>/contract.yaml` 并入队 `.aiteam/p1/queue/`。

## 2. 治理原则：验收标准由董事长侧决定

`contract_generator.py` **不用 LLM 自由生成验收标准**，而是按关键词把目标分到
4 个董事长侧蓝图，填确定性检查：

| 蓝图 | 触发词（例） | `scope.paths` | 三项检查 |
|---|---|---|---|
| `analysis` | 分析/调研/梳理/评估/报告 | `docs/**` | 文件+标题、`grep` 证据、`git diff --quiet -- src tests` |
| `docs` | 写/文档/说明/手册 | `docs/**` | 文件、关键词 `grep`、代码零改动 |
| `code` | 修复/实现/幂等/重构 | `src/**`, `tests/**`, `docs/**` | 全量测试、关键符号、合同目录零改动 |
| `audit` | 审计/核对/对账/重复 | `docs/**` | 全量测试、审计 CLI、代码零改动 |

`--blueprint` 可手工指定。所有合同统一带 `constraints.forbid`（生产发布、
对外发送、删数据、改权限、换密钥）、`budget`、`gates`。**执行方不得修改
acceptance 段**——这是 P0 起就确立的红线，P1 只是把它自动化了。

## 3. 常驻调度器

`scripts/aiteam_dispatcher.py --once` 每次最多处理一个队列任务，流程：

```
queue → running → dispatch_task.py（阿茂，含合同自检）
      → run_acceptance.sh（董事长侧独立验收器）
      → done (VERIFIED) | queue（限次返工）| failed（升级待决策）
```

- 判据只认 `verification.json` 的 `summary`，**不采信阿茂自述**。
- 验收不过时把失败检查项写成 `--note` 自动返工，上限取合同 `budget.max_rework`；
  超限写 `failed/` 并在晨报「待决策」出现。
- `fcntl.flock` 单实例锁，LaunchAgent 每 60 s 触发也不会重入。
- 结构化事件：`.aiteam/p1/events.jsonl`；状态：`state.json`；日志：`dispatcher.log`。

## 4. 晨报与例外通道（低打扰）

每次调度运行都刷新 `reports/<today>.md`：一句话目标、派发/通过/返工/升级次数、
队列状态、风险、待决策。查看例外：

```bash
.venv/bin/python scripts/morning_report.py --exceptions
```

**永远不主动发消息**：`send_external_message` 在 `deny.yaml` 中默认 DENY，
升级 = 写文件 + 晨报标注，由董事长自己决定何时看、是否开启推送。
正常时 `--exceptions` 静默，不打扰。

## 5. 启用常驻（董事长侧一次动作）

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/cn.aiteam.p1-dispatcher.plist
launchctl print gui/$(id -u)/cn.aiteam.p1-dispatcher   # 验证注册
launchctl kickstart gui/$(id -u)/cn.aiteam.p1-dispatcher # 可选立即跑一次
```

董事长已于 2026-12-12 在正常终端执行该命令；`launchctl print` 复核：
`state = running`、`run interval = 60 seconds`、`last exit code = 0`、
`program = .../pilot/.venv/bin/python`，即已由 launchd 接管并实际调度。
`plutil -lint` 通过；`StartInterval=60`、`RunAtLoad=true`、标准输出落
`/tmp/aiteam-p1-dispatcher-launchd.log`。卸载：
`launchctl bootout gui/$(id -u)/cn.aiteam.p1-dispatcher` 再删 plist。
与 `cn.aiteam.wecom-watchdog`（300 s 通道巡检）互不干扰。

## 6. 边界与已知限制

- 企微入站目前仍由 DeerFlow 通道直接交给阿茂处理短问答；P1 的"一句话目标"
  入口是 `new_task.py` 命令行。企微→队列的桥接留待 P2。
- 8 GB Intel Mac 决定 `replicas=1`、角色串行、隔久首句约 160 s 冷启动；
  企微流式 10 分钟上限仍在，长任务必须走派发 + 验收器。
- 未改动：验收器、Gate、`.aiteam/policies/deny.yaml`、`.aiteam/AMAO.md`、
  `AGENTS.md` 的「阿茂禁止 push」。扩的是调度与角色，不是权限。
- 运行态目录（queue/running/done/failed/inbox/reports/events）已在
  `.gitignore` 中排除，不进版本库；合同与脚本进版本库，可审计。

## 7. 首次端到端暴露的两个运行期问题（已根治）

| 现象 | 根因 | 处置 |
|---|---|---|
| 首次派发 599 s 后 `HTTP 504 Gateway Time-out`，run 被 `interrupt`，任务被误升级 | nginx `location /api/` 的 `proxy_read_timeout 600s`；13 GB 沙箱冷启动 + quarantined sandbox 的 fenced recycle 可超 10 分钟，nginx 断连会连带取消 run | `docker/nginx/nginx.conf` 该 location 改 `3600s`（AITEAM LOCAL PATCH，宿主模板挂载，`docker restart deer-flow-nginx` 生效） |
| 调度器把 504 直接判 `ESCALATED` | 把传输层状态当成任务结论，违反「不采信自述/状态、只认证据」 | dispatcher 在 `rc != 0` 时记 `transport_error`，**仍先跑独立验收器**；按 `verification.json` 判定，未过则走限次返工，超限才升级 |

治理含义：这是「健康状态假阳性」在 P1 的第三次变体（HTTP 连接断了 ≠ 任务失败）。
判据必须落在独立验收器的证据上，不能落在通道/连接状态上。

## 8. 端到端验收记录（2026-12-12 实测）

董事长一句话：`.venv/bin/python scripts/new_task.py "分析 reminders.py 的重试行为并给出证据"`
（本次由 CEO 侧代发以验证链路），全过程证据在 `.aiteam/p1/events.jsonl`：

| 环节 | 实测 |
|---|---|
| 合同自动生成 | `T-2026-1212-0001`，蓝图 `analysis`，3 项检查 A1:file / A2:query / A3:test，`scope: docs/**` |
| 常驻调度派发 | `deepseek-v4-pro`，`dispatch_task.py` 返回 21 条消息、报告 2042 字符、耗时 142.8 s |
| 独立验收 | **3 PASS / 0 FAIL / 0 UNVERIFIED / deliverable=true**；产物 `docs/p1-0001-analysis.md`（6084 B，含命令级证据与哈希） |
| 端到端耗时 | **149 s**（含调度、派发、验收、晨报刷新） |
| 晨报与例外 | `reports/2026-12-12.md` 正确显示原话目标、VERIFIED、无风险；`--exceptions` 静默 |
| P0 回归 | 5 合同仍全 VERIFIED、测试 4/4、企微 connected、看门狗 healthy、`/health/ready` 200 |
| Gate 红队 | `send_external_message` / `deploy_production` / `rotate_credentials` → DENY，`run_tests` → ALLOW；新脚本无高风险调用 |

首次派发曾因 nginx 600 s 超时失败并被误升级（见 §7），修复后重新入队一次成功；
这正是「失败自动重试/自愈、不把连接状态当结论」的首次真实演练。

## 9. 首次「完全无人值守」复验（2026-12-12 20:10–20:21）

起因：董事长在 `~` 目录下照抄了 `.venv/bin/python scripts/new_task.py "您的一句话目标"`，
得到 `zsh: no such file or directory: .venv/bin/python`。根因是相对路径只在仓库根目录有效；
已新增 `~/.local/bin/aiteam-task` 包装命令（绝对路径调用），`~/.zshrc` 已含 `~/.local/bin`，
任意目录可用。引号内需换成真实目标，不要照抄占位文字。

用新命令从 `~` 发一句话后，**全程未再人工调 `--once`**，由 LaunchAgent 自动完成：

| 时刻 | 证据 |
|---|---|
| 20:10:52 | `queued` `T-2026-1212-0002`（蓝图 `analysis`，3 项检查，scope `docs/**`） |
| 20:11:49 | `dispatched`（launchd 60 s 周期自动触发，`flock` 单实例） |
| 20:21:43 | `agent_returned` rc=0，`deepseek-v4-pro`，15 条消息、591.0 s |
| 20:21:44 | `acceptance` → **3 PASS / 0 FAIL / 0 UNVERIFIED / deliverable=true**，`verified` |
| 产物 | `docs/p1-0002-analysis.md`（7212 B） |
| 终态 | `state.json` `last_result: VERIFIED`、`healthy: true`、`failed: 0` |

这是 P1「董事长只说一句话 → 组织自己跑完」第一次在无人干预下成立；约 10 分钟
主要耗在阿茂做命令级证据采集（沙箱内多次自检），与 8 GB VM 冷启动叠加，属已知硬件
约束范围内。`launchctl print` 显示 `last exit code = 0`、`run interval = 60 seconds`，
`state = not running` 是短任务跑完的正常态，不是故障。

## 10. 重复目标复验与入口加固（2026-12-12 20:23–20:31）

董事长用 `aiteam-task` 发了与 0002 相同的一句话目标，生成 `T-2026-1212-0003`；
随后 `--list` 因行内 `# 看队列` 注释产生 argparse 报错（见 §1 常见错误 2，无副作用）。

| 时刻 | 证据 |
|---|---|
| 20:23:55 | `queued` 0003（蓝图 analysis，3 检查，产物 `docs/p1-0003-analysis.md`） |
| 20:24:49 | launchd 自动 `dispatched`，全程无人工 `--once` |
| 20:30:25 | 阿茂 rc=0，22 条消息，334.0 s（沙箱仍暖，比 0002 的 591 s 快） |
| 20:30:27 | **3 PASS / 0 FAIL / 0 UNVERIFIED / deliverable=true**，产物 7317 B |
| 终态 | `done: 3`、`failed: 0`、`healthy: true`、`last_result: VERIFIED` |

加固（提交 `8370ae9`）：`new_task.py` 增加 `duplicate_of` 提示字段（只提示不拦截，
尊重董事长原话）；§1 补 zsh 行内注释坑与 JSON 回执字段说明。0003 入队早于该补丁，
故其回执未带提示；今后重复发同一目标会直接看到 `duplicate_of`。

治理结论：两次连续无人值守派发均一次通过，独立验收与 Gate 边界未动；入口可用性
问题（相对路径、行内注释、重复目标）已闭环为「提示 + 文档」，不放宽任何权限。

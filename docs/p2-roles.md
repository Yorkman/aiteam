# P2 虚拟团队 + 企微派单桥接运行手册

P1 交付了「董事长说一句话 → 常驻调度 → 独立验收」；P2 交付了**一支有分工、
产出可追溯的 AI 团队**，以及**企微显式派单入口**。CMMI 视角：L2 项目级可重复
→ L3 组织级标准流程的「角色与职责」补齐。

## 1. 设计边界（8 GiB Intel Mac 的硬约束）

| 约束 | 选择 |
|---|---|
| 不能并发多容器 | 角色**串行、共用同一 DeerFlow thread**（`task-<task_id>`），沙箱复用，零新增容器 |
| 不能改 DeerFlow 平台配置 | 不改 `config.yaml`、不改通道、不重建镜像；角色链在董事长侧 Python 层编排 |
| 验收器必须独立 | reviewer 是 `acceptance_runner.py` **程序**，不是 LLM、不在执行链上 |
| 任何新组件失败不能拖垮生产线 | `fallback_to_p1: true`，失败记 `role_degraded` 后回退到已验证的 P1 单 Agent 路径 |
| 不扩权 | Gate、`deny.yaml`、`AMAO.md`、`AGENTS.md` 全部未改；桥接只读、永不向企微发消息 |

## 2. 四个角色

| # | 角色 | 类型 | 产出 | 是否独立 |
|---|---|---|---|---|
| 1 | 规划师 | LLM（`deepseek-flash`） | `.aiteam/runtime/<task>/roles/planner.md` | 否 |
| 2 | 阿茂（开发/执行） | LLM（`deepseek-v4-pro`，沿用 `dispatch_task.py`） | 合同交付物 + `roles/agent_report.md` | 否 |
| 3 | 独立验收官 | 程序 `acceptance_runner.py` | `verification.json`（唯一判据） | **是** |
| 4 | 值班汇报 | 程序 `morning_report.py` | `reports/<today>.md` | **是** |

规划师与开发者共用 thread，规划内容随对话记忆进入开发者上下文，同时以
`--note` 注入提示词（截断 1500 字）。**规划师被要求不使用任何工具、不改任何文件**，
避免与交付物冲突。每角色写一条带时间戳、模型、耗时、产物 sha256 的记录到
`roles/chain.json`；查看：

```bash
.venv/bin/python scripts/role_chain.py --summary T-2026-1212-0004
```

`chain.json` 的 `role_count` 与 `independent_roles` 是「单任务出现 ≥2 个角色产出物
且可追溯」这条 P2 验收判据的直接证据。

## 3. 企微派单桥接（`wecom_bridge.py`）

DeerFlow 把企微会话落在网关 SQLite 的 msgpack checkpoint 里（日志只有
`text_len`，没有正文）。桥接以**只读**方式 `docker exec` 读出
`channel_conversations` 中 wecom 会话的最新 checkpoint，解析 HumanMessage 文本；
**只有显式触发词**的消息才转成合同：

```
派单：分析 XXX 并给出证据
派单: 写一份 XXX 说明
#任务 审计 XXX
```

- 普通聊天完全不受影响，仍由企微通道交给阿茂短问答。
- 首次轮询只做**基线化**，不回放历史消息；游标在 `.aiteam/p2/bridge_cursor.json`。
- 由 P1 已启用的 60 s LaunchAgent 顺带轮询（`bridge_poll()`），**无需新 LaunchAgent**。
- 永不向企微发消息（Gate 默认 deny），桥接事件写 `.aiteam/p2/bridge_events.jsonl`。

诊断与自测：

```bash
.venv/bin/python scripts/wecom_bridge.py --dry                    # 只读列出解析到的入站文本
.venv/bin/python scripts/wecom_bridge.py --selftest "派单：..."      # 直接验证入队侧
```

## 4. 配置与开关

`.aiteam/p2/config.yaml` 是唯一开关（版本化、董事长侧）：`roles.enabled`、
`roles.fallback_to_p1`、`roles.planner_model/developer_model`、`bridge.enabled`、
`bridge.trigger_prefixes`。关闭 `roles.enabled` 即完整回退到 P1；关闭
`bridge.enabled` 即停用企微派单，不影响命令行入口 `aiteam-task`。

## 5. 治理红线复核

- 合同仍是唯一验收标准；执行方不得改 acceptance 段。
- 判据只认 `verification.json`，不采信任何角色自述；「健康状态假阳性」的前三次
  变体教训在这里继续适用。
- 新增脚本无 `git push`、无对外发送、无凭据读取；`send_external_message`、
  `deploy_production`、`rotate_credentials` 仍被 Gate DENY。

## 6. 已知限制

- 角色是**串行虚拟团队**，不是并行多 Agent；并行需要换机/上云（P2 硬件路线）。
- 桥接依赖网关 checkpoint 结构（msgpack ExtType code=5）；DeerFlow 升级若改结构，
  `--dry` 会立刻暴露，桥接失败只写 `bridge_error`，不影响派发主线。
- 企微流式消息 10 分钟上限仍在；长任务继续走「派单 → 调度 → 验收器」。

## 7. 休眠 stall 可观测性（2026-12-17 加固）

背景：`T-2026-1212-0004` 第二次派发，`dispatched` 到 `agent_returned` 的
wall clock 为 8h39m，而 agent 内部只报 43.9 s / 0 条消息；`T-2026-1212-0005`
则耗时 2h17m 且成功 VERIFIED。说明 Mac 休眠/唤醒会把短任务拉成超长壁钟时间，
而当时没有任何进度停滞信号，`subprocess` 的 timeout 在休眠期间也不可靠。

处置（纯观测、不自动终止）：

- `aiteam_dispatcher.py`：`STALL_WARN_SECONDS = 3600`；`running/` item 写入
  `dispatched_at`，`agent_returned` 与 `dispatched` 事件带 `wall_seconds`；
  每次 60 s 巡检执行 `check_stall()`，超阈值且未报过的任务 emit
  `stall_suspected`（同一 `task_id`+`dispatched_at` 去重）。
- `morning_report.py`：风险栏显示执行中任务耗时与近 24h stall 次数，
  **不进「待决策」**（低打扰原则，不因观测项打扰董事长）。
- 明确不设 kill switch：0005 证明长 wall clock 也可能是正常冷启动，
  超时即杀会误伤；先可判定、再谈自愈（CMMI L2→L3 路径）。

判据：隔离自测（临时目录，不污染 `events.jsonl`）构造 2h 假 running item
→ 1 条 `stall_suspected`、二次调用去重后仍 1 条；真实晨报格式正常。

## 8. IM 重发去重（2026-12-17 首次真实派单暴露）

董事长 23:13 发 `派单：写一份 AI 团队当前能力边界说明`，桥接 23:15:04 正确
生成 `T-2026-1217-0001` 并入队；约 9 分钟后因企微仍显示 "Working on it..."
又发了一次**同一句话**（网关日志两次 `text_len=20`）。若无去重，桥接会在
checkpoint 更新后按新消息 index 生成第二份合同，在 8 GiB 机器上白跑一轮。

处置：`wecom_bridge.py::inflight_goal()` 在 `handle()` 前检查
`inbox/queue/running` 是否已有相同 goal；有则 emit `bridge_duplicate_skipped`
（带 `inflight` 证据）并跳过，**不擅自拦截已收口目标的再次派发**——董事长的
原话始终有效，只在未收口阶段避免重复消耗。`seen` 指纹仍按 `index:text` 记录，
所以该消息不会被反复重放。

判据：隔离自测（临时目录）返回 `None` 且写出一条 `bridge_duplicate_skipped`；
真实环境由 60 s dispatcher 顺带轮询，无需新增 LaunchAgent。

## 9. 「(No response from agent)」根因与处置（2026-12-17 23:35）

现象：董事长 23:13 派单、23:22 因看到 "Working on it..." 又发一次同一句话，
企微两次显示 `(No response from agent)`。同时派单首轮 `agent_report` 只有
68 字符（刚读完执行准则就断）。

**同一根因，不是通道/绑定/网络故障**：网关日志出现
`Redis stream producer lease expired for run ...; cancelling its owner`
（15:18:04、15:25:18、15:25:33）与
`RuntimeError('Redis stream producer lease was lost for run ...')`。
企微聊天路径（`thread_id=ce8a3c40...` 的 `runs.stream`）与派单路径
（`thread_id=task-T-...` 的 `/api/runs/wait`）在 8 GiB Intel Mac 上**并发多个 run**，
CPU/内存争抢使 Redis 流生产者的心跳租约过期，网关主动取消 run owner，
通道遂以 24 字符 `(No response from agent)` 收尾（与日志 `response_len=24` 对应）。
`health/ready`、WS 认证、绑定、看门狗全程正常。

处置（纯软件、零扩权、不改 DeerFlow 平台）：

1. 行为规范：**派单后不要在企微追问或重发**。桥接已把触发词转成合同，
   聊天路径再跑一次就是多余 run；看晨报/产物即可（低打扰原则）。
2. `scripts/deerflow_api.py` 的 `wait_run` 请求上下文改为
   `thinking_enabled/is_plan_mode/subagent_enabled: False`——此前企微通道
   在 P0 慢响应修复中已关三项，派发链路仍强制开两项，导致每任务多轮
   模型调用与额外 run，放大租约竞争。合同、验收器、Gate 一律不变。
3. `wecom_bridge.py` 的 `inflight_goal()`（§8）阻止重发生成第二份合同。

不做的：不设并发多 Agent、不改平台 lease 参数、不主动向企微发消息
（Gate 仍 DENY `send_external_message`）。若租约竞争持续复现，唯一根治是
硬件升级（≥32 GB / 云 VM），届时用真实负载数据决策。

## 10. 首次真实 IM 派单端到端收口（2026-12-17 23:13–23:39）

| 时刻 | 证据 |
|---|---|
| 23:13 | 董事长企微发 `派单：写一份 AI 团队当前能力边界说明`（`text_len=20`） |
| 23:15:04 | `bridge_queued` → `T-2026-1217-0001`（docs 蓝图）→ `queued` → launchd 自动 `dispatched` |
| 23:20:48 | 一轮 rc=0 但 `report_chars=68`（6 条消息 / 344 s） |
| 23:20:52 | 独立验收 1 PASS/2 FAIL → 自动 `rework` attempt 1 |
| 23:22:54 | 二轮自动 `dispatched`；23:33 产出 `docs/p1-0001.md` |
| 23:38:50 | 二轮 rc=0，31 条消息 / 956 s wall clock，`report_chars=2125` |
| 23:38:57 | **3 PASS / 0 FAIL / 0 UNVERIFIED / deliverable=true** |
| 23:38:59 | `verified` + `role_chain_complete`（`role_count=4`、`independent_roles=[reviewer,reporter]`） |
| 终态 | `done:5 / failed:0?`（仍有 0004 待决策 1）、`healthy: true`、`last_result: VERIFIED` |

产物 `docs/p1-0001.md`（6533 B，6 章节，sha256 `d9ed29eb…`），依据真实命令输出
与文件（`git log`、`verification.json`、`deny.yaml`、`gate.py`、`AMAO.md`）写成，
含团队角色边界、已验证能力、Gate 硬约束、未验证/BLOCKED 能力、结论表与证据索引。

意义：**P2 企微桥接的最后一块拼图（真实入站触发 → 合同 → 自动派发 →
独立验收 → 晨报）首次在无人干预下闭环**，且中途失败由调度器按证据自动返工，
未惊动董事长。同晚暴露的租约竞争与 IM 重发已按 §8/§9 加固。

## 11. 迟到回声与窗口去重（2026-12-17 23:40 补强）

§8 的 `inflight_goal()` 只挡"未收口"重复，仍漏了一种真实情形：董事长 23:22
发出的重发消息**延迟约 18 分钟**才进 checkpoint（企微聊天 run 被租约取消、
checkpoint 写入滞后），此时 0001 已于 23:38:59 收口为 `done`，桥接遂在
23:40:36 生成 `T-2026-1217-0002`（同一目标）并自动派发。

处置：`wecom_bridge.py::recent_verified(goal, minutes=30)` 检查 30 分钟内
已 VERIFIED 的同目标，`handle()` 中 `inflight or recent` 任一命中即 emit
`bridge_duplicate_skipped`（带 `inflight` / `recent_verified` 证据）并跳过。
**窗口外仍可再次派发同一目标**——不永久拦截董事长原话；命令行
`aiteam-task` 也不受该窗口限制。

判据：隔离自测构造 2 分钟前已完成的同目标 → `handle` 返回 `None`、写出带
`recent_verified` 的事件；2 小时前完成 → `recent_verified` 为空、放行。

对 0002 的处理：它已按正常流程入队派发，**不手动中断**（尊重流程、保留
可重复性证据），跑完后照常归档；新窗口从下一轮 60 s 巡检起生效。

## 12. 企微「有效回答」可见性缺口与完成回执（2026-12-18 董事长授权）

### 12.1 现象与根因

董事长 12/17 23:13 / 23:22 两次在企微发 `派单：写一份 AI 团队当前能力边界说明`，
窗口里只看到 `(No response from agent)`，而系统侧任务实际已闭环：

| 证据 | 值 |
|---|---|
| `T-2026-1217-0001` | 23:15:04 入队 → 首轮 68 字 FAIL → 自动返工 → 23:38:57 **3 PASS** → `docs/p1-0001.md` 6533 B |
| `T-2026-1217-0002` | 23:40:36 迟到回声入队 → 23:51:28 **3 PASS** → `docs/p1-0002.md` 4991 B |
| 终态 | `health 200`、队列全空、`done:6 / failed:1`、工作区干净 |

根因是**两条独立路径 + 一条治理边界**：

1. 企微 inbound 由 `wecom` channel 自己起一个 LLM run 试图直接回答；该 run 与
   派单 run 争用 Redis producer lease，未产出文本，上游 `manager.py` 遂填占位
   `(No response from agent)`。
2. 派单走 `wecom_bridge.py` 只读 checkpoint → P1 合同 → 调度器 → 独立验收，
   交付物落 `docs/**`，按 V4 治理**永不向企微发消息**（Gate `send_external_message`
   DENY）。

即：**执行成功、验收通过，但结果没有回到董事长派单的那个窗口**。这是交付可见性
缺口，不是执行失败；此前 §10/§11 把它记成"端到端闭环"是不够诚实的。

### 12.2 授权与边界

董事长 2026-12-18 选择「开启完成回执（推荐）」。据此开一个**程序化窄口子**，
不是给 AI 团队扩权：

- 唯一写入方：`scripts/wecom_receipt.py`，由 P1 dispatcher 每 60 s 调用；
- 复用平台自带 `notification_deliveries` outbox 与 `NotificationDeliveryWorker`
  （自带 ACK 校验、重试、UNIQUE 幂等），**不改上游代码、不重启容器、不新建 WS**；
- 文本由本地结构化字段拼装（任务号 / verdict / PASS·FAIL·UNVERIFIED / 产物路径 /
  sha256 前 12 位），**非 LLM 生成**、单行 ≤160 字符、无 markdown、无报告正文、无凭据；
- 只回执已收口状态（VERIFIED / ESCALATED），中间状态不打扰；
- 幂等两层：本地 `receipts.jsonl` 账本 + 表 UNIQUE
  `(source_kind, source_key, event, provider, target)`；
- `receipt.baseline_at` 之后收口的任务才自动回执，**历史任务不补刷**；
  显式 `--task` 可单独补发一次；
- `deny.yaml` 的 `send_external_message` 对 AI 团队**仍为 DENY**，此脚本不经
  `gate.py`；`write_production_db` 同理，仅允许本脚本写该 outbox 表。

### 12.3 落地与验收证据

| 检查 | 结果 |
|---|---|
| `wecom_receipt.py --selftest`（10 项格式/确定性/升级标注） | 10/10 PASS |
| `--dry` 自动扫描（baseline 之后无新任务、历史不补刷） | 0 条待发 |
| 显式补发 `T-2026-1217-0002` | `inserted: true`，文本 93 字符 |
| outbox 行 | `status=sent`、`attempts=0`、`last_error=null`、`sent_at=2026-12-17 17:51:41Z` |
| 本地账本幂等 | 二次执行 → `already in local ledger` |
| DB UNIQUE 幂等 | 绕过账本重放同键 → `inserted: 0` 两次 |
| dispatcher 集成 | `--once` → `healthy:true / idle:true` |
| 库内回执行总数 | 1（`sent`），无刷屏 |

企微侧实际呈现（平台 zh-CN runtime 模板 + 我们的结果行）：

```
任务“AI 团队交付回执”
已完成。
结果：T-2026-1217-0002｜VERIFIED｜PASS 3 / FAIL 0 / UNVERIFIED 0｜docs/p1-0002.md｜sha256 582699090cb8…
在 DeerFlow 的对话页查看详情。
```

末行是平台自带模板文案（不改上游），其余为确定性回执。

### 12.4 诚实边界

- 本次只补发 1 条真实回执，**IM 自动触发 → 自动回执的完整新任务尚未实跑**；
  下一次新派单才会验证 `poll()` 自动路径。
- `(No response from agent)` 占位文本与租约竞争**未从根上消除**（本次选择的是
  最小改动方案，未改 `manager.py`）；若董事长后续觉得仍碍眼，可按 §12 授权
  范围再做「触发词不启聊天 run」的上游小改。
- 回执只报"结果摘要 + 产物定位"，不把全文推到企微；完整交付物仍在 `docs/**`。

## 13. 普通聊天也回 `(No response from agent)`：Redis 30 秒硬租约（2026-12-23）

### 13.1 现象

12/23 截图：回执已正常送达（`T-2026-1218-0001 ｜ VERIFIED ｜ 3 PASS`），
但两条**普通聊天**（非派单触发词）都只得到 `(No response from agent)`：

| 董事长消息 | 时间 | 结果 |
|---|---|---|
| 在哪查看结果啊？ | 12/18 13:11 CST | `(No response from agent)` |
| 为什么这台电脑的风扇一直转？是在运行什么高负载的任务么？ | 12/23 10:27 CST | `(No response from agent)` |

### 13.2 根因（两条日志逐秒对齐，模式完全一致）

```
02:27:39  [Bus] inbound enqueued: channel=wecom, text_len=28
02:27:42  Run created -> running, model=deepseek-flash
02:27:46  httpx POST https://api.deepseek.com/ 200 OK
02:28:29  Redis stream producer lease expired for run ...; cancelling its owner
02:28:30  Run -> interrupted / was cancelled
02:29:46  [Manager] streaming response completed: response_len=24, error=None
          ^ 24 字符正好是 "(No response from agent)"
```
12/18 那条同样是 `05:12:01` DeepSeek 200 → `05:12:34` lease expired（33 s）。

根因不是派单并发（§9），而是**单个普通聊天 run 也撞上同一个硬租约**：
`deerflow/runtime/stream_bridge/redis.py::_PRODUCER_LEASE_SECONDS = 30`，
续约每 10 s 一次；这台 8 GiB Intel Mac 上 DeepSeek 首 token 之前事件循环
被饿死 30+ 秒，续约任务错过 deadline，`_cancel_lost_producer()` 直接
`owner_task.cancel()`，run 在**任何 AI 文本产生之前**被中断，
`manager.py` 遂填 24 字符占位文本。§9 的 `wait_run` 三项 context 收敛只
减少了并发 run，**没有触及这个 30 s 上限**，所以普通聊天依然会复发。

### 13.3 处置

把租约宽限期从 30 s 调到 300 s（续约仍每 10 s 一次，仅放宽 deadline）：

- 本地源码 `deer-flow/backend/packages/harness/deerflow/runtime/stream_bridge/redis.py`
  改 `_PRODUCER_LEASE_SECONDS = 300`（附根因注释）；
- `docker cp` 同一文件到 `deer-flow-gateway` 容器内路径并 `docker restart`；
  容器内改前原件备份在 `aiteam-runtime/redis.py.pre-lease-fix.bak`；
- **不改 config.yaml、不改 Gate、不加权限、不加脚本**。

注意：容器内是 `docker cp` 补丁，**镜像重建会丢**；本地源码已同步修改，
将来 rebuild 会自然带上。单 worker 部署，租约放宽无并发副作用
（`_PRODUCER_TRACKING_MIN_TTL_SECONDS` 随之变 1200 s，无害）。

### 13.4 验收

| 检查 | 结果 |
|---|---|
| 真实 LLM run（`deerflow_api.py --thread lease-fix-verify-20261223`） | **耗时 60 s**（远超旧 30 s 租约）仍成功 |
| AI 文本 | `我是 DeerFlow 2.0，一个开源超级智能体，可以帮你做联网搜索与调研…`（63 output tokens） |
| 重启后 `lease expired` 日志 | 0 条 |
| 网关启动 | `Stream bridge initialised: redis`、`Uvicorn running`、`/health 200`、`healthy` |
| 企微 | `WebSocket connection established` → `Authentication successful`，`wecom running=True` |
| LaunchAgent | dispatcher / watchdog 均 `last exit code=0` |
| dispatcher 状态 | `healthy:true / idle:true` |

### 13.5 顺带回答"风扇为什么一直转"

不是当前有高负载任务：实测容器 CPU `gateway 0.96% / redis 4.57% / nginx 0% /
frontend 0%`，队列全空、`done:7 / failed:1`。真实来源是三件事叠加：
① Colima 的 macOS Virtualization.Framework VM（x86_64 + virtiofs）**常驻**；
② dispatcher / bridge / receipt / watchdog 每 60 s / 300 s 的低频轮询；
③ 12/18 那次 `T-2026-1218-0001`（讲话稿）单轮跑了 **1896 s（31 分钟）**
并在最后 HTTP 读超时，那一整天风扇响是正常的。本次网关重启冷启动又花了
约 5 分钟（tiktoken 预热超时、SQLite migration、LangGraph 初始化），也会短暂拉高。

## 14. 企微「一直 Working on it / 不回答」：并发沙箱打满 4 核 + 10 分钟流式窗口（2026-12-23 下午）

### 14.1 现象

14:22 董事长问「现在你可以正常工作了吗」，窗口只回 `Working on it...` 后无下文；
此前 13:11 / 10:27 两条普通聊天为 `(No response from agent)`。董事长明确表示
「不明白你说的问题」并要求立即解决，否则考虑更换方案。

### 14.2 根因（与 §13 的 30 秒租约无关，今天 `lease expired` 为 0 条）

三重叠加，逐条有日志证据：

1. **历史派单重放**：上午修租约时重启网关，企微会话的 checkpoint 变成
   `1f1fe995-bac2-6bff-82c8-1e3d29b1f934`，历史触发词获得新消息指纹，
   桥接 `seen` 认不出，`recent_verified()` 只有 30 分钟窗口挡不住 6 天前的目标。
   14:24:02 / 14:24:10 两条 12/17、12/18 的旧目标被重新入队
   （`T-2026-1223-0001/0002`）。
2. **并发沙箱打满 CPU**：06:32:52 日志 `Created sandbox 1a598841247ecedd for
   thread ce8a3c40...`（企微聊天 run）与 `Created sandbox 30d5e8985080757f for
   thread task-T-2026-1223-0001`（派单 run）。两个 sandbox 各 500%/649% CPU、
   gateway 222%、redis 105%；`docker ps` 都超时 10 秒；出现
   `Repetitive tool calls detected` 与反复 `AIO sandbox recovery`。
3. **企微 10 分钟流式窗口过期**：聊天 run 未能在窗口内产出最终文本，
   企微先展示 `Working on it...`，随后所有 `reply_stream` 更新被拒：
   `errcode=846608, stream message update expired (>10 minutes), cannot update`。
   该僵尸流式队列在内存里持续重试（text_len 25→146，每分钟约 13 次 outbound）。

即：**AI 团队自己重跑历史任务，把董事长聊天的算力抢光了，回答超过 10 分钟，
企微把那条流作废**。§12 的完成回执、§13 的 300 秒租约都没问题，问题在并发准入。

### 14.3 处置（即时止损 + 两条永久护栏）

止损：移除排队重复项、终止重放派发、`docker rm -f` 两个 sandbox/netproxy 容器；
`docker restart deer-flow-gateway` 清掉内存中的僵尸流式队列（190 s 冷启动，
容器内 300 s 租约补丁不丢）。

护栏（可回滚，均不动 Gate、不改 config.yaml 上游、不新建权限）：

- `wecom_bridge.py` 新增 `historical_verified()`，`handle()` 在
  `skip_historical_duplicates: true` 时跳过任何「已有 VERIFIED 同目标」的触发词，
  事件记录 `historical_verified` 字段；显式 `aiteam-task` 旁路不受影响。
- `aiteam_dispatcher.py` 新增 `active_sandboxes()`：派单前若存在
  `deer-flow-sandbox-*` 容器（或 docker 无响应），发 `dispatch_deferred` 并延后派单，
  **董事长聊天优先**。任务不丢失，沙箱回收后下一轮 60 s 自动派发。

配置：`.aiteam/p2/config.yaml` bridge 段加 `skip_historical_duplicates: true`。

### 14.4 验收

| 检查 | 结果 |
|---|---|
| 护栏自测：两个历史目标 | 均命中 `historical_verified`；全新目标不被误挡 |
| 真实 LLM run（`chatfix-verify-20261223`） | **36.6 s** 产出「能正常工作，我已准备好帮你处理任务…」 |
| 重启后 `lease expired` / `846608` / outbound 噪音 | 0 / 0 / 0 |
| 网关启动 | `Stream bridge initialised: redis`、`Uvicorn running`、`WebSocket connection established`、`Authentication successful`、`/health 200` |
| 企微通道 | `enabled:true / running:true`，watchdog 手动 `check` → `healthy:true` |
| 真实桥接轮询（重启后 dispatcher `--once`） | 队列保持 `0/0/0`，`seen` 19 条，无重放 |
| dispatcher | `healthy:true / idle:true`，`last exit code=0` |

watchdog 曾有一轮 `last exit code=1`，原因是重启期间 `/api/v1/auth/initialize` 返回
502，属预期瞬态；重启完成后手动 check 已 healthy，下一轮 300 s 自动恢复。

### 14.5 诚实边界

- 14:22 那条消息**无法补发**：企微流式消息 10 分钟窗口已过期（平台限制，
  非本地可修复），必须由董事长再发一句新消息验证。
- 本次是并发资源争抢，机制上已由「活跃沙箱时禁止派单」硬护栏防复发；
  §13 的租约修复与 §12 的完成回执均保持有效。

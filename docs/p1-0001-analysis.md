# reminders.py 重试行为分析（T-2026-1212-0001）

- 分析对象：`src/aiteam_pilot/reminders.py`
- 分析时间：2026-12-12（UTC）
- 分析基准：HEAD `27aef91`，`git diff --quiet -- src tests` 通过（退出码 0，`src`/`tests` 与 HEAD 一致）
- 被测文件 sha256：`2a05a6334a00023a967cc34a1f656912940ad5972ec82e56fb951f2effaecbcf`
- 测试文件 sha256：`798d41c5799de1b0497acb4dbc7cdb55c05bfe493e85e8ef5cc77761e1867971`

## 结论

`ReminderService.retry()` 目前是一个**纯只读查找**：它仅用 `reminder_id` 从内部字典 `self._reminders` 取出并返回同一条 `Reminder`，不创建重复记录、不改变任何状态、不记录重试次数、不重排 `due_at`、也不校验调用方身份。现有单测 `test_retry_does_not_create_duplicate` 通过（4 passed），说明「单线程下 retry 不产生重复」这一条成立；但重试相关的正确性不完整，存在四类可复现缺陷：未知 id 抛裸 `KeyError`、幂等键跨客户串号、同键不同载荷被静默吞掉、以及并发同键创建可产生重复。下面逐条给出命令级证据。

## 证据

### E1. retry 是只读查找，无状态、无次数、无重排

源码 `src/aiteam_pilot/reminders.py`：

```text
71:    def retry(self, reminder_id: str) -> Reminder:
77:        return self._reminders[reminder_id]
```

探测脚本输出（脚本位于工作区 `/mnt/user-data/workspace/probe_retry.py`，仅读不写仓库）：

```text
== P1 retry existing id ==
same_object: True | before: ('R-000001', 2026-12-20 09:00:00+00:00, '保养提醒') | after: ('R-000001', 2026-12-20 09:00:00+00:00, '保养提醒')
dup_count: 0 | total: 1
has_retry_count_attr: False | dataclass_fields: ['reminder_id', 'customer_id', 'due_at', 'message', 'created_at']

== P3 repeated retry (3x) ==
  retry#1: id=R-000001 same=True total=1
  retry#2: id=R-000001 same=True total=1
  retry#3: id=R-000001 same=True total=1
```

结论：三次 retry 返回同一对象、客户名下仍只有 1 条，且 `Reminder` 数据类字段只有 `reminder_id/customer_id/due_at/message/created_at`，**没有 `retry_count`、没有投递/失败状态、没有 `attempted_at`**。因此 retry 无法区分「成功已投递」与「待重试」，也无法做次数上限或退避。

### E2. 未知 id 抛裸 KeyError

```text
== P2 retry unknown id ==
[retry('R-999999')] KeyError: 'R-999999'
[retry('')] KeyError: ''
[retry(None)] KeyError: None
```

结论：不存在/空/None 的 `reminder_id` 都会抛 `KeyError`（内部字典查找异常直接泄漏给调用方），而非面向业务的领域异常（例如 `UnknownReminderError`）。

### E3. 幂等键跨客户串号（跨客户数据误归属）

```text
== P4 idempotency key reused by different customer ==
first : R-000001 C-100 A的提醒
second: R-000001 C-100 A的提醒 | is_same: True
C-200 实际拥有的提醒数: 0
```

源码：幂等查找仅以 key 命中（第 41–42 行），未把 `customer_id` 纳入键：

```text
41:        if idempotency_key is not None and idempotency_key in self._idempotency:
42:            return self._idempotency[idempotency_key]
```

结论：客户 C-200 用与 C-100 相同的 `idempotency_key` 发起创建，得到的是 C-100 的提醒对象（同一对象），而 C-200 名下实际 0 条。在重试场景中，若上游重试用的是复用 key，可能把 A 客户的提醒串到 B 客户。

### E4. 同键不同载荷被静默吞掉

```text
== P5 same key, different payload ==
returned due_at: 2026-12-20 09:00:00+00:00 | message: 原始 | is_same: True
```

结论：同一 `idempotency_key` 携带不同的 `due_at`（改为 +5 天）与不同 `message`（「被改期的」）再次创建时，返回的仍是第一次的旧载荷，且无任何冲突提示/异常。重试方若以为「已按新载荷重试」，会被静默误导。

### E5. 并发同键创建可产生重复

```text
== P6 concurrent create with same idempotency_key ==
  首次复现 trial=42: 生成 2 条提醒
300 轮 2 线程同 key 并发创建 -> 出现重复的轮次: 3
```

结论：`create` 的「查幂等缓存 → `_sequence += 1` → 写入 `_reminders`/`_idempotency`」并非原子操作（第 41–53 行），两个线程同时用同一个 key 创建时，300 轮中有 3 轮产生了 2 条提醒，突破了「幂等」与「retry 不产生重复」的单线程假设。

### E6. 基线测试

```text
$ bash scripts/run_tests.sh
....                                                                     [100%]
```

4 passed（含 `test_retry_does_not_create_duplicate`）。

## 风险

- 以上缺陷在**单线程、正确传 id 的既有测试路径**下不会暴露，现有 4 个单测无法捕获 E2–E5 的风险，属于测试盲区。
- `retry()` 语义上缺少投递状态与次数/退避约束，无法支撑真实的「失败后重试直到成功」闭环；目前只是「按 id 取回对象」。
- 并发重复（E5）依赖 GIL 与调度时序，属于概率性缺陷，我的探测以 300 轮 2 线程复现了 3 次，样本有限；更大并发/更多轮次下的触发率未进一步统计。
- 本分析**未修改** `src`/`tests`，故不改变现有行为；是否修复、如何修复（例如给幂等键加入 `customer_id` 维度、`retry` 抛领域异常、加锁或用原子结构）超出本任务「只读分析」范围，需董事长侧另行下达任务。
- 沙箱执行侧在本次运行中曾出现「命令响应超时 / Sandbox recovery deferred」故障，后自动恢复；E1–E6 均在恢复后取到的真实输出，未受该故障影响结论。

## 建议（供董事长参考，非本任务交付项）

1. 幂等键改为 `(customer_id, idempotency_key)` 复合键，消除 E3 跨客户串号。
2. 同键不同载荷时显式抛冲突异常（或返回 409 语义），消除 E4 静默吞载荷。
3. `retry()` 增加投递状态/重试计数/退避上限，未知 id 抛领域异常而非 `KeyError`。
4. 对「幂等查重 + 写回」做原子化（锁或 CAS），消除 E5 并发重复。

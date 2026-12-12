# dispatch_task.py 超时处理分析（T-2026-1212-0003）

> 分析对象：`scripts/dispatch_task.py`（137 行）及其直接依赖 `scripts/deerflow_api.py`（103 行）。
> 方法：只读源码审计 + 真实命令输出验证。本任务 `scope.paths` 仅 `docs/**`，不修改任何源码。

## 结论

`dispatch_task.py` 自身**没有任何显式的整体超时控制**，超时行为完全下沉到 `deerflow_api.py` 的 `Client`，并存在一个传输层超时未被捕获的缺口。具体三点：

1. **dispatcher 层无超时**：`main()` 第 113 行直接 `client.wait_run(prompt, f"task-{args.task}", args.model)`，不传任何超时参数；全文件不存在 `try`/`except`/`timeout`/`deadline` 关键字（`grep -nE 'timeout|Timeout|except|try|deadline'` 无匹配，`grep -cE '^\s*(try|except)'` 返回 0）。argparse 只声明 `--task`/`--model`/`--note`，没有 `--timeout` 选项。
2. **单请求 socket 超时在 API 层**：`Client.request(timeout: int = 600)`（`deerflow_api.py` 第 38 行）把超时交给 `urllib.request`。`wait_run` 调 `/api/runs/wait` 时显式传 `timeout=1800`（30 分钟），`ensure_admin` 的两个认证请求用 `timeout=60`。因此“等一个 run 结束”的上限实际由**单个 HTTP 请求的 1800 秒**决定，而非 dispatcher 主动设定的 deadline。
3. **传输层超时未被捕获是缺口**：`Client.request` 只捕获 `urllib.error.HTTPError`（第 49 行）。socket 读/连接超时表现为 `socket.timeout`（`OSError` 子类），被 `urllib` 包装为 `urllib.error.URLError`，而 `URLError` 不是 `HTTPError` 的子类，因此**不会被 `except HTTPError` 捕获**，会一路向上抛出；`dispatch_task.main()` 又没有 try/except，于是进程以未处理异常 + traceback + 非零退出码结束，且第 116–120 行的 `agent_state.json` / `agent_report.md` 都不会被写出。

补充：`elapsed`（第 114 行）与输出的 `elapsed_seconds`（第 126 行）只是事后墙钟统计，**不构成超时控制**，也不触发任何重试或降级。

## 证据

### 1. `dispatch_task.py` 无超时控制、无 try/except

文件 `scripts/dispatch_task.py`（sha256 `50ea5f760025a297a1ac4b16ea36fd74273e86662dee6c580b366b0014b23865`，137 行）。关键段 `main()`：

```text
110          client = Client()
111          client.ensure_admin()
112          started = datetime.now(timezone.utc)
113          state = client.wait_run(prompt, f"task-{args.task}", args.model)
114          elapsed = (datetime.now(timezone.utc) - started).total_seconds()
115
116          (out_dir / "agent_state.json").write_text(
117              json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
118          )
119          final_text = extract_final_text(state)
120          (out_dir / "agent_report.md").write_text(final_text + "\n", encoding="utf-8")
```

真实命令输出（证明全文件无 try/except/timeout/deadline 关键字）：

```text
$ grep -nE 'timeout|Timeout|except|try|deadline' scripts/dispatch_task.py
(no matches)
$ grep -cE '^\s*(try|except)' scripts/dispatch_task.py
0
```

argparse 只声明三个参数，无 `--timeout`：

```text
90      parser.add_argument("--task", required=True)
91      parser.add_argument("--model", default="deepseek-v4-pro")
92      parser.add_argument("--note", default="")
```

### 2. `deerflow_api.py` 的超时参数与异常捕获

文件 `scripts/deerflow_api.py`（sha256 `c43d7d98de435fa60a4f3bf16170407362c92aab79730ccab2a6fee429dca7bd`，103 行）。关键段：

```text
38      def request(self, method, path, body=None, timeout=600):
44          req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
45          try:
46              with self.opener.open(req, timeout=timeout) as resp:
47                  raw = resp.read().decode("utf-8", "replace")
48                  return resp.status, json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
49          except urllib.error.HTTPError as exc:
50              raw = exc.read().decode("utf-8", "replace")
...
60          status, _ = self.request("POST", "/api/v1/auth/initialize", {...}, timeout=60)
...
66              with self.opener.open(req, timeout=60) as resp:
...
70      def wait_run(self, prompt, thread_id, model="deepseek-flash"):
...
78          status, data = self.request("POST", "/api/runs/wait", body, timeout=1800)
79          if status != 200:
80              raise RuntimeError(f"run failed: HTTP {status}: {data}")
81          return data if isinstance(data, dict) else {"raw": data}
```

要点：
- 默认单请求超时 600s，但 `wait_run` 覆盖为 **1800s**，认证请求覆盖为 **60s**。
- 只有 `HTTPError`（HTTP 状态码错误，如 504/502）被转成返回值或 `RuntimeError`；传输层 `socket.timeout`/`URLError` 未被捕获。

### 3. 演示：`URLError` 不会被 `except HTTPError` 捕获

用 `python3` 验证异常层级与捕获行为（真实 stdout）。脚本内 `request_like()` 抛 `URLError(socket.timeout("read timed out"))`，被一个只 `except urllib.error.HTTPError` 的块包裹：

```text
socket.timeout is OSError subclass: True
HTTPError is a subclass of URLError: True
URLError is a subclass of HTTPError: False
Traceback (most recent call last):
  File "<stdin>", line 13, in <module>
  File "<stdin>", line 8, in request_like
urllib.error.URLError: <urlopen error read timed out>
Exit Code: 1
```

结论落地：前两行证明 `socket.timeout`（读超时）是 `OSError` 子类、`HTTPError` 是 `URLError` 子类；第三行证明 `URLError` **不是** `HTTPError` 子类。随后 traceback 证明 `except HTTPError` 抓不住这个 `URLError`，异常直接冒泡终止进程——这正是无 try/except 的 `dispatch_task.main()` 会发生的崩溃路径，且第 116–120 行的 `agent_state.json`/`agent_report.md` 因此不落盘。

### 4. 历史背景印证（`docs/p1-dispatcher.md`）

该运行手册第 122–123 行已记录首次端到端 599s 后出现 `HTTP 504 Gateway Time-out`：根因是 nginx `location /api/` 的 `proxy_read_timeout 600s`（已改为 3600s 并 `docker restart deer-flow-nginx` 生效），且 13GB 沙箱冷启动 + fenced recycle 可超 10 分钟。这说明“run 端到端超过 10 分钟”是真实会发生的事件，dispatcher 层对此没有任何 deadline/降级，只能依赖 nginx 与 `wait_run` 的单请求 1800s 上限。

## 风险

- **未做动态复现**：上述“传输层超时→未捕获异常”的链路是**源码审计 + 异常层级演示**得出的，未在本轮真实网络超时场景下复现（本轮不做真实长时运行，避免制造 600s+ 阻塞）。此为待查项，需董事长侧在有代理/断连条件的环境确认实际 traceback。
- 本轮 `git status --short` 一度显示 ` M scripts/new_task.py`，随后 `git diff --stat` 又为空，说明仓库中存在后台进程（residential dispatcher / watchdog）对脚本文件的瞬时触碰或再生成，非本任务改动。A3 只约束 `src`/`tests`，已确认 `git diff --quiet -- src tests` 退出码为 0。
- 本分析只覆盖 `dispatch_task.py` 与其直接依赖 `deerflow_api.py`，未审计 `acceptance_runner.py`、`run_acceptance.sh`、`aiteam_dispatcher.py` 等其余脚本的超时行为。

#!/usr/bin/env python3
"""P1 low-disturbance reporting: one daily brief, exceptions only when real.

Never sends external messages (Gate denies send_external_message). The chairman
reads reports/YYYY-MM-DD.md or runs --exceptions. Silent when nothing needs him.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
P1 = REPO / ".aiteam" / "p1"


def load_events(hours: int = 24) -> list[dict]:
    p = P1 / "events.jsonl"
    if not p.is_file():
        return []
    cutoff = datetime.now().astimezone() - timedelta(hours=hours)
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            at = datetime.fromisoformat(row["at"]).astimezone()
            if at >= cutoff:
                rows.append(row)
        except Exception:
            continue
    return rows


def failed_items() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((P1 / "failed").glob("*.json"))]


def counts() -> dict:
    return {s: len(list((P1 / s).glob("*.json"))) for s in ("inbox", "queue", "running", "done", "failed")}


def running_ages() -> list[tuple[str, int]]:
    """Wall-clock age of in-flight tasks; sleep/wake can stretch agent wall time."""
    now = datetime.now().astimezone()
    out = []
    for p in sorted((P1 / "running").glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            at = d.get("dispatched_at")
            if at:
                out.append((d.get("task_id", "?"), int((now - datetime.fromisoformat(at).astimezone()).total_seconds())))
        except Exception:
            continue
    return out


def exceptions_text() -> str:
    items = failed_items()
    if not items:
        return ""
    lines = ["# 待董事长决策", ""]
    for it in items:
        lines += [
            f"- `{it['task_id']}`：{it.get('goal', '')}",
            f"  - 原因：{it.get('result', {}).get('reason', 'unknown')}",
            f"  - 合同：`{it.get('contract', '')}`",
            "",
        ]
    return "\n".join(lines)


def daily() -> int:
    events = load_events()
    kinds = Counter(e.get("event") for e in events)
    goal_by_task = {}
    for s in ("inbox", "queue", "running", "done", "failed"):
        for p in (P1 / s).glob("*.json"):
            d = json.loads(p.read_text(encoding="utf-8"))
            goal_by_task[d.get("task_id")] = d.get("goal", "")
    goals = [
        goal_by_task.get(e.get("task_id")) or e.get("goal") or e.get("task_id")
        for e in events if e.get("event") in ("queued", "awaiting_review")
    ]
    today = datetime.now().strftime("%Y-%m-%d")
    state = json.loads((P1 / "state.json").read_text(encoding="utf-8")) if (P1 / "state.json").is_file() else {}
    c = counts()
    ages = running_ages()
    stalls = [e for e in events if e.get("event") == "stall_suspected"]
    lines = [
        f"# AI Team 晨报 · {today}",
        "",
        "## 目标（董事长一句话）",
        *([f"- {g}" for g in goals] or ["- 无新增目标"]),
        "",
        "## 进度",
        f"- 派发 {kinds.get('dispatched', 0)} 次，独立验收通过 {kinds.get('verified', 0)} 次，自动返工 {kinds.get('rework', 0)} 次，升级 {kinds.get('escalated', 0)} 次",
        f"- 队列：待确认 {c['inbox']} / 待派发 {c['queue']} / 执行中 {c['running']} / 已完成 {c['done']} / 待决策 {c['failed']}",
        f"- 调度器：{state.get('healthy', 'unknown')}，最近任务 {state.get('last_task', 'none')}（{state.get('last_result', 'n/a')}）",
        "",
        "## 风险",
        *([
            "- 无" if not failed_items() else f"- 当前有 {len(failed_items())} 项待决策，见下节",
            "- 冷启动首句偏慢（8GB VM 硬件约束），长任务走派发+验收器，不走企微对话",
        ] + ([
            "- 执行中任务耗时：" + "、".join(f"`{t}` {s // 60} 分钟" for t, s in ages),
        ] if ages else []) + ([
            f"- 近 24h 有 {len(stalls)} 次疑似休眠 stall（wall-clock 拉长，未自动终止；见 events.jsonl）",
        ] if stalls else [])),
        "",
        "## 待决策",
        exceptions_text().replace("# 待董事长决策", "").strip() or "无",
        "",
    ]
    text = "\n".join(lines)
    out = P1 / "reports" / f"{today}.md"
    out.write_text(text, encoding="utf-8")
    print(text)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--daily", action="store_true")
    parser.add_argument("--exceptions", action="store_true")
    args = parser.parse_args()
    if args.exceptions:
        text = exceptions_text()
        if text:
            print(text)
        return 0
    return daily()


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""P1 chairman entry point: say one line, get a contract, enqueue it.

    scripts/new_task.py "分析 reminders.py 的重试行为并给出证据"
    scripts/new_task.py "..." --review        # hold in inbox for confirmation
    scripts/new_task.py approve T-2026-1212-0001
    scripts/new_task.py list

The goal text is stored verbatim. Acceptance criteria come from chairman-side
blueprints (contract_generator.py), never from the agent that will execute it.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
P1 = REPO / ".aiteam" / "p1"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract_generator import build  # noqa: E402

import yaml  # noqa: E402


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def emit_event(kind: str, **fields) -> None:
    record = {"at": utc_now(), "event": kind, **fields}
    with (P1 / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def item_path(state: str, task_id: str) -> Path:
    return P1 / state / f"{task_id}.json"


def duplicate_of(goal: str) -> list[str]:
    """Warn (do not block): the chairman may deliberately re-run a goal."""
    found = []
    for state in ("inbox", "queue", "running", "done", "failed"):
        for p in (P1 / state).glob("*.json"):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if d.get("goal") == goal:
                found.append(f"{d.get('task_id')}({state})")
    return found


def enqueue(goal: str, blueprint: str | None, review: bool) -> int:
    dup = duplicate_of(goal)
    contract = build(goal, blueprint)
    task_id = contract["task_id"]
    contract_path = REPO / ".aiteam" / "tasks" / task_id / "contract.yaml"
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    contract_path.write_text(yaml.safe_dump(contract, allow_unicode=True, sort_keys=False), encoding="utf-8")

    item = {
        "task_id": task_id,
        "goal": goal,
        "blueprint": contract["blueprint"],
        "slug": contract["slug"],
        "contract": str(contract_path.relative_to(REPO)),
        "created_at": utc_now(),
        "attempts": 0,
        "note": "",
    }
    state = "inbox" if review else "queue"
    dest = item_path(state, task_id)
    dest.write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    emit_event("queued" if not review else "awaiting_review", task_id=task_id, blueprint=contract["blueprint"], state=state, goal=goal)
    out = {
        "task_id": task_id,
        "state": state,
        "blueprint": contract["blueprint"],
        "goal": goal,
        "contract": str(contract_path.relative_to(REPO)),
        "checks": [c["id"] + ":" + c["type"] for c in contract["acceptance"]],
        "next": "approve it" if review else "dispatcher will pick it up within 60s",
    }
    if dup:
        out["duplicate_of"] = dup
        out["hint"] = "同一目标已存在；仍按董事长原话派发，如需取消请人工删除 queue/ 中该任务文件"
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def approve(task_id: str) -> int:
    src = item_path("inbox", task_id)
    if not src.is_file():
        print(f"not in inbox: {task_id}", file=sys.stderr)
        return 2
    dest = item_path("queue", task_id)
    src.rename(dest)
    emit_event("approved", task_id=task_id)
    print(json.dumps({"task_id": task_id, "state": "queue"}, ensure_ascii=False))
    return 0


def show_list() -> int:
    rows = []
    for state in ("inbox", "queue", "running", "done", "failed"):
        for p in sorted((P1 / state).glob("*.json")):
            d = json.loads(p.read_text(encoding="utf-8"))
            rows.append({"state": state, "task_id": d.get("task_id"), "goal": d.get("goal", "")[:60], "attempts": d.get("attempts", 0)})
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("goal", nargs="?")
    parser.add_argument("--blueprint", choices=["analysis", "docs", "code", "audit"])
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--approve", metavar="TASK_ID")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        return show_list()
    if args.approve:
        return approve(args.approve)
    if not args.goal:
        parser.error("provide a one-line goal, --approve TASK_ID, or --list")
    return enqueue(args.goal, args.blueprint, args.review)


if __name__ == "__main__":
    raise SystemExit(main())

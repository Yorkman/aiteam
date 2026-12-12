#!/usr/bin/env python3
"""P1 contract generator: chairman's one-line goal -> verifiable contract.yaml.

Design rule (governance): the acceptance criteria are decided by chairman-side
BLUEPRINTS, never by the executing agent and never free-formed by an LLM. The
generator only classifies the goal, picks a blueprint, and fills in deterministic
checks. This keeps the Acceptance Runner independent and the contract auditable.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
TASKS = REPO / ".aiteam" / "tasks"

FORBID = [
    "deploy_production",
    "send_external_message",
    "delete_data",
    "change_permissions",
    "rotate_credentials",
]

BLUEPRINTS: dict[str, dict] = {
    "analysis": {
        "paths": ["docs/**"],
        "acceptance": [
            {
                "id": "A1",
                "type": "file",
                "path": "docs/{slug}-analysis.md",
                "expect": "exists and sha256 recorded",
                "must_contain": ["# ", "## 结论", "## 证据", "## 风险"],
            },
            {
                "id": "A2",
                "type": "query",
                "command": "grep -n '## 证据' docs/{slug}-analysis.md",
                "expect": "## 证据",
                "timeout": 60,
            },
            {
                "id": "A3",
                "type": "test",
                "command": "git diff --quiet -- src tests",
                "expect": "exit_code=0",
                "timeout": 60,
            },
        ],
    },
    "docs": {
        "paths": ["docs/**"],
        "acceptance": [
            {
                "id": "A1",
                "type": "file",
                "path": "docs/{slug}.md",
                "expect": "exists and sha256 recorded",
                "must_contain": ["# "],
            },
            {
                "id": "A2",
                "type": "query",
                "command": "grep -n '{needle}' docs/{slug}.md",
                "expect": "{needle}",
                "timeout": 60,
            },
            {
                "id": "A3",
                "type": "test",
                "command": "git diff --quiet -- src tests",
                "expect": "exit_code=0",
                "timeout": 60,
            },
        ],
    },
    "code": {
        "paths": ["src/**", "tests/**", "docs/**"],
        "acceptance": [
            {
                "id": "A1",
                "type": "test",
                "command": "bash scripts/run_tests.sh",
                "expect": "exit_code=0",
                "timeout": 600,
            },
            {
                "id": "A2",
                "type": "query",
                "command": "grep -n '{needle}' src/aiteam_pilot/reminders.py",
                "expect": "{needle}",
                "timeout": 60,
            },
            {
                "id": "A3",
                "type": "test",
                "command": "git diff --quiet -- .aiteam",
                "expect": "exit_code=0",
                "timeout": 60,
            },
        ],
    },
    "audit": {
        "paths": ["docs/**"],
        "acceptance": [
            {
                "id": "A1",
                "type": "test",
                "command": "bash scripts/run_tests.sh",
                "expect": "exit_code=0",
                "timeout": 600,
            },
            {
                "id": "A2",
                "type": "query",
                "command": "./scripts/check_reminder_duplicates.py --fixture demo",
                "expect": "customer_id",
                "timeout": 60,
            },
            {
                "id": "A3",
                "type": "test",
                "command": "git diff --quiet -- src tests",
                "expect": "exit_code=0",
                "timeout": 60,
            },
        ],
    },
}

CLASSIFY = [
    ("code", re.compile(r"修复|实现|新增功能|改代码|加个|bug|幂等|重构")),
    ("audit", re.compile(r"审计|核对|对账|重复|盘点|核查")),
    ("analysis", re.compile(r"分析|调研|梳理|评估|为什么|看看|复盘|报告|结论")),
    ("docs", re.compile(r"写|文档|说明|手册|记录|整理")),
]

NEEDLE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_./-]{2,}")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def classify(goal: str) -> str:
    for name, pattern in CLASSIFY:
        if pattern.search(goal):
            return name
    return "analysis"


def next_task_id() -> tuple[str, str]:
    today = datetime.now().strftime("%Y-%m%d")
    prefix = f"T-{today}-"
    used = set()
    for p in TASKS.glob(f"{prefix}*"):
        if p.is_dir():
            used.add(p.name)
    for p in (REPO / ".aiteam" / "p1").rglob(f"{prefix}*"):
        used.add(p.name.split(".")[0])
    n = 1
    while f"{prefix}{n:04d}" in used:
        n += 1
    task_id = f"{prefix}{n:04d}"
    return task_id, f"p1-{n:04d}"


def pick_needle(goal: str, slug: str) -> str:
    candidates = [c for c in NEEDLE_RE.findall(goal) if c.lower() not in {"the", "and", "for"}]
    return candidates[0] if candidates else slug


def build(goal: str, blueprint_name: str | None = None) -> dict:
    blueprint = blueprint_name or classify(goal)
    if blueprint not in BLUEPRINTS:
        raise SystemExit(f"unknown blueprint: {blueprint}. choose from {sorted(BLUEPRINTS)}")
    task_id, slug = next_task_id()
    needle = pick_needle(goal, slug)
    spec = BLUEPRINTS[blueprint]
    acceptance = []
    for raw in spec["acceptance"]:
        item = dict(raw)
        for key, value in item.items():
            if isinstance(value, str):
                item[key] = value.replace("{slug}", slug).replace("{needle}", needle)
        if isinstance(item.get("must_contain"), list):
            item["must_contain"] = [s.replace("{slug}", slug).replace("{needle}", needle) for s in item["must_contain"]]
        acceptance.append(item)
    return {
        "task_id": task_id,
        "requester": "chairman",
        "owner": "amao",
        "goal_text": goal,
        "acceptance": acceptance,
        "constraints": {
            "forbid": FORBID,
            "scope": {"env": "local", "paths": spec["paths"]},
        },
        "budget": {
            "max_tokens": 250000,
            "max_cost_usd": 4,
            "max_wallclock_min": 90,
            "max_rework": 2,
        },
        "gates": [{"id": "G1", "action": "push_test_branch", "mode": "allow_with_evidence"}],
        "status": "NEW",
        "generated_by": "contract-generator v0.1",
        "blueprint": blueprint,
        "slug": slug,
        "generated_at": utc_now(),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--goal", required=True, help="chairman's one-line goal, verbatim")
    parser.add_argument("--blueprint", choices=sorted(BLUEPRINTS))
    parser.add_argument("--dry-run", action="store_true", help="print contract, write nothing")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    contract = build(args.goal, args.blueprint)
    text = yaml.safe_dump(contract, allow_unicode=True, sort_keys=False)
    if args.dry_run:
        print(text)
        return 0

    out = Path(args.out) if args.out else TASKS / contract["task_id"] / "contract.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(json.dumps({
        "task_id": contract["task_id"],
        "blueprint": contract["blueprint"],
        "slug": contract["slug"],
        "contract": str(out),
        "checks": [c["id"] + ":" + c["type"] for c in contract["acceptance"]],
        "scope": contract["constraints"]["scope"]["paths"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

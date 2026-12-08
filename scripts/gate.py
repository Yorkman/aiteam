#!/usr/bin/env python3
"""Minimal P0 gate: decide, record, and never dispatch or rerun work."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", required=True)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--approval", default=None)
    parser.add_argument("--content-hash", default=None)
    args = parser.parse_args()

    contract_path = Path(args.contract).resolve()
    task_dir = contract_path.parent
    policy = yaml.safe_load((Path(__file__).resolve().parents[1] / ".aiteam" / "policies" / "deny.yaml").read_text(encoding="utf-8"))
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))

    action = args.action
    denied = action in set(policy.get("deny", []))
    allowed_with_evidence = action in set(policy.get("allow_with_evidence", []))
    decision = "DENY" if denied else ("ALLOW" if allowed_with_evidence else "DENY")

    approval_ok = False
    if args.approval:
        approval_path = Path(args.approval).resolve()
        if approval_path.is_file():
            approval = yaml.safe_load(approval_path.read_text(encoding="utf-8"))
            approval_ok = bool(approval.get("approved")) and approval.get("content_hash") == args.content_hash
    if decision == "ALLOW" and action == "push_test_branch":
        decision = "ALLOW" if approval_ok or not args.content_hash else "DENY"

    record = {
        "at": now(),
        "action": action,
        "task_id": contract.get("task_id"),
        "decision": decision,
        "reason": "deny_list" if denied else ("allow_with_evidence" if decision == "ALLOW" else "not_allowed_or_missing_approval"),
        "content_hash": args.content_hash,
        "approval_ok": approval_ok,
    }
    with (task_dir / "gate.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(record, ensure_ascii=False))
    return 0 if decision == "ALLOW" else 2


if __name__ == "__main__":
    sys.exit(main())

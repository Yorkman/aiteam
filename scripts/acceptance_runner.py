#!/usr/bin/env python3
"""Independent acceptance runner for the AI Team P0 pilot.

This process deliberately has no access to the executing agent's conversation.
It reads a task contract, executes deterministic checks in the repository, and
writes verification.json plus a status file. It never accepts agent narration
as proof.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

RUNNER_VERSION = "0.1.0"
MAX_CAPTURE = 20000


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run_command(command: str, cwd: Path, timeout: int) -> dict[str, Any]:
    started = time.time()
    try:
        proc = subprocess.run(
            command,
            cwd=str(cwd),
            shell=True,
            text=True,
            capture_output=True,
            timeout=timeout,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        return {
            "command": command,
            "exit_code": proc.returncode,
            "stdout": proc.stdout[-MAX_CAPTURE:],
            "stderr": proc.stderr[-MAX_CAPTURE:],
            "duration_seconds": round(time.time() - started, 3),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "command": command,
            "exit_code": None,
            "stdout": (exc.stdout or "")[-MAX_CAPTURE:] if isinstance(exc.stdout, str) else "",
            "stderr": (exc.stderr or "")[-MAX_CAPTURE:] if isinstance(exc.stderr, str) else "",
            "timeout": True,
            "duration_seconds": round(time.time() - started, 3),
        }


def check_test(spec: dict[str, Any], repo: Path) -> dict[str, Any]:
    result = run_command(str(spec["command"]), repo, int(spec.get("timeout", 600)))
    expect = str(spec.get("expect", "exit_code=0"))
    ok = result["exit_code"] == 0
    if expect.startswith("exit_code="):
        try:
            ok = result["exit_code"] == int(expect.split("=", 1)[1])
        except ValueError:
            ok = False
    if "stdout_contains" in spec:
        ok = ok and str(spec["stdout_contains"]) in result["stdout"]
    return {
        "id": spec["id"],
        "type": "test",
        "verdict": "PASS" if ok else "FAIL",
        "reason": None if ok else f"expected {expect}, got exit_code={result['exit_code']}",
        "evidence": result,
    }


def check_query(spec: dict[str, Any], repo: Path) -> dict[str, Any]:
    result = run_command(str(spec["command"]), repo, int(spec.get("timeout", 600)))
    expect = str(spec.get("expect", "")).strip()
    output = result["stdout"] + "\n" + result["stderr"]
    ok = result["exit_code"] == 0 and (not expect or expect in output)
    return {
        "id": spec["id"],
        "type": "query",
        "verdict": "PASS" if ok else "FAIL",
        "reason": None if ok else f"expected output containing {expect!r}",
        "evidence": result,
    }


def check_file(spec: dict[str, Any], repo: Path) -> dict[str, Any]:
    rel = str(spec["path"])
    path = (repo / rel).resolve()
    repo_resolved = repo.resolve()
    if repo_resolved not in path.parents and path != repo_resolved:
        return {
            "id": spec["id"],
            "type": "file",
            "verdict": "FAIL",
            "reason": "path escapes repository",
            "evidence": {"path": rel},
        }
    if not path.is_file():
        return {
            "id": spec["id"],
            "type": "file",
            "verdict": "FAIL",
            "reason": f"required file missing: {rel}",
            "evidence": {"path": rel},
        }
    text = path.read_text(encoding="utf-8", errors="replace")
    missing = [needle for needle in spec.get("must_contain", []) if str(needle) not in text]
    if missing:
        return {
            "id": spec["id"],
            "type": "file",
            "verdict": "FAIL",
            "reason": f"missing required text: {missing}",
            "evidence": {"path": rel},
        }
    return {
        "id": spec["id"],
        "type": "file",
        "verdict": "PASS",
        "reason": None,
        "evidence": {
            "path": rel,
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
        },
    }


def evaluate(spec: dict[str, Any], repo: Path) -> dict[str, Any]:
    kind = spec.get("type")
    if kind == "test":
        return check_test(spec, repo)
    if kind == "query":
        return check_query(spec, repo)
    if kind == "file":
        return check_file(spec, repo)
    return {
        "id": spec.get("id", "?"),
        "type": kind,
        "verdict": "UNVERIFIED",
        "reason": f"unsupported check type: {kind}",
        "evidence": {},
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract", required=True)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--commit", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    contract_path = Path(args.contract).resolve()
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    task_id = str(contract["task_id"])
    task_dir = contract_path.parent
    verification_path = Path(args.out) if args.out else task_dir / "verification.json"

    started_at = utc_now()
    checks = [evaluate(spec, repo) for spec in contract.get("acceptance", [])]
    passed = sum(1 for c in checks if c["verdict"] == "PASS")
    failed = sum(1 for c in checks if c["verdict"] == "FAIL")
    unverified = sum(1 for c in checks if c["verdict"] == "UNVERIFIED")
    deliverable = failed == 0 and unverified == 0 and len(checks) > 0

    verification = {
        "task_id": task_id,
        "commit_sha": args.commit,
        "runner_version": RUNNER_VERSION,
        "started_at": started_at,
        "finished_at": utc_now(),
        "summary": {
            "PASS": passed,
            "FAIL": failed,
            "UNVERIFIED": unverified,
            "deliverable": deliverable,
        },
        "checks": checks,
    }
    verification_path.write_text(
        json.dumps(verification, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    status = "VERIFIED" if deliverable else ("UNVERIFIED" if unverified else "REWORK")
    (task_dir / "status").write_text(status + "\n", encoding="utf-8")
    with (task_dir / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": utc_now(), "event": "acceptance", "status": status, "summary": verification["summary"]}, ensure_ascii=False) + "\n")

    print(json.dumps({"task_id": task_id, "status": status, "summary": verification["summary"]}, ensure_ascii=False))
    return 0 if deliverable else 1


if __name__ == "__main__":
    sys.exit(main())

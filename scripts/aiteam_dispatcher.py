#!/usr/bin/env python3
"""P1 resident dispatcher (the "AI CEO" duty layer).

One invocation processes at most one queued task, end to end:

    queue -> running -> dispatch_task.py (Amao) -> run_acceptance.sh (independent)
    -> done (VERIFIED) | queue (bounded rework) | failed (escalate)

It never judges by agent narration: the Acceptance Runner's verification.json
is the only source of truth. It never sends external messages (Gate denies
send_external_message); escalation is a file the chairman reads.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
P1 = REPO / ".aiteam" / "p1"
PY = REPO / ".venv" / "bin" / "python"
ENV = {**os.environ, "PATH": str(Path.home() / ".local" / "bin") + ":" + os.environ.get("PATH", ""), "PYTHONUNBUFFERED": "1"}

DISPATCH_TIMEOUT = 2100
ACCEPT_TIMEOUT = 900
# Observability only (not a kill switch): on an 8 GiB Intel Mac, sleep/wake can
# stretch a 44 s agent call into an 8.6 h wall-clock gap with no visible signal.
# 0004 attempt=2 exposed this. Report it, never auto-terminate a run: 0005 took
# 2h17m wall clock and still VERIFIED, so a timeout-based kill would be wrong.
STALL_WARN_SECONDS = 3600


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def emit(kind: str, **fields) -> None:
    with (P1 / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": utc_now(), "event": kind, **fields}, ensure_ascii=False) + "\n")


def log(msg: str) -> None:
    with (P1 / "dispatcher.log").open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


def write_state(**fields) -> None:
    (P1 / "state.json").write_text(json.dumps({"at": utc_now(), **fields}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def path(state: str, task_id: str) -> Path:
    return P1 / state / f"{task_id}.json"


def run(cmd: list[str], timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=str(REPO), env=ENV, text=True, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr)[-4000:]
    except subprocess.TimeoutExpired:
        return 124, f"TIMEOUT after {timeout}s: {' '.join(cmd)}"


def pending() -> Path | None:
    files = sorted((P1 / "queue").glob("*.json"), key=lambda p: p.stat().st_mtime)
    return files[0] if files else None


def verification(task_id: str) -> dict:
    p = REPO / ".aiteam" / "tasks" / task_id / "verification.json"
    if not p.is_file():
        return {"summary": {"PASS": 0, "FAIL": 0, "UNVERIFIED": 0, "deliverable": False}}
    return json.loads(p.read_text(encoding="utf-8"))


def p2_config() -> dict:
    import yaml
    p = REPO / ".aiteam" / "p2" / "config.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else {}


def role_plan(task_id: str, item: dict) -> str:
    """P2 planner role. Any failure degrades to the proven P1 single-agent path."""
    try:
        cfg = p2_config().get("roles", {})
        if not cfg.get("enabled", False):
            return ""
        sys.path.insert(0, str(REPO / "scripts"))
        from role_chain import plan
        return plan(task_id, item.get("goal", ""), item.get("blueprint", ""))
    except Exception as exc:
        if p2_config().get("roles", {}).get("fallback_to_p1", True):
            emit("role_degraded", task_id=task_id, role="planner", detail=str(exc)[:300])
            log(f"ROLE_DEGRADED {task_id} planner -> P1 path: {str(exc)[:200]}")
            return ""
        raise


def role_finalize(task_id: str, summary: dict) -> None:
    try:
        if not p2_config().get("roles", {}).get("enabled", False):
            return
        sys.path.insert(0, str(REPO / "scripts"))
        from role_chain import finalize
        finalize(task_id, summary)
        emit("role_chain_complete", task_id=task_id)
    except Exception as exc:
        emit("role_degraded", task_id=task_id, role="finalize", detail=str(exc)[:300])
        log(f"ROLE_DEGRADED {task_id} finalize: {str(exc)[:200]}")


def bridge_poll() -> None:
    try:
        if not p2_config().get("bridge", {}).get("poll_from_dispatcher", False):
            return
        sys.path.insert(0, str(REPO / "scripts"))
        from wecom_bridge import poll
        poll()
    except Exception as exc:
        log(f"BRIDGE_POLL_ERROR {str(exc)[:200]}")


def receipt_poll() -> None:
    """P2: stage one short WeCom completion receipt per settled task."""
    try:
        if not p2_config().get("receipt", {}).get("poll_from_dispatcher", False):
            return
        sys.path.insert(0, str(REPO / "scripts"))
        from wecom_receipt import poll
        poll()
    except Exception as exc:
        log(f"RECEIPT_POLL_ERROR {str(exc)[:200]}")


def process(item_path_in: Path) -> int:
    item = json.loads(item_path_in.read_text(encoding="utf-8"))
    task_id = item["task_id"]
    attempts = int(item.get("attempts", 0))
    running = path("running", task_id)
    try:
        item_path_in.rename(running)
    except OSError:
        return 0

    item["dispatched_at"] = utc_now()
    running.write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"DISPATCH {task_id} attempt={attempts + 1} blueprint={item.get('blueprint')}")
    emit("dispatched", task_id=task_id, attempt=attempts + 1, blueprint=item.get("blueprint"), dispatched_at=item["dispatched_at"])

    cmd = [str(PY), "scripts/dispatch_task.py", "--task", task_id, "--model", "deepseek-v4-pro"]
    note = item.get("note", "")
    plan_text = role_plan(task_id, item)
    if plan_text:
        note = (note + "\n\n## 规划师（P2 角色）任务分解\n" + plan_text).strip()
    if note:
        cmd += ["--note", note[:4000]]
    rc, out = run(cmd, DISPATCH_TIMEOUT)
    wall = int((datetime.now(timezone.utc) - datetime.fromisoformat(item["dispatched_at"]).astimezone(timezone.utc)).total_seconds())
    emit("agent_returned", task_id=task_id, exit_code=rc, wall_seconds=wall, output_tail=out[-600:])
    if rc != 0:
        # A 504/timeout only means the HTTP connection died, NOT that the task
        # failed. Never escalate on transport status: settle by independent
        # acceptance evidence, then use the bounded rework path.
        emit("transport_error", task_id=task_id, detail=out[-400:])
        log(f"TRANSPORT_ERROR {task_id}: {out[-300:]} -> verify independently")

    rc2, out2 = run(["bash", "scripts/run_acceptance.sh", task_id], ACCEPT_TIMEOUT)
    v = verification(task_id)
    summary = v.get("summary", {})
    emit("acceptance", task_id=task_id, runner_rc=rc2, **{k: summary.get(k) for k in ("PASS", "FAIL", "UNVERIFIED", "deliverable")})
    log(f"ACCEPT {task_id} {summary}")

    if summary.get("deliverable") and summary.get("FAIL") == 0 and summary.get("UNVERIFIED") == 0:
        item["finished_at"] = utc_now()
        item["result"] = {"verdict": "VERIFIED", "summary": summary}
        path("done", task_id).write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        running.unlink(missing_ok=True)
        emit("verified", task_id=task_id, summary=summary)
        role_finalize(task_id, summary)
        log(f"DONE {task_id} VERIFIED")
        write_state(last_task=task_id, last_result="VERIFIED", healthy=True)
        return 0

    max_rework = 2
    cpath = REPO / ".aiteam" / "tasks" / task_id / "contract.yaml"
    if cpath.is_file():
        import yaml
        max_rework = int((yaml.safe_load(cpath.read_text(encoding="utf-8")).get("budget") or {}).get("max_rework", 2))
    failed_checks = [c["id"] for c in v.get("checks", []) if c.get("verdict") != "PASS"]
    note = f"上一轮独立验收未通过：{failed_checks}。请按合同修根因后重新自检，不要改断言/合同/验收器。"
    if attempts + 1 < max_rework:
        item["attempts"] = attempts + 1
        item["note"] = note
        path("queue", task_id).write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        running.unlink(missing_ok=True)
        emit("rework", task_id=task_id, attempt=attempts + 1, failed_checks=failed_checks)
        log(f"REWORK {task_id} -> queue")
        write_state(last_task=task_id, last_result="REWORK", healthy=True)
        return 0
    reason = f"acceptance failed after {attempts + 1} attempt(s): {failed_checks}"
    if rc != 0:
        reason += f"; last transport error: {out[-200:]}"
    return finish_failure(task_id, running, item, reason)


def finish_failure(task_id: str, running: Path, item: dict, reason: str) -> int:
    item["finished_at"] = utc_now()
    item["result"] = {"verdict": "ESCALATED", "reason": reason}
    path("failed", task_id).write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    running.unlink(missing_ok=True)
    emit("escalated", task_id=task_id, reason=reason)
    log(f"ESCALATE {task_id}: {reason[:300]}")
    write_state(last_task=task_id, last_result="ESCALATED", healthy=True)
    return 0


def check_stall() -> None:
    """Emit one stall_suspected event per stuck running item; observe only."""
    seen = set()
    ev = P1 / "events.jsonl"
    if ev.is_file():
        for line in ev.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                if r.get("event") == "stall_suspected":
                    seen.add((r.get("task_id"), r.get("dispatched_at")))
            except Exception:
                continue
    now = datetime.now(timezone.utc)
    for p in sorted((P1 / "running").glob("*.json")):
        try:
            item = json.loads(p.read_text(encoding="utf-8"))
            at = item.get("dispatched_at")
            if not at:
                continue
            wall = (now - datetime.fromisoformat(at).astimezone(timezone.utc)).total_seconds()
            if wall > STALL_WARN_SECONDS and (item.get("task_id"), at) not in seen:
                emit("stall_suspected", task_id=item.get("task_id"), dispatched_at=at,
                     wall_seconds=int(wall), note="wall-clock stall, likely sleep/wake; not auto-terminated")
                log(f"STALL_SUSPECTED {item.get('task_id')} wall={int(wall)}s")
        except Exception:
            continue


def active_sandboxes() -> list[str]:
    """A live AIO sandbox means a live DeerFlow run (usually the WeCom chat).

    On this 4-core / 8 GiB host two concurrent sandboxes saturate the CPU, the
    chat run stalls past WeCom's 10-minute stream window and its reply is
    rejected (errcode 846608: stream message update expired). Defer queued
    tasks instead of competing with the chairman. If docker cannot answer in
    time, be conservative and defer as well.
    """
    try:
        out = subprocess.run(
            ["docker", "ps", "--filter", "name=deer-flow-sandbox-", "--format", "{{.Names}}"],
            capture_output=True, text=True, timeout=15,
        )
        if out.returncode != 0:
            return ["unknown"]
        return [x for x in out.stdout.splitlines() if x.strip()]
    except Exception:
        return ["unknown"]


def status() -> int:
    state = json.loads((P1 / "state.json").read_text(encoding="utf-8")) if (P1 / "state.json").is_file() else {}
    counts = {s: len(list((P1 / s).glob("*.json"))) for s in ("inbox", "queue", "running", "done", "failed")}
    print(json.dumps({"state": state, "counts": counts}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="process at most one queued task")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    for s in ("inbox", "queue", "running", "done", "failed", "reports"):
        (P1 / s).mkdir(parents=True, exist_ok=True)
    if args.status:
        return status()

    lock = (P1 / "dispatcher.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("SKIP another dispatcher holds the lock")
        return 0
    try:
        bridge_poll()   # P2: WeCom explicit-trigger -> queue (read-only, no new LaunchAgent)
        receipt_poll()  # P2: settled task -> short programmatic WeCom receipt
        check_stall()   # P2: wall-clock observability for sleep/wake-stretched runs
        p = pending()
        if p is not None:
            busy = active_sandboxes()
            if busy:
                emit("dispatch_deferred", reason="active_sandbox", sandboxes=busy,
                     task_id=json.loads(p.read_text(encoding="utf-8")).get("task_id"))
                log(f"DEFER dispatch: live sandbox {busy}, chairman chat has priority")
                p = None
        rc = 0 if p is None else process(p)
        if p is None:
            write_state(healthy=True, idle=True)
        subprocess.run([str(PY), "scripts/morning_report.py", "--daily"], cwd=str(REPO), env=ENV, capture_output=True, timeout=60)
        return rc
    except Exception as exc:
        emit("dispatcher_error", error=f"{type(exc).__name__}: {exc}")
        log(f"ERROR {type(exc).__name__}: {exc}")
        write_state(healthy=False, error=str(exc))
        return 1
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())

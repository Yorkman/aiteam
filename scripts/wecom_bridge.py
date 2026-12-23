#!/usr/bin/env python3
"""P2 chairman-side WeCom -> task queue bridge (read-only, no platform changes).

The DeerFlow gateway persists channel conversations in its SQLite checkpoints.
This bridge reads the WeCom conversation thread READ-ONLY, extracts human
messages, and turns ONLY explicitly-triggered ones into P1 contracts:

    派单：分析 XXX 并给出证据      -> new_task.py "分析 XXX 并给出证据"
    #任务 写一份 XXX 说明          -> new_task.py "写一份 XXX 说明"

Normal WeCom chat is untouched (still answered by Amao). Nothing is ever sent to
WeCom (Gate denies send_external_message). Polled every 60 s from the already
enabled P1 dispatcher LaunchAgent, so NO new LaunchAgent is required.

Usage:
    wecom_bridge.py --dry                 # show decoded inbound texts, no side effect
    wecom_bridge.py --selftest "派单：..."  # exercise the queue side directly
    (poll() is called by aiteam_dispatcher.py)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
P2 = REPO / ".aiteam" / "p2"
P1 = REPO / ".aiteam" / "p1"
PY = REPO / ".venv" / "bin" / "python"
ENV_PATH = str(Path.home() / ".local" / "bin") + ":" + __import__("os").environ.get("PATH", "")

import msgpack  # noqa: E402
import yaml  # noqa: E402

CURSOR = P2 / "bridge_cursor.json"
EVENTS = P2 / "bridge_events.jsonl"

READER = r'''
import sqlite3, base64
c = sqlite3.connect("file:/app/backend/.deer-flow/data/deerflow.db?mode=ro", uri=True)
r = c.execute("select thread_id from channel_conversations where provider='wecom' order by updated_at desc limit 1").fetchone()
if not r:
    print("NO_CONVERSATION"); raise SystemExit(0)
ck = c.execute("select checkpoint_id, checkpoint from checkpoints where thread_id=? order by rowid desc limit 1", (r[0],)).fetchone()
if not ck:
    print("NO_CHECKPOINT"); raise SystemExit(0)
print("CHECKPOINT " + ck[0])
print(base64.b64encode(ck[1]).decode())
'''


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def config() -> dict:
    p = P2 / "config.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else {}


def emit(kind: str, **fields) -> None:
    P2.mkdir(parents=True, exist_ok=True)
    with EVENTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": utc_now(), "event": kind, **fields}, ensure_ascii=False) + "\n")


def cursor() -> dict:
    if CURSOR.is_file():
        return json.loads(CURSOR.read_text(encoding="utf-8"))
    return {"seen": [], "initialized_at": utc_now()}


def save_cursor(c: dict) -> None:
    c["seen"] = c["seen"][-1000:]
    c["updated_at"] = utc_now()
    CURSOR.write_text(json.dumps(c, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def human_messages() -> list[dict]:
    """Decode the latest checkpoint of the WeCom thread; return human texts."""
    cfg = config().get("bridge", {})
    container = cfg.get("docker_container", "deer-flow-gateway")
    proc = subprocess.run(
        ["docker", "exec", container, "python3", "-c", READER],
        capture_output=True, text=True, timeout=60,
        env={**__import__("os").environ, "PATH": ENV_PATH},
    )
    if proc.returncode != 0:
        raise RuntimeError(f"docker exec failed: {proc.stderr.strip()[:300]}")
    lines = proc.stdout.strip().splitlines()
    if not lines or not lines[0].startswith("CHECKPOINT "):
        raise RuntimeError("no checkpoint returned")
    ckpt_id = lines[0].split(" ", 1)[1]
    blob = base64.b64decode("".join(lines[1:]))
    d = msgpack.unpackb(blob, raw=False)
    out = []
    for i, x in enumerate(d.get("channel_values", {}).get("messages", [])):
        if not (isinstance(x, msgpack.ExtType) and x.code == 5):
            continue
        try:
            t = msgpack.unpackb(x.data, raw=False)
        except Exception:
            continue
        if not isinstance(t, (list, tuple)) or len(t) < 3 or "Human" not in str(t[1]):
            continue
        content = t[2].get("content") if isinstance(t[2], dict) else None
        if isinstance(content, list):  # multimodal content blocks
            content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        text = str(content or "").strip()
        if not text:
            continue
        fp = hashlib.sha256(f"{i}:{text}".encode()).hexdigest()[:24]
        out.append({"fp": fp, "index": i, "text": text, "checkpoint": ckpt_id})
    return out


def trigger_goal(text: str) -> str | None:
    for prefix in config().get("bridge", {}).get("trigger_prefixes", ["派单："]):
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return None


def inflight_goal(goal: str) -> list[str]:
    """IM re-sends are common while the bot shows 'Working on it...'.

    Skip a duplicate trigger only while the same goal is NOT yet settled
    (inbox/queue/running). A settled goal can be deliberately re-issued; the
    chairman's word is never silently blocked.
    """
    found = []
    for state in ("inbox", "queue", "running"):
        for p in (P1 / state).glob("*.json"):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if d.get("goal") == goal:
                found.append(f"{d.get('task_id')}({state})")
    return found


def recent_verified(goal: str, minutes: int = 30) -> list[str]:
    """Catch a *late echo*: WeCom checkpoints can lag ~18 min behind an inbound.

    A chairman re-send that was typed while the bot showed 'Working on it...'
    can land in the checkpoint after the original goal is already done. Skip it
    only inside a short window; outside the window the same goal can be issued
    again (chairman's word is never permanently blocked).
    """
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    found = []
    for p in (P1 / "done").glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("goal") != goal or not d.get("finished_at"):
                continue
            if datetime.fromisoformat(d["finished_at"]).astimezone(timezone.utc) >= cutoff:
                found.append(f"{d.get('task_id')}(verified)")
        except Exception:
            continue
    return found


def historical_verified(goal: str) -> list[str]:
    """A gateway restart can re-emit an old checkpoint under a new id, so every
    message gets a fresh fingerprint and `seen` no longer recognises it. Without
    this guard a days-old trigger is replayed as a brand new task (2026-12-23:
    two 12/17-12/18 goals were re-queued 6 days later). Only the bridge is
    guarded; an explicit re-issue via `aiteam-task` bypasses it entirely.
    """
    found = []
    for p in (P1 / "done").glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("goal") == goal and (d.get("result") or {}).get("verdict") == "VERIFIED":
                found.append(str(d.get("task_id")))
        except Exception:
            continue
    return found


def handle(msg: dict) -> str | None:
    goal = trigger_goal(msg["text"])
    if not goal:
        return None
    inflight = inflight_goal(goal)
    recent = recent_verified(goal)
    historical = (historical_verified(goal)
                  if config().get("bridge", {}).get("skip_historical_duplicates", True) else [])
    if inflight or recent or historical:
        emit("bridge_duplicate_skipped", goal=goal, inflight=inflight,
             recent_verified=recent, historical_verified=historical,
             checkpoint=msg["checkpoint"])
        return None
    proc = subprocess.run(
        [str(PY), "scripts/new_task.py", goal],
        cwd=str(REPO), capture_output=True, text=True, timeout=120,
        env={**__import__("os").environ, "PATH": ENV_PATH},
    )
    if proc.returncode != 0:
        raise RuntimeError(f"new_task failed: {proc.stderr.strip()[:300]}")
    task_id = json.loads(proc.stdout)["task_id"]
    emit("bridge_queued", task_id=task_id, goal=goal, source="wecom", checkpoint=msg["checkpoint"])
    return task_id


def poll(dry: bool = False) -> int:
    cfg = config().get("bridge", {})
    if not cfg.get("enabled", False):
        return 0
    try:
        msgs = human_messages()
    except Exception as exc:
        emit("bridge_error", detail=str(exc)[:300])
        return 0
    c = cursor()
    seen = set(c["seen"])
    first = not c.get("initialized_from_checkpoint")
    for m in msgs:
        if dry:
            print(f"[{m['index']:>3}] {'*' if m['fp'] not in seen else ' '} {m['text'][:120]}")
            continue
        if m["fp"] in seen:
            continue
        # On the very first poll, baseline existing chat; never replay history.
        if not first:
            try:
                tid = handle(m)
                if tid:
                    emit("bridge_trigger_seen", task_id=tid, goal=m["text"][:120])
            except Exception as exc:
                emit("bridge_handle_error", fp=m["fp"], detail=str(exc)[:300])
        seen.add(m["fp"])
    if not dry:
        c["seen"] = sorted(seen)
        c["initialized_from_checkpoint"] = True
        save_cursor(c)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry", action="store_true")
    parser.add_argument("--selftest", metavar="TEXT")
    args = parser.parse_args()
    if args.dry:
        return poll(dry=True)
    if args.selftest:
        tid = handle({"text": args.selftest, "checkpoint": "selftest", "index": -1, "fp": "selftest"})
        print(json.dumps({"task_id": tid, "source": "selftest"}, ensure_ascii=False))
        return 0 if tid else 2
    return poll()


if __name__ == "__main__":
    raise SystemExit(main())

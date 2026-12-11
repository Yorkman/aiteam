#!/usr/bin/env python3
"""Chairman-side health watchdog for the WeCom channel.

Why this exists
---------------
The aibot SDK used by DeerFlow defaults to ``max_reconnect_attempts=10``
(~5 minutes of exponential backoff) and then gives up permanently, while
``GET /api/channels/`` still reports ``wecom.running=true``. On a Mac that
sleeps, that leaves a false-positive "healthy" channel that silently drops
every inbound message.

``backend/app/channels/wecom.py`` is patched with ``max_reconnect_attempts=-1``
so the SDK retries forever. This watchdog is the second line of defence: it
looks for the fatal give-up marker and for the absence of any real WS liveness
event, then heals the channel via ``POST /api/channels/wecom/restart``.

Usage
-----
    python3 scripts/wecom_watchdog.py check            # JSON health report
    python3 scripts/wecom_watchdog.py check --heal    # auto-heal if unhealthy

Designed to be idempotent and cheap enough for a 5-minute LaunchAgent/cron.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deerflow_api import Client  # noqa: E402

GATEWAY_CONTAINER = "deer-flow-gateway"
FATAL_MARKERS = (
    "Max reconnect attempts exceeded",
    "Max reconnect attempts reached",
    "giving up",
)
LIVENESS_MARKERS = (
    "Authentication successful",
    "WebSocket connection established",
    "received inbound",
)
LOGFILE = "/tmp/aiteam-wecom-watchdog.log"


def _log(line: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"{stamp} {line}"
    print(entry)
    try:
        with open(LOGFILE, "a", encoding="utf-8") as fh:
            fh.write(entry + "\n")
    except OSError:
        pass


def _docker_logs(since: str) -> str:
    env = dict(os.environ)
    env["PATH"] = os.path.expanduser("~/.local/bin") + ":" + env.get("PATH", "")
    try:
        proc = subprocess.run(
            ["docker", "logs", "--since", since, GATEWAY_CONTAINER],
            capture_output=True, text=True, errors="replace", env=env, timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _log(f"WARN cannot read gateway logs: {exc}")
        return ""
    return (proc.stdout or "") + (proc.stderr or "")


def _channel_state() -> tuple[int, dict]:
    client = Client()
    client.ensure_admin()
    status, data = client.request("GET", "/api/channels/", timeout=30)
    return status, data if isinstance(data, dict) else {}


def check() -> dict:
    status, data = _channel_state()
    wecom = data.get("channels", {}).get("wecom", {}) if isinstance(data, dict) else {}
    recent = _docker_logs("60m")
    long = _docker_logs("6h")
    fatal = [m for m in FATAL_MARKERS if m in recent]
    liveness = [m for m in LIVENESS_MARKERS if m in long]
    reasons = []
    if status != 200:
        reasons.append(f"channels_api_http_{status}")
    if not wecom.get("enabled"):
        reasons.append("wecom_disabled")
    if not wecom.get("running"):
        reasons.append("wecom_not_running")
    if fatal:
        reasons.append("reconnect_gave_up:" + ",".join(fatal))
    if not liveness:
        reasons.append("no_ws_liveness_in_6h")
    return {
        "healthy": not reasons,
        "reasons": reasons,
        "service_running": data.get("service_running"),
        "wecom": wecom,
        "fatal_markers": fatal,
        "liveness_markers": liveness,
    }


def heal() -> bool:
    client = Client()
    client.ensure_admin()
    status, data = client.request("POST", "/api/channels/wecom/restart", {}, timeout=60)
    ok = status == 200 and isinstance(data, dict) and data.get("success") is True
    _log(f"HEAL restart_channel status={status} ok={ok} response={str(data)[:200]}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="WeCom channel watchdog")
    parser.add_argument("action", choices=("check", "heal"), nargs="?", default="check")
    parser.add_argument("--heal", action="store_true", help="auto-heal when unhealthy")
    args = parser.parse_args()

    report = check()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["healthy"]:
        _log("CHECK healthy")
        return 0
    _log("CHECK unhealthy " + ",".join(report["reasons"]))
    if args.action == "heal" or args.heal:
        if not heal():
            _log("HEAL failed")
            return 2
        # Verify the heal actually restored the WS transport.
        after = _docker_logs("2m")
        ok = "Authentication successful" in after or "WeCom channel started" in after
        _log(f"HEAL verified_ws_restart={ok}")
        return 0 if ok else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

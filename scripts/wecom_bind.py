#!/usr/bin/env python3
"""Chairman-side helper for the WeCom smart-bot binding flow.

Usage:
  python3 scripts/wecom_bind.py new               # issue a fresh 10-minute bind code
  python3 scripts/wecom_bind.py status           # channel + connection snapshot
  python3 scripts/wecom_bind.py wait <attempt>   # poll until bound (or timeout)
"""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deerflow_api import Client  # noqa: E402


def _client():
    c = Client()
    c.ensure_admin()
    return c


def cmd_new(_args):
    c = _client()
    status, data = c.request("POST", "/api/channels/wecom/connect", {}, timeout=30)
    if status != 200:
        print("FAILED", status, data)
        return 1
    expires = datetime.now() + timedelta(seconds=int(data.get("expires_in", 600)))
    print("BIND_CODE:", data["code"])
    print("ATTEMPT_ID:", data["attempt_id"])
    print("EXPIRES_LOCAL:", expires.strftime("%Y-%m-%d %H:%M:%S"))
    print("COMMAND:", data["instruction"])
    return 0


def cmd_status(_args):
    c = _client()
    status, data = c.request("GET", "/api/channels/", timeout=30)
    ch = data.get("channels", {}).get("wecom", {})
    print("SERVICE_RUNNING:", data.get("service_running"))
    print("WECOM:", json.dumps(ch, ensure_ascii=False))

    status, data = c.request("GET", "/api/channels/providers", timeout=30)
    for p in data.get("providers", []):
        if p.get("provider") == "wecom":
            print("PROVIDER_STATUS:", p.get("connection_status"), "configured:", p.get("configured"))

    status, data = c.request("GET", "/api/channels/connections", timeout=30)
    conns = data.get("connections", [])
    print("BOUND_CONNECTIONS:", len(conns))
    for x in conns:
        print("  ", json.dumps(x, ensure_ascii=False)[:400])
    return 0


def cmd_wait(args):
    c = _client()
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        status, data = c.request(
            "GET", "/api/channels/wecom/connect/" + args.attempt_id, timeout=30
        )
        cid = data.get("connection_id") if isinstance(data, dict) else None
        if cid:
            print("BOUND:", cid)
            return 0
        time.sleep(5)
    print("NOT_BOUND_WITHIN_TIMEOUT")
    return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("new", help="issue a fresh bind code").set_defaults(func=cmd_new)
    sub.add_parser("status", help="show channel and binding state").set_defaults(func=cmd_status)
    p = sub.add_parser("wait", help="wait for a bind attempt to complete")
    p.add_argument("attempt_id")
    p.add_argument("--timeout", type=int, default=600)
    p.set_defaults(func=cmd_wait)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Small stdlib client for the local DeerFlow Gateway.

Credentials are read from macOS Keychain and never printed.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "http://localhost:2026"


def keychain(service: str) -> str:
    return subprocess.check_output(["security", "find-generic-password", "-s", service, "-w"], text=True).strip()


class Client:
    def __init__(self, base: str = BASE) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def csrf(self) -> str | None:
        for cookie in self.jar:
            if cookie.name == "csrf_token":
                return cookie.value
        return None

    def request(self, method: str, path: str, body: dict | None = None, timeout: int = 600) -> tuple[int, dict | str]:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        csrf = self.csrf()
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return resp.status, json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = raw
            return exc.code, parsed

    def ensure_admin(self) -> None:
        email = keychain("aiteam-admin-email")
        password = keychain("aiteam-admin-password")
        status, _ = self.request("POST", "/api/v1/auth/initialize", {"email": email, "password": password, "remember_me": True}, timeout=60)
        if status not in (201, 409):
            raise RuntimeError(f"initialize failed: HTTP {status}")
        if status == 409:
            data = urllib.parse.urlencode({"username": email, "password": password, "remember_me": "true"}).encode()
            req = urllib.request.Request(self.base + "/api/v1/auth/login/local", data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
            with self.opener.open(req, timeout=60) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"login failed: HTTP {resp.status}")

    def wait_run(self, prompt: str, thread_id: str, model: str = "deepseek-flash") -> dict:
        body = {
            "assistant_id": "lead_agent",
            "input": {"messages": [{"role": "user", "content": prompt}]},
            "config": {"configurable": {"thread_id": thread_id}},
            # Keep the dispatch chain lean. The WeCom channel already disabled
            # these three context switches during the P0 slow-response fix; this
            # chain still forced thinking/subagent on, which spawns extra model
            # calls and extra runs. On an 8 GiB Intel Mac, concurrent runs make
            # the Redis stream producer lease expire (gateway cancels the owner,
            # WeCom then shows "(No response from agent)"). Evidence: 2026-12-17.
            "context": {"model_name": model, "thinking_enabled": False, "is_plan_mode": False, "subagent_enabled": False},
            "stream_mode": ["values"],
        }
        status, data = self.request("POST", "/api/runs/wait", body, timeout=1800)
        if status != 200:
            raise RuntimeError(f"run failed: HTTP {status}: {data}")
        return data if isinstance(data, dict) else {"raw": data}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--thread", required=True)
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    client = Client()
    client.ensure_admin()
    result = client.wait_run(args.prompt, args.thread, args.model)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text[-4000:])
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""P2 virtual team: a serial role chain on ONE DeerFlow thread.

    planner (LLM) -> developer (LLM, existing dispatch_task.py)
    -> reviewer (independent acceptance_runner.py) -> reporter (morning_report.py)

Hardware constraint (8 GiB): roles are NOT parallel agents/containers. Planner
and developer share `thread_id=task-<task_id>`, so the sandbox is reused and the
conversation carries the plan. The reviewer is deliberately a chairman-side
PROGRAM, never an LLM in the execution chain -- P0's independence red line.

Usage:
    role_chain.py --summary T-2026-1212-0004      # print role evidence
    (plan/finalize are called by aiteam_dispatcher.py)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
P2 = REPO / ".aiteam" / "p2"
RUNTIME = REPO / ".aiteam" / "runtime"
P1 = REPO / ".aiteam" / "p1"

import yaml  # noqa: E402

PLANNER_PROMPT = """你是「规划师」，AI 团队第一个角色。只做任务分解，不做执行。

董事长目标：{goal}
任务合同：{task_id}，蓝图：{blueprint}

硬性要求：
- 不要使用任何工具，不要执行任何命令，不要创建或修改任何文件。
- 只输出不超过 8 条要点，每条一行，覆盖：交付物路径、需核实的证据来源、
  三项验收检查如何满足、可能的风险与规避。
- 不要写长篇分析，不要复述合同全文。
最后一行固定写：ROLE=planner DONE
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def config() -> dict:
    p = P2 / "config.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else {}


def roles_dir(task_id: str) -> Path:
    d = RUNTIME / task_id / "roles"
    d.mkdir(parents=True, exist_ok=True)
    return d


def chain_path(task_id: str) -> Path:
    return roles_dir(task_id) / "chain.json"


def chain(task_id: str) -> dict:
    p = chain_path(task_id)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"task_id": task_id, "mode": "serial_same_thread", "roles": [], "started_at": utc_now()}


def save_chain(task_id: str, c: dict) -> None:
    c["updated_at"] = utc_now()
    chain_path(task_id).write_text(json.dumps(c, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def record(task_id: str, **fields) -> None:
    c = chain(task_id)
    c["roles"] = [r for r in c["roles"] if r.get("id") != fields["id"]]
    c["roles"].append({"at": utc_now(), **fields})
    save_chain(task_id, c)


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def plan(task_id: str, goal: str, blueprint: str) -> str:
    """Role 1 (LLM). Returns a short note injected into the developer prompt.

    Any exception propagates; the dispatcher degrades to the P1 single-agent
    path and records `role_degraded` (fallback_to_p1).
    """
    from deerflow_api import Client
    from dispatch_task import extract_final_text

    cfg = config().get("roles", {})
    client = Client()
    client.ensure_admin()
    started = datetime.now(timezone.utc)
    state = client.wait_run(
        PLANNER_PROMPT.format(goal=goal, task_id=task_id, blueprint=blueprint),
        f"task-{task_id}",
        cfg.get("planner_model", "deepseek-flash"),
    )
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    text = extract_final_text(state)
    d = roles_dir(task_id)
    artifact = d / "planner.md"
    artifact.write_text(text + "\n", encoding="utf-8")
    record(task_id, id="planner", role="规划师", kind="llm",
           thread=f"task-{task_id}", model=cfg.get("planner_model", "deepseek-flash"),
           elapsed_seconds=round(elapsed, 1), artifact=".aiteam/runtime/%s/roles/planner.md" % task_id,
           sha256=sha256(artifact), independent_of_execution_chain=False)
    return text[:1500]


def finalize(task_id: str, summary: dict, developer_elapsed: float | None = None) -> None:
    """Roles 2-4: developer evidence + independent reviewer + reporter."""
    d = roles_dir(task_id)
    report = d / "agent_report.md"
    src = RUNTIME / task_id / "agent_report.md"
    if src.is_file():
        report.write_bytes(src.read_bytes())
    record(task_id, id="developer", role="阿茂（开发/执行）", kind="llm",
           thread=f"task-{task_id}", model=config().get("roles", {}).get("developer_model", "deepseek-v4-pro"),
           elapsed_seconds=developer_elapsed,
           artifact=".aiteam/runtime/%s/roles/agent_report.md" % task_id,
           sha256=sha256(report) if report.is_file() else None,
           independent_of_execution_chain=False)
    record(task_id, id="reviewer", role="独立验收官", kind="independent_program",
           program="scripts/acceptance_runner.py", evidence=".aiteam/tasks/%s/verification.json" % task_id,
           summary=summary, independent_of_execution_chain=True)
    today = datetime.now().strftime("%Y-%m-%d")
    rp = P1 / "reports" / f"{today}.md"
    record(task_id, id="reporter", role="值班汇报", kind="program",
           program="scripts/morning_report.py",
           artifact=".aiteam/p1/reports/%s.md" % today,
           sha256=sha256(rp) if rp.is_file() else None,
           independent_of_execution_chain=True)
    c = chain(task_id)
    c["completed_at"] = utc_now()
    c["role_count"] = len(c["roles"])
    c["independent_roles"] = [r["id"] for r in c["roles"] if r.get("independent_of_execution_chain")]
    save_chain(task_id, c)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", metavar="TASK_ID")
    args = parser.parse_args()
    if args.summary:
        print(json.dumps(chain(args.summary), ensure_ascii=False, indent=2))
        return 0
    parser.error("--summary TASK_ID required")


if __name__ == "__main__":
    raise SystemExit(main())

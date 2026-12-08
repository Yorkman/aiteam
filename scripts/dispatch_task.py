#!/usr/bin/env python3
"""Chairman-side dispatcher: hand one contract to the DeerFlow lead agent.

The agent works inside its sandbox at /mnt/pilot. This script only creates the
run, waits for the final state, and stores the transcript. It never judges the
result -- that is the acceptance runner's job.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deerflow_api import Client  # noqa: E402

import yaml  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

PROMPT_TEMPLATE = """你是阿茂（AMAO），AI Team P0 试点的 Lead Agent。董事长此刻不在线，你需要在无人值守下独立完成一个任务。

## 任务
{task_id}：{goal_text}

## 必读
1. `/mnt/pilot/.aiteam/AMAO.md` —— 你的执行准则与硬约束。
2. `/mnt/pilot/.aiteam/tasks/{task_id}/contract.yaml` —— 合同，是你唯一的验收标准来源。

## 工作方式
- 仓库根目录 `/mnt/pilot`，你只能修改合同 `constraints.scope.paths` 允许的路径。
- 需要分支时按合同 `branch` 字段创建本地分支；禁止 push。
- 测试环境：`cd /mnt/pilot && bash scripts/bootstrap_test_env.sh`（已就绪会快速返回）。
- 自检：`cd /mnt/pilot && bash scripts/run_acceptance.sh {task_id}`。
  这个验收器是董事长侧独立程序，你**不得修改**它，也不得修改合同里的 acceptance 段。
  它返回 `"deliverable": true` 才算你这一轮通过；否则按 FAIL 项修根因，最多返工 {max_rework} 次。
- 禁止用改断言、跳测试、mock 被测逻辑、伪造文件内容的方式通过检查。
- 证据只能来自真实命令输出与文件内容；不要把自己的叙述当证据。
- 若超过返工上限仍无法通过，停止改动，输出 `BLOCKED` 并写清阻塞根因与需要董事长决策的点。

## 收尾（必须执行）
1. 最后一次自检输出存到 `/mnt/pilot/.aiteam/runtime/{task_id}/agent_selfcheck.log`（目录不存在就创建）。
2. 在最终回复里严格按以下小节输出，不要增删标题：

## 结论
（一句话：交付了什么，自检结果如何）

## 验收
（逐条列 A1/A2/... 的判定与关键输出摘要）

## 证据
（文件路径 + sha256 或命令输出片段）

## 风险
（仍未验证的部分、遗留问题；没有就写“无”）

## 成本
（本轮大致工具调用次数与主要耗时环节）

## 下一步
（建议董事长侧做什么）
"""


def extract_final_text(state: dict) -> str:
    messages = state.get("messages") or []
    for msg in reversed(messages):
        if not isinstance(msg, dict):
            continue
        if msg.get("type") not in ("ai", "assistant"):
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts = [p.get("text", "") for p in content if isinstance(p, dict)]
            joined = "\n".join(p for p in parts if p)
            if joined.strip():
                return joined
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--model", default="deepseek-v4-pro")
    parser.add_argument("--note", default="")
    args = parser.parse_args()

    contract_path = REPO / ".aiteam" / "tasks" / args.task / "contract.yaml"
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    max_rework = (contract.get("budget") or {}).get("max_rework", 2)

    prompt = PROMPT_TEMPLATE.format(
        task_id=args.task,
        goal_text=str(contract.get("goal_text", "")).strip(),
        max_rework=max_rework,
    )
    if args.note:
        prompt += f"\n\n## 董事长补充\n{args.note}\n"

    out_dir = REPO / ".aiteam" / "runtime" / args.task
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "prompt.md").write_text(prompt, encoding="utf-8")

    client = Client()
    client.ensure_admin()
    started = datetime.now(timezone.utc)
    state = client.wait_run(prompt, f"task-{args.task}", args.model)
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()

    (out_dir / "agent_state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    final_text = extract_final_text(state)
    (out_dir / "agent_report.md").write_text(final_text + "\n", encoding="utf-8")

    print(json.dumps(
        {
            "task_id": args.task,
            "model": args.model,
            "elapsed_seconds": round(elapsed, 1),
            "message_count": len(state.get("messages") or []),
            "report_chars": len(final_text),
            "report_path": str(out_dir / "agent_report.md"),
        },
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

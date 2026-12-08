# Agent Instructions

This repository is the P0 pilot for the AMAO AI CEO closed loop.

Before starting any task:

1. Read `.aiteam/AMAO.md`.
2. Read the task contract at `.aiteam/tasks/<task_id>/contract.yaml`.
3. Work only inside the contract's allowed paths.
4. Run `bash scripts/bootstrap_test_env.sh` once if the test environment is missing.
5. Use `bash scripts/run_tests.sh` for tests.
6. Do not modify the acceptance runner, policies, or contract acceptance criteria.
7. Do not push. The chairman handles remote branches.
8. Do not claim completion. The independent runner decides `PASS` / `FAIL` / `UNVERIFIED`.

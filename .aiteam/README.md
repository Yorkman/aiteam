# .aiteam

Business facts for the pilot live here, in Git.

- `tasks/` — one directory per task contract and acceptance record
- `policies/` — deny lists and gate rules
- `templates/` — contract template
- `runtime/` — generated runtime files, ignored by Git

A task is not complete because an agent says so. It is complete only when
`verification.json` has no `FAIL` or `UNVERIFIED` and the chairman accepts it.

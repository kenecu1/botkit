# T006 pipeline explain

Tier: B (bootstrap ticket, interface level explain)

## src/botkit/pipeline.py
- Runs one ticket from start to verdict, this includes: read it, clone, snapshot, build, snapshot, export patch, verify, review, decision, record. Guard failure straight to verdict. Reviwer will only run if test output are green and only ever intakes brief, spec, tests, patch, no builder summary. Any error after run folder exists becomes ERROR and verdict is written. Exit codes main uses: 0 PASS, 1 FAIL, 2 VIOLATION, 3 ERROR, 4 refused before starting.

## Interface
- `run_ticket(repo_path, ticket_name, runs_root, runner) -> Verdict`
- `main(argv) -> int`

## Compared with the bot's summary
- Missed: the after snapshot runs even when the build failed, so a bot that commits and then crashes is still caught.
- Missed: a bad ~/.botkit/botkit.toml is also a refusal (exit 4).
- Weak spot: if writing guard.json fails, the problems are lost and the run reads ERROR instead of VIOLATION. Fix later.
- Weak spot: main prints the newest run folder, not its own, which is wrong only if two runs of one ticket overlap.
- Untested: a reviewer usage limit after green tests, a test edit, the real repo changing during the build, an empty base.
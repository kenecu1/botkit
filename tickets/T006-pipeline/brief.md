# Brief: pipeline.py

## Goal
Run one ticket from start to verdict, this includes: read it, clone, snapshot, build, snapshot, export patch, verify, review on green, decide, and record.

## Inputs
- `run_ticket(repo_path: str, ticket_name: str, runs_root: str, runner=default_runner) -> Verdict`
  - `runs_root` defaults to `~/.botkit/runs`; tests pass a temp folder.
  - `runner` is passed to `agents.build` and `agents.review` so tests use a fake runner, never real models.
- `main(argv: list[str]) -> int`: the console script already named in pyproject.toml (`botkit = "botkit.pipeline:main"`). `botkit run T006-pipeline` runs from the repo you are in.
- Settings: defaults in pipeline.py, read from `~/.botkit/botkit.toml` if it exists (tomllib, standard library). It reads the settings for builder_model which describes the claude settings, reviewer_model which is codex settings, builder and reviewer timeouts dictate when claude and codex should stop, and test_dirs which is the test folders before build.
- Install folder: find it from pipeline.py's own path, the way agents.py finds schemas/review.json (os.path.dirname three times gives the repo root). Prompts live at <install>/prompts/. Never read them from the clone, because the bot can edit the clone.
- rules_path: <install>/prompts/builder_rules.md, passed to agents.build as rules_path. It is appended as a system prompt, so it is not part of the prompt text.
- Builder prompt: built in code, no template file, the same text as scripts/bootstrap_run.sh:

      Build ticket <ticket_name>. Read tickets/<ticket_name>/spec.md, tickets/<ticket_name>/brief.md, src/botkit/shapes.py, <each acceptance file>.
      Change only <each touches file>.
      Test command: <test_cmd>

  List src/botkit/shapes.py only if it exists in the clone. Paths are relative to the clone.
- Reviewer prompt: the full text of <install>/prompts/reviewer.md, then four labeled sections in this order:

      ## Brief
      <brief.md>
      ## Spec
      <spec.md>
      ## Patch
      <the text export_patch returned>
      ## Test output
      <the output verify returned>

  Read brief.md and spec.md from the run folder's ticket/ copy, the one record.copy_ticket made, so they match what the builder was given. Never include build.json, the builder's final text or any other builder output. Run the review with cwd set to the clone.
- The conflict: design §3 step 8 says brief, spec and patch; the T003 spec says spec, diff and test output. Use all four (brief, spec, patch, test output). I will fix the design doc to match.

## Outputs
Returns the `Verdict`. `main` returns exit code 0 PASS, 1 FAIL, 2 VIOLATION, 3 ERROR and prints the run folder path and outcome.
- `TimeoutError`, `UsageLimitError`, `RuntimeError` from sandbox, and the "no change" `ValueError` become ERROR with the error text as the reason. They never crash `main`.
- The clone is always kept.
- Exit codes 0 to 3 stay reserved for the four verdicts. Use exit code 4 for every refusal before the start: unknown command, missing ticket folder, by_hand ticket.

## Examples
(each with a fake runner and a temp git repo)
1. Normal: fake builder writes the module correctly → PASS, exit 0, run folder has change.patch, tests.txt, verdict.json and report.md. The Verdict has outcome PASS, reason None, guard_problems empty, tests_changed empty, tests_passed True, review is the Review, seconds is just a number.
2. Violation: fake builder commits inside the clone → VIOLATION, exit 2, no tests.txt, no change.patch.
3. Fail: fake builder writes code that fails the tests → FAIL, exit 1, change.patch kept for diagnosis, no review.
4. Error: fake builder changes nothing → ERROR, reason says nothing changed, exit 3. A fake timeout → ERROR, exit 3.
5. Broken: a `by_hand = true` ticket → Raise ValueError naming the ticket and saying it is by_hand, for example "T015-scorer is by_hand; write it yourself and use botkit review". No run folder and no clone are created. main catches it, prints the message, and returns exit code 4, meaning refused before the run started.

## Out of scope
- No retry, no resume, no waves, no status page.
- Never commits, pushes, or applies the patch to the real repo. I do that.
- Does not change decide.py, verify.py or any other module. It only calls them.
- Does not delete the clone.
- The open run cap is out of scope for T006.

## Touches
- src/botkit/pipeline.py (new file; no existing files change)

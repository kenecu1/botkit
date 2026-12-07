Drafted overnight by Claude from design section 5 and the Nov 24 plan. Rewrite it in your own words if you want it to count as your brief.

# Brief: runner.py and reviewers.py

## Goal
Run every planned experiment review once per row, blinded, and save one results line per attempt.

## Inputs
- `dataset` (`str`): folder of validated samples, outside every repo.
- `out` (`str`): folder for plan.json, run_meta.json, results.jsonl and raw logs, outside every repo.
- `reviewers` (`dict[str, str]`): reviewer name to model, for example codex to gpt-6.1-sol and claude to claude-opus-5-5. Defaults come from botkit.toml.
- `runs` (`int`, 3), `seed` (`int`), `timeout` (`float`), `only` (sample ids, for the pilot), `max_attempts`, `limit`.

## Outputs
- results.jsonl: one line per attempt (contract in docs/experiment_data.md). Exit code 0 when every row is counted.
- Exit code 2 refuses to start (invalid sample, or frozen settings changed), 3 stops at a usage limit, 4 stops when a reviewer crashes.

## Examples
1. Normal: a dry run with fake reviewers counts every row, and no prompt shows the sample id, the answer sentence or a hidden test name.
2. Worked out: a rerun skips counted rows; a thrown out review runs again and the new attempt counts.
3. Unusual: a usage limit stops the run; the same command finishes it after the window resets.
4. Broken: a changed reviewer prompt, schema, tool version or sample refuses to continue.

## Out of scope
- Never scores (your scorer does). Never reads answer.toml (only the dry run fake does, on purpose).
- Never writes inside the dataset or the repo.

## Touches
- src/botkit/experiment/runner.py (new file)
- src/botkit/experiment/reviewers.py (new file)

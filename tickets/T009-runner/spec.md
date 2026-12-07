# Spec: runner.py and reviewers.py

Written overnight together with the code, not test first. Read the tests before the code.

## Goal
Run the experiment reviews (design section 5, steps 4 to 6) blinded, resumable and frozen.

## Signatures
`src/botkit/experiment/runner.py` (new)

```python
def make_plan(sample_ids, reviewer_names, runs, seed) -> list[dict]: ...
def make_review_folder(sample_dir, version, folder) -> str: ...        # returns the git diff
def build_prompt(rules, brief, spec, diff, tests) -> str: ...
def counted_attempts(results, thrown_out) -> dict[str, dict]: ...
def run_experiment(dataset, out, reviewers, reviewer_fns, runs=3, seed=4705, timeout=600.0, only=(),
                   max_attempts=3, limit=None, allow_version_change=False, repo=REPO_ROOT) -> int: ...
def write_fake_scores(out) -> int: ...
def main(argv=None) -> int: ...
```

`src/botkit/experiment/reviewers.py` (new). Every reviewer has the same shape:
`reviewer(prompt, model, timeout, out_path, cwd, row) -> (status, AgentResult | None, Review | None)`,
status `ok`, `unavailable` or `usage_limit`.

```python
def codex_reviewer(...): ...      # calls botkit.agents.review from T003 (imported inside, so this file works before T003 merges)
def claude_reviewer(..., runner=None): ...  # reviewer B command from design section 4, stream-json so the log scan can see tool use
def make_fake_reviewer(dataset, catch_rate, false_alarm_rate, stray_command_rate, seed): ...  # dry runs only; peeks at answers
def review_from_data(data) -> Review | None: ...
```

## Behavior
1. First start: validate every sample (refuse with exit 2 if any is invalid), write run_meta.json (reviewers, runs, seed, hashes of prompts/reviewer.md, schemas/review.json, the prompt template and every dataset file, and each CLI's `--version`), write plan.json (every sample, version, reviewer and run, shuffled by the seed).
2. Later starts: refuse with exit 2 if anything in run_meta.json changed. A tool version change is allowed only with `--allow-version-change`, and it is recorded.
3. Each review: a new folder `/tmp/r_<12 hex>` holding base/, the visible tests and one version's files, with one neutral commit for base and the change left uncommitted (new files added with `git add -N`), so `git diff` shows it. Then the prompt: reviewer rules, brief if any, spec, diff, and the visible test summary without timing. The folder is deleted after the review.
4. results.jsonl gets one line per attempt. The counted attempt for a row is its latest `ok` attempt not listed in thrown_out.jsonl. Rows with fewer than `max_attempts` attempts and no counted attempt run again.
5. A usage limit writes its row and stops with exit 3. A reviewer crash writes an `error` row and stops with exit 4.

## Examples to tests
| Example | Test |
|---|---|
| 1 Normal | `test_dry_run_counts_every_row_and_never_shows_the_answer` |
| 2 Worked out | `test_rerun_skips_rows_already_counted`, `test_thrown_out_review_runs_again_and_the_new_attempt_counts` |
| 3 Unusual | `test_usage_limit_stops_the_run_and_a_rerun_finishes_it` |
| 4 Broken | `test_changed_reviewer_prompt_refuses_to_continue`, `test_edited_sample_refuses_to_continue`, `test_tool_version_change_is_refused_unless_allowed` |

## Needs a probe on your laptop
1. Reviewer B: confirm `--safe-mode` works with `-p`, and where `--json-schema` output lands (the adapter reads `structured_output`, then falls back to parsing `result`). Save one real stream as `tests/fixtures/claude_review_stream.jsonl` and swap it into the tests.
2. The exact usage limit wording of both CLIs (the adapters look for "usage limit" in a failed run).

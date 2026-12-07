# Experiment data and run files

How the CSE 4705 experiment's files are laid out, and what each step reads and writes. The dataset and every
run folder stay outside the repo, so no reviewer can read an answer key.

## The steps

| Step | Command | Reads | Writes |
|---|---|---|---|
| 1. Validate | `python -m botkit.experiment.validate ~/botkit_data/samples` | samples | nothing |
| 2. Pilot | `python -m botkit.experiment.runner --dataset ~/botkit_data/samples --out ~/botkit_data/pilot --only S01,S02,S03` | samples, `prompts/reviewer.md`, `schemas/review.json`, `botkit.toml` | pilot folder |
| 3. Scan | `python -m botkit.experiment.logscan --out ~/botkit_data/pilot --dataset ~/botkit_data/samples` | results, raw logs | `thrown_out.jsonl`, `logscan_report.md` |
| 4. Freeze | commit and tag the prompt, schema, bug types, scoring rules and allowlist | | git tag |
| 5. Full run | step 2 without `--only`, with a new `--out`, repeated until it prints "180 of 180 reviews counted" | | run folder |
| 6. Scan again | step 3 on the full run; rerun step 5 if anything was thrown out | | |
| 7. Score | your hand written scorer | results, answers | `scored.jsonl` |
| 8. Analyze | `python -m botkit.experiment.analyze ...` | results, scored, samples | report folder |

A dry run of steps 2, 3, 7 and 8 with fake reviewers: add `--fake` to step 2, then
`python -m botkit.experiment.runner --dataset <samples> --out <out> --fake-scores` stands in for your scorer.

## One sample folder

```
<sample_id>/
  sample.toml   id (equals the folder name), source, function, made_by
  spec.md       goes into the reviewer prompt
  brief.md      optional; goes into the reviewer prompt
  base/         repo files before the change, including pyproject.toml with pytest settings
  clean/        files after the clean change, same relative paths, laid over base/
  bug/          exactly clean/'s paths, with one planted bug in one file
  visible/      test files the reviewer sees
  hidden/       test files the reviewer never sees
  answer.toml   the answer key; never copied anywhere a reviewer can read
```

`answer.toml` holds `file`, `line_start` and `line_end` (numbered in the bug version; for a removed line,
the first bug line after the gap), `bug_type`, `sentence`, `made_by` ("hand" or "operator:<name>"), and
optionally `hidden_tests` (names that must fail on the bug version).

`base/pyproject.toml` needs:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
```

## What validate checks

1. The files and folders exist, the id matches the folder, and bug/ holds exactly clean/'s paths.
2. clean/ and bug/ differ only in the answer file, every changed line is inside the answer range, and the
   comments are identical.
3. The planted lines are inside the base to clean diff, because reviewers are told to skip unchanged code.
4. visible/ and hidden/ share no file and no test name.
5. clean passes visible and hidden tests, bug passes visible tests, and bug fails hidden tests with pytest
   exit code 1. Every name in hidden_tests fails on the bug. The module is imported from the sample, not from
   an installed copy.

## Run folder

```
<out>/
  run_meta.json      frozen settings: reviewers, runs, seed, hashes of the prompt, schema, template and dataset, CLI versions
  plan.json          every row, shuffled by the seed
  results.jsonl      one line per attempt
  thrown_out.jsonl   reviews the log scan threw out
  logscan_report.md  programs and tools the reviewers used
  scored.jsonl       written by your scorer
  raw/<review_id>/   prompt.txt, review_raw.jsonl, review.json
```

One `results.jsonl` line: `row_id`, `sample_id`, `version` (clean or bug), `reviewer`, `run`, `attempt`,
`review_id`, `status` (ok, unavailable, usage_limit, error), `model`, `started_at`, `seconds`, `input_tokens`,
`cached_input_tokens`, `output_tokens`, `exit_code`, `raw_path`, `review_dir`, `review` (summary, findings,
bug_count, or null), `prompt_sha256`, `reviewer_prompt_sha256`.

The attempt that counts for a row is its latest `ok` attempt whose `review_id` is not in `thrown_out.jsonl`.

## What your scorer writes

One `scored.jsonl` line per counted attempt:

```json
{"review_id": "r_5c1f0e9a2b7d", "row_id": "S07-bug-codex-2", "sample_id": "S07", "version": "bug",
 "reviewer": "codex", "run": 2, "caught": true, "loose_caught": true, "other_bug_findings": 0,
 "false_alarm": null, "judge_minutes": null}
```

1. Bug versions: `caught`, `loose_caught` (any `bug` finding at all) and `other_bug_findings`; `false_alarm` is null.
2. Clean versions: `false_alarm` (a `bug` finding you judged not real) and `judge_minutes`; `caught` and `loose_caught` are null.

## Decisions to freeze before the full run

1. The bug type list (`BUG_TYPES` in `validate.py`).
2. The matching rule: same file, and line ranges overlapping within 5 lines.
3. Only `bug` findings count; `risk` findings are reported apart.
4. How several findings on one review score, and ties.
5. "Caught" means caught in at least 2 of 3 runs.
6. Mid p McNemar is the main head to head test, labeled exploratory.
7. The log scan allowlist (`READ_PROGRAMS` in `logscan.py`), after the pilot shows which commands Codex uses.

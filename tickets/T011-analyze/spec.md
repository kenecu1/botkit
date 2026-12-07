# Spec: analyze.py

Written overnight together with the code, not test first. Read the tests before the code.

## Goal
Turn results.jsonl, thrown_out.jsonl and scored.jsonl into the report folder for design section 5, step 9.

## Signatures
File: `src/botkit/experiment/analyze.py` (new). Standard library only.

```python
def wilson_interval(count, total) -> tuple[float, float]: ...
def mcnemar_mid_p(b, c) -> float: ...
def mcnemar_exact_p(b, c) -> float: ...
def majority(values) -> bool: ...
def counted_attempts(attempts, thrown_out_ids) -> dict[str, dict]: ...
def summarize(attempts, thrown_out_ids, score_lines, bug_types, prices) -> dict: ...
def analyze(results, scored, dataset, out, thrown_out=None, prices=None) -> dict: ...
def main(argv=None) -> int: ...
```

Command line:
`python -m botkit.experiment.analyze --results <results.jsonl> --scored <scored.jsonl> --dataset <samples dir> --out <report dir> [--thrown-out <file>] [--prices <toml>]`

## Rules
1. Counted attempt: per row id, the last line in results.jsonl with status `ok` whose review id is not in the thrown out file. Same rule as `runner.counted_attempts` (file order, because the runner appends).
2. Plan: every sample folder with an `answer.toml`, times both versions, times every reviewer in results.jsonl, times runs 1 to 3. Row id `<sample>-<version>-<reviewer>-<run>`. A planned row with no counted attempt, or a counted row with no score line, is listed and left out of its cell.
3. Cell: one reviewer, sample and version. A verdict is true when it is true in more than half of the cell's scored runs (2 of 3, 2 of 2, 1 of 1). Bug cells use `caught` and `loose_caught`; clean cells use `false_alarm`. Cells with fewer than 3 runs are listed. Cells with no run are left out of every rate.
4. Wilson score 95% interval, z = 1.959964, clamped to 0 and 1. Text: `12 of 15 (80%, 95% CI 55% to 93%)`; percents are whole, halves rounded up.
5. Mid p McNemar: `2 * [P(X < m) + 0.5 * P(X = m)]`, m = min(b, c), X ~ Binomial(b + c, 0.5), capped at 1. b + c = 0 gives 1.0 from the same formula. Exact conditional: `2 * P(X <= m)`, capped at 1.
6. Head to head and combined reviewer: only with exactly two reviewers, over samples whose bug version both reviewers have a counted run on.
7. Stability: cells with 2 or more scored runs where every run gives the same verdict (`caught` or `false_alarm`).
8. Cost: median and total over counted reviews of `input_tokens`, `cached_input_tokens`, `output_tokens`, `seconds`; missing values skipped. Dollars, per review: `((input - cached) * input + cached * cached_input + output * output) / 1,000,000` from the prices TOML, labeled "estimate at list price"; "no price" when the model has no table.
9. Judging: minutes from `judge_minutes` on counted clean reviews with `false_alarm` true, and minutes per false alarm review.
10. Dry run: when any model name starts with `fake` (the runner's `--fake` mode), the title, the dry run note, both charts and `summary.json` say "DRY RUN, fabricated data".

Prices TOML shape:

```toml
["gpt-6.1-sol"]
input = 0.0          # dollars per million tokens, from the provider's price page
cached_input = 0.0
output = 0.0
```

## Examples to tests
| Example | Test |
|---|---|
| 1 Normal | `test_end_to_end_report_holds_the_expected_count_lines_and_the_charts_parse_as_xml`, `test_report_pairs_the_two_reviewers_and_counts_catches_by_bug_type`, `test_report_gives_cost_medians_totals_dollar_estimate_and_minutes_per_false_alarm`, `test_summary_json_and_cells_csv_hold_every_cell_and_the_same_numbers` |
| 2 Worked out | `test_wilson_interval_matches_the_values_checked_by_hand`, `test_mid_p_mcnemar_matches_the_values_checked_by_hand_in_either_order`, `test_exact_mcnemar_is_more_conservative_and_never_goes_above_one` |
| 3 Unusual | `test_majority_needs_more_than_half_of_the_counted_runs`, `test_cells_with_three_two_and_one_counted_runs_use_the_majority_and_are_listed_incomplete`, `test_last_ok_attempt_in_the_file_counts_and_failed_or_error_attempts_never_do`, `test_thrown_out_attempts_are_ignored_and_can_leave_a_row_with_no_counted_attempt`, `test_fake_reviewer_models_put_the_dry_run_label_in_the_report_the_charts_and_the_json`, `test_thrown_out_file_that_does_not_exist_means_nothing_was_thrown_out_like_the_runner` |
| 4 Broken | `test_missing_scored_file_raises_file_not_found_naming_it_and_writes_no_report` |

## Edge cases
1. A runner `error` row has no model, tokens or start time; it is never counted and never read further.
2. A counted attempt for a sample with no `answer.toml` in the dataset is outside the plan and ignored.
3. With one reviewer, the head to head and combined sections say "Needs exactly two reviewers."

## Out of scope
Scoring, reading findings, running reviewers, scanning logs, writing anywhere but `out`.

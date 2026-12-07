import csv
import json
import xml.etree.ElementTree as ET

import pytest

from botkit.experiment.analyze import (
    counted_attempts,
    main,
    majority,
    mcnemar_exact_p,
    mcnemar_mid_p,
    summarize,
    wilson_interval,
)

SAMPLES = {"S1": "comparator", "S2": "off_by_one", "S3": "comparator"}

# One letter per run, T true and F false. A missing letter is a run whose only attempt failed.
CAUGHT = {("claude", "S1"): "TTF", ("claude", "S2"): "FFF", ("claude", "S3"): "FTF",
          ("codex", "S1"): "TTT", ("codex", "S2"): "TFF", ("codex", "S3"): "TTF"}
LOOSE_CAUGHT = {**CAUGHT, ("claude", "S2"): "TTF"}
FALSE_ALARM = {("claude", "S1"): "FFF", ("claude", "S2"): "TTF", ("claude", "S3"): "FF",
               ("codex", "S1"): "FFF", ("codex", "S2"): "FTF", ("codex", "S3"): "FFF"}
JUDGE_MINUTES = {("claude", "S2", 1): 5.0, ("claude", "S2", 2): 7.0, ("codex", "S1", 1): 4.0, ("codex", "S2", 2): 3.0}
TOKENS = {"claude": (100_000, 40_000, 10_000, 10.0), "codex": (2_000, 1_000, 200, 20.0)}
PRICES_TOML = '["m-claude"]\ninput = 2.0\ncached_input = 0.2\noutput = 10.0\n'


def make_attempt(reviewer, sample_id, version, run, review_id, status="ok", model_prefix="m"):
    input_tokens, cached_input_tokens, output_tokens, seconds = TOKENS[reviewer]
    return {"row_id": f"{sample_id}-{version}-{reviewer}-{run}", "sample_id": sample_id, "version": version,
            "reviewer": reviewer, "run": run, "review_id": review_id, "status": status,
            "model": f"{model_prefix}-{reviewer}", "seconds": seconds, "input_tokens": input_tokens,
            "cached_input_tokens": cached_input_tokens, "output_tokens": output_tokens}


def make_score(attempt, caught=None, loose_caught=None, false_alarm=None, judge_minutes=None):
    return {"review_id": attempt["review_id"], "row_id": attempt["row_id"], "sample_id": attempt["sample_id"],
            "version": attempt["version"], "reviewer": attempt["reviewer"], "run": attempt["run"],
            "caught": caught, "loose_caught": loose_caught, "other_bug_findings": 0,
            "false_alarm": false_alarm, "judge_minutes": judge_minutes}


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def write_experiment(folder, model_prefix="m"):
    """3 samples, 2 reviewers, 3 runs. Odd rows: a runner error row before codex S1 bug run 1, a failed only
    attempt for claude S3 clean run 3, no score line for codex S3 clean run 3, and a later thrown out attempt
    for codex S2 bug run 2 that would flip its cell to caught."""
    attempts, scores = [], []

    def add(reviewer, sample_id, version, run, status="ok", **verdicts):
        attempt = make_attempt(reviewer, sample_id, version, run, f"r_{len(attempts)}", status, model_prefix)
        attempts.append(attempt)
        if status == "ok" and verdicts:
            scores.append(make_score(attempt, **verdicts))
        return attempt

    attempts.append({"row_id": "S1-bug-codex-1", "sample_id": "S1", "version": "bug", "reviewer": "codex",
                     "run": 1, "attempt": 1, "review_id": "none", "status": "error", "review": None})
    for (reviewer, sample_id), runs in CAUGHT.items():
        for run, letter in enumerate(runs, 1):
            add(reviewer, sample_id, "bug", run, caught=letter == "T",
                loose_caught=LOOSE_CAUGHT[reviewer, sample_id][run - 1] == "T")
    for (reviewer, sample_id), runs in FALSE_ALARM.items():
        for run in (1, 2, 3):
            if run > len(runs):
                add(reviewer, sample_id, "clean", run, status="unavailable")
            elif (reviewer, sample_id, run) == ("codex", "S3", 3):
                add(reviewer, sample_id, "clean", run)
            else:
                add(reviewer, sample_id, "clean", run, false_alarm=runs[run - 1] == "T",
                    judge_minutes=JUDGE_MINUTES.get((reviewer, sample_id, run)))
    thrown = add("codex", "S2", "bug", 2, caught=True, loose_caught=True)

    for sample_id, bug_type in SAMPLES.items():
        (folder / "dataset" / sample_id).mkdir(parents=True)
        (folder / "dataset" / sample_id / "answer.toml").write_text(f'bug_type = "{bug_type}"\n')
    write_jsonl(folder / "results.jsonl", attempts)
    write_jsonl(folder / "scored.jsonl", scores)
    write_jsonl(folder / "thrown_out.jsonl", [{"review_id": thrown["review_id"], "row_id": thrown["row_id"],
                                               "reason": "dataset path in log"}])
    (folder / "prices.toml").write_text(PRICES_TOML)


def run_report(tmp_path, model_prefix="m", prices=True):
    write_experiment(tmp_path, model_prefix)
    out = tmp_path / "report"
    args = ["--results", str(tmp_path / "results.jsonl"), "--scored", str(tmp_path / "scored.jsonl"),
            "--dataset", str(tmp_path / "dataset"), "--out", str(out),
            "--thrown-out", str(tmp_path / "thrown_out.jsonl")]
    if prices:
        args += ["--prices", str(tmp_path / "prices.toml")]
    assert main(args) == 0
    return out


def section(text, heading):
    """The text under "## heading", up to the next "## " heading."""
    return text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


# Example 1
def test_end_to_end_report_holds_the_expected_count_lines_and_the_charts_parse_as_xml(tmp_path):
    out = run_report(tmp_path)

    text = (out / "results.md").read_text()
    assert text.startswith("# Reviewer experiment results\n")
    assert "DRY RUN" not in text
    data = section(text, "Data")
    assert "| claude | 18 | 17 | 1 | 0 | 1 |" in data
    assert "| codex | 18 | 18 | 0 | 1 | 1 |" in data
    assert "1. `S3-clean-claude-3`" in data
    assert "1. `S3-clean-codex-3`" in data
    assert "1. `claude S3 clean (2 of 3 runs)`" in data
    assert "2. `codex S3 clean (2 of 3 runs)`" in data
    rates = section(text, "Catch and false alarm rates")
    assert ("| claude | 1 of 3 (33%, 95% CI 6% to 79%) | 2 of 3 (67%, 95% CI 21% to 94%) "
            "| 1 of 3 (33%, 95% CI 6% to 79%) | 1 of 3 (33%) | 2 of 3 (67%) |") in rates
    assert ("| codex | 2 of 3 (67%, 95% CI 21% to 94%) | 2 of 3 (67%, 95% CI 21% to 94%) "
            "| 0 of 3 (0%, 95% CI 0% to 56%) | 1 of 3 (33%) | 2 of 3 (67%) |") in rates
    for name in ("catch_rate.svg", "false_alarm_rate.svg"):
        assert ET.parse(out / name).getroot().tag == "{http://www.w3.org/2000/svg}svg"


def test_report_pairs_the_two_reviewers_and_counts_catches_by_bug_type(tmp_path):
    text = (run_report(tmp_path) / "results.md").read_text()

    head_to_head = section(text, "Head to head (exploratory)")
    assert "| claude caught | 1 | 0 |" in head_to_head
    assert "| claude missed | 1 | 1 |" in head_to_head
    assert "b = 0 (only claude caught), c = 1 (only codex caught)" in head_to_head
    assert "Mid p McNemar test, two sided: p = 0.500" in head_to_head
    assert "more conservative, for reference: p = 1.000" in head_to_head
    assert "Caught by either reviewer: 2 of 3 (67%, 95% CI 21% to 94%)" in section(text, "Combined reviewer")
    bug_types = section(text, "Catches by bug type (descriptive only)")
    assert "| comparator | 2 | 1 of 2 | 2 of 2 |" in bug_types
    assert "| off_by_one | 1 | 0 of 1 | 0 of 1 |" in bug_types


def test_report_gives_cost_medians_totals_dollar_estimate_and_minutes_per_false_alarm(tmp_path):
    text = (run_report(tmp_path) / "results.md").read_text()

    cost = section(text, "Cost per counted review")
    assert "estimate at list price from `prices.toml`" in cost
    assert "| claude | 17 | median | 100,000 | 40,000 | 10,000 | 10 | $0.228 |" in cost
    assert "| claude | 17 | total | 1,700,000 | 680,000 | 170,000 | 170 | $3.876 |" in cost
    assert "| codex | 18 | total | 36,000 | 18,000 | 3,600 | 360 | no price |" in cost
    judging = section(text, "Judging time")
    assert "| claude | 2 | 12 | 6 |" in judging
    assert "| codex | 1 | 3 | 3 |" in judging


def test_summary_json_and_cells_csv_hold_every_cell_and_the_same_numbers(tmp_path):
    out = run_report(tmp_path)

    summary = json.loads((out / "summary.json").read_text())
    assert summary["dry_run"] is False
    assert summary["reviewers"]["codex"]["catch"]["count"] == 2
    assert summary["reviewers"]["codex"]["catch"]["low"] == pytest.approx(0.207660, abs=1e-6)
    assert summary["head_to_head"]["mid_p"] == 0.5
    with open(out / "cells.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 12
    codex_s2_bug = next(r for r in rows if (r["reviewer"], r["sample_id"], r["version"]) == ("codex", "S2", "bug"))
    assert (codex_s2_bug["runs"], codex_s2_bug["caught_runs"], codex_s2_bug["caught"]) == ("3", "1", "False")
    assert (codex_s2_bug["bug_type"], codex_s2_bug["false_alarm"]) == ("off_by_one", "")


# Example 2
@pytest.mark.parametrize("count, total, low, high", [
    (0, 15, "0.0%", "20.4%"),
    (3, 15, "7.0%", "45.2%"),
    (8, 15, "30.1%", "75.2%"),
    (12, 15, "54.8%", "93.0%"),
    (15, 15, "79.6%", "100.0%"),
])
def test_wilson_interval_matches_the_values_checked_by_hand(count, total, low, high):
    result_low, result_high = wilson_interval(count, total)

    assert (f"{100 * result_low:.1f}%", f"{100 * result_high:.1f}%") == (low, high)


@pytest.mark.parametrize("b, c, expected", [
    (5, 0, 0.03125),
    (4, 0, 0.0625),
    (7, 1, 10 / 256),
    (6, 1, 9 / 128),
    (9, 2, 79 / 2048),
    (8, 2, 67 / 1024),
    (0, 0, 1.0),
])
def test_mid_p_mcnemar_matches_the_values_checked_by_hand_in_either_order(b, c, expected):
    assert mcnemar_mid_p(b, c) == pytest.approx(expected)
    assert mcnemar_mid_p(c, b) == pytest.approx(expected)


def test_exact_mcnemar_is_more_conservative_and_never_goes_above_one():
    assert mcnemar_exact_p(5, 0) == pytest.approx(2 / 32)
    assert mcnemar_exact_p(7, 1) == pytest.approx(18 / 256)
    assert mcnemar_exact_p(9, 2) == pytest.approx(134 / 2048)
    assert mcnemar_exact_p(3, 3) == 1.0
    assert mcnemar_exact_p(0, 0) == 1.0


# Example 3
@pytest.mark.parametrize("runs, expected", [
    ([True, True, False], True),
    ([True, False, False], False),
    ([True, True], True),
    ([True, False], False),
    ([True], True),
    ([False], False),
])
def test_majority_needs_more_than_half_of_the_counted_runs(runs, expected):
    assert majority(runs) is expected


def test_cells_with_three_two_and_one_counted_runs_use_the_majority_and_are_listed_incomplete():
    attempts, scores = [], []
    for sample_id, runs in {"S1": "TFT", "S2": "TF", "S3": "T"}.items():
        for run, letter in enumerate(runs, 1):
            attempt = make_attempt("codex", sample_id, "bug", run, f"r_{sample_id}_{run}")
            attempts.append(attempt)
            scores.append(make_score(attempt, caught=letter == "T", loose_caught=letter == "T"))

    summary = summarize(attempts, set(), scores, SAMPLES, {})

    bug = {c["sample_id"]: (c["runs"], c["caught"]) for c in summary["cells"] if c["version"] == "bug"}
    assert bug == {"S1": (3, True), "S2": (2, False), "S3": (1, True)}
    assert [c["runs_agree"] for c in summary["cells"] if c["version"] == "bug"] == [False, False, None]
    codex = summary["reviewers"]["codex"]
    assert "codex S2 bug (2 of 3 runs)" in codex["incomplete_cells"]
    assert "codex S3 bug (1 of 3 runs)" in codex["incomplete_cells"]
    assert codex["catch"]["text"] == "2 of 3 (67%, 95% CI 21% to 94%)"


def test_last_ok_attempt_in_the_file_counts_and_failed_or_error_attempts_never_do():
    attempts = [
        make_attempt("codex", "S1", "bug", 1, "r_first"),
        make_attempt("codex", "S1", "bug", 1, "r_retry"),
        make_attempt("codex", "S1", "bug", 1, "r_failed", status="unavailable"),
        {"row_id": "S1-bug-codex-2", "review_id": "none", "status": "error", "review": None},
    ]

    counted = counted_attempts(attempts, set())

    assert counted["S1-bug-codex-1"]["review_id"] == "r_retry"
    assert "S1-bug-codex-2" not in counted


def test_thrown_out_attempts_are_ignored_and_can_leave_a_row_with_no_counted_attempt():
    attempts = [
        make_attempt("codex", "S1", "bug", 1, "r_kept"),
        make_attempt("codex", "S1", "bug", 1, "r_thrown_later"),
        make_attempt("codex", "S1", "bug", 2, "r_only"),
    ]

    counted = counted_attempts(attempts, {"r_thrown_later", "r_only"})

    assert counted["S1-bug-codex-1"]["review_id"] == "r_kept"
    assert "S1-bug-codex-2" not in counted


def test_fake_reviewer_models_put_the_dry_run_label_in_the_report_the_charts_and_the_json(tmp_path):
    out = run_report(tmp_path, model_prefix="fake", prices=False)

    text = (out / "results.md").read_text()
    assert text.startswith("# Reviewer experiment results (DRY RUN, fabricated data)\n")
    assert "No prices file was given" in text
    assert "DRY RUN, fabricated data" in (out / "catch_rate.svg").read_text()
    assert "DRY RUN, fabricated data" in (out / "false_alarm_rate.svg").read_text()
    assert json.loads((out / "summary.json").read_text())["dry_run"] is True


# Example 4
def test_missing_scored_file_raises_file_not_found_naming_it_and_writes_no_report(tmp_path):
    write_experiment(tmp_path)
    out = tmp_path / "report"

    with pytest.raises(FileNotFoundError, match="missing.jsonl"):
        main(["--results", str(tmp_path / "results.jsonl"), "--scored", str(tmp_path / "missing.jsonl"),
              "--dataset", str(tmp_path / "dataset"), "--out", str(out)])

    assert not out.exists()


def test_thrown_out_file_that_does_not_exist_means_nothing_was_thrown_out_like_the_runner(tmp_path):
    write_experiment(tmp_path)
    out = tmp_path / "report"

    main(["--results", str(tmp_path / "results.jsonl"), "--scored", str(tmp_path / "scored.jsonl"),
          "--dataset", str(tmp_path / "dataset"), "--out", str(out), "--thrown-out", str(tmp_path / "none.jsonl")])

    summary = json.loads((out / "summary.json").read_text())
    assert summary["reviewers"]["codex"]["catch"]["count"] == 3

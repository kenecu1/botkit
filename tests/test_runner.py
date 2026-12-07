import json
import os
import shutil
import subprocess
from pathlib import Path

from toy_sample import ANSWER, CLEAN_AGES, make_sample

from botkit.experiment import runner
from botkit.experiment.reviewers import REPO_ROOT, make_fake_reviewer
from botkit.experiment.runner import (
    build_prompt,
    make_plan,
    make_review_folder,
    read_jsonl,
    run_experiment,
    write_fake_scores,
)
from botkit.shapes import AgentResult, Review

SECRET_SENTENCE = "An 18 year old is not an adult, because the check uses > instead of >=."


def make_dataset(tmp_path, ids=("S01",)):
    for sample_id in ids:
        make_sample(tmp_path / "data", sample_id=sample_id)
    return str(tmp_path / "data")


def make_repo(tmp_path):
    repo = tmp_path / "repo"
    for name in ("prompts/reviewer.md", "schemas/review.json", "botkit.toml"):
        os.makedirs(repo / os.path.dirname(name), exist_ok=True)
        shutil.copy(os.path.join(REPO_ROOT, name), repo / name)
    return str(repo)


def perfect_fake(dataset):
    return make_fake_reviewer(dataset, catch_rate=1.0, false_alarm_rate=0.0, stray_command_rate=0.0)


def scripted(statuses):
    calls = []

    def reviewer(prompt, model, timeout, out_path, cwd, row):
        status = statuses[min(len(calls), len(statuses) - 1)]
        calls.append(row["row_id"])
        if status != "ok":
            return status, None, None
        result = AgentResult(role="review", model=model, final_text="{}", input_tokens=10, cached_input_tokens=5,
                             output_tokens=3, turns=None, seconds=1.5, exit_code=0,
                             raw_path=os.path.join(out_path, "review_raw.jsonl"))
        return "ok", result, Review(summary="fine", findings=(), bug_count=0)

    reviewer.calls = calls
    return reviewer


def run(dataset, out, fn, **settings):
    settings.setdefault("runs", 1)
    return run_experiment(dataset, str(out), {"fake_a": "fake-model"}, {"fake_a": fn}, **settings)


def test_plan_has_every_combination_exactly_once():
    plan = make_plan(["S01", "S02"], ["codex", "claude"], 3, seed=7)

    combos = {(row["sample_id"], row["version"], row["reviewer"], row["run"]) for row in plan}
    assert len(plan) == 24
    assert len({row["row_id"] for row in plan}) == 24
    assert ("S02", "bug", "claude", 3) in combos
    assert len(combos) == 24


def test_plan_order_depends_only_on_the_seed():
    first = make_plan(["S01", "S02"], ["codex", "claude"], 3, seed=7)

    assert make_plan(["S02", "S01"], ["claude", "codex"], 3, seed=7) == first
    assert make_plan(["S01", "S02"], ["codex", "claude"], 3, seed=8) != first


def test_review_folder_holds_only_the_code_and_visible_tests(tmp_path):
    sample = make_sample(tmp_path / "data")
    folder = str(tmp_path / "r_review")

    diff = make_review_folder(sample, "bug", folder)

    files = sorted(
        os.path.relpath(os.path.join(current, name), folder)
        for current, dirs, names in os.walk(folder) if ".git" not in current.split(os.sep) for name in names
    )
    assert files == ["pyproject.toml", "src/toy/__init__.py", "src/toy/ages.py", "tests/test_ages.py"]
    log = subprocess.run(["git", "log", "--oneline"], cwd=folder, capture_output=True, text=True, check=True)
    assert len(log.stdout.splitlines()) == 1
    assert "+    return age > 18" in diff
    assert "-    raise NotImplementedError" in diff


def test_clean_and_bug_diffs_differ_only_in_the_planted_line(tmp_path):
    sample = make_sample(tmp_path / "data")

    clean = make_review_folder(sample, "clean", str(tmp_path / "r_clean")).splitlines()
    bug = make_review_folder(sample, "bug", str(tmp_path / "r_bug")).splitlines()
    clean = [line for line in clean if not line.startswith("index ")]
    bug = [line for line in bug if not line.startswith("index ")]

    changed = [(a, b) for a, b in zip(clean, bug) if a != b]
    assert len(clean) == len(bug)
    assert changed == [("+    return age >= 18", "+    return age > 18")]


def test_prompt_holds_rules_spec_diff_and_tests_and_a_brief_only_when_given():
    without = build_prompt("RULES", "", "SPEC", "DIFF", "Visible tests: 2 passed")
    with_brief = build_prompt("RULES", "BRIEF", "SPEC", "DIFF", "Visible tests: 2 passed")

    assert without.startswith("RULES\n\n## Spec\n\nSPEC\n\n## Diff\n\n```diff\nDIFF\n```")
    assert without.endswith("## Test output\n\nVisible tests: 2 passed\n")
    assert "## Brief" not in without
    assert "## Brief\n\nBRIEF\n\n## Spec" in with_brief


# Example 1
def test_dry_run_counts_every_row_and_never_shows_the_answer(tmp_path):
    dataset = make_dataset(tmp_path)

    code = run(dataset, tmp_path / "out", perfect_fake(dataset), runs=3)

    rows = read_jsonl(str(tmp_path / "out" / "results.jsonl"))
    assert code == 0
    assert len(rows) == 6
    assert {row["status"] for row in rows} == {"ok"}
    for row in rows:
        prompt = (Path(row["raw_path"]).parent / "prompt.txt").read_text(encoding="utf-8")
        assert "## Diff" in prompt
        assert "Visible tests: 2 passed" in prompt
        assert SECRET_SENTENCE not in prompt
        assert "S01" not in prompt
        assert "test_eighteen_is_adult" not in prompt
        assert not os.path.exists(row["review_dir"])
        assert row["review_id"].startswith("r_")


def test_rerun_skips_rows_already_counted(tmp_path):
    dataset = make_dataset(tmp_path)
    run(dataset, tmp_path / "out", perfect_fake(dataset))
    fn = scripted(["ok"])

    assert run(dataset, tmp_path / "out", fn) == 0
    assert fn.calls == []


def test_thrown_out_review_runs_again_and_the_new_attempt_counts(tmp_path):
    dataset = make_dataset(tmp_path)
    run(dataset, tmp_path / "out", perfect_fake(dataset))
    first = read_jsonl(str(tmp_path / "out" / "results.jsonl"))[0]
    with open(tmp_path / "out" / "thrown_out.jsonl", "w", encoding="utf-8") as thrown:
        thrown.write(json.dumps({"review_id": first["review_id"], "row_id": first["row_id"], "reason": "x"}) + "\n")
    fn = scripted(["ok"])

    assert run(dataset, tmp_path / "out", fn) == 0
    assert fn.calls == [first["row_id"]]
    assert read_jsonl(str(tmp_path / "out" / "results.jsonl"))[-1]["attempt"] == 2


# Example 3
def test_usage_limit_stops_the_run_and_a_rerun_finishes_it(tmp_path):
    dataset = make_dataset(tmp_path)

    code = run(dataset, tmp_path / "out", scripted(["ok", "usage_limit"]))

    statuses = [row["status"] for row in read_jsonl(str(tmp_path / "out" / "results.jsonl"))]
    assert code == 3
    assert statuses == ["ok", "usage_limit"]
    assert run(dataset, tmp_path / "out", scripted(["ok"])) == 0


def test_unavailable_rows_are_retried_until_max_attempts(tmp_path):
    dataset = make_dataset(tmp_path)
    fn = scripted(["unavailable"])

    assert run(dataset, tmp_path / "out", fn, max_attempts=2) == 1
    assert run(dataset, tmp_path / "out", fn, max_attempts=2) == 1
    assert run(dataset, tmp_path / "out", fn, max_attempts=2) == 1
    assert len(fn.calls) == 4


def test_reviewer_crash_stops_the_run_with_an_error_row(tmp_path):
    dataset = make_dataset(tmp_path)

    def crashing(prompt, model, timeout, out_path, cwd, row):
        raise FileNotFoundError("codex")

    code = run(dataset, tmp_path / "out", crashing)

    rows = read_jsonl(str(tmp_path / "out" / "results.jsonl"))
    assert code == 4
    assert [row["status"] for row in rows] == ["error"]
    assert "codex" in rows[0]["error"]


# Example 4
def test_changed_reviewer_prompt_refuses_to_continue(tmp_path, capsys):
    dataset = make_dataset(tmp_path)
    repo = make_repo(tmp_path)
    run(dataset, tmp_path / "out", scripted(["ok"]), repo=repo, limit=1)
    with open(os.path.join(repo, "prompts", "reviewer.md"), "a", encoding="utf-8") as rules:
        rules.write("\nOne more rule.\n")

    code = run(dataset, tmp_path / "out", scripted(["ok"]), repo=repo)

    assert code == 2
    assert "reviewer_prompt_sha256 changed" in capsys.readouterr().out


def test_edited_sample_refuses_to_continue(tmp_path, capsys):
    dataset = make_dataset(tmp_path)
    run(dataset, tmp_path / "out", scripted(["ok"]), limit=1)
    with open(os.path.join(dataset, "S01", "spec.md"), "a", encoding="utf-8") as spec:
        spec.write("A late edit.\n")

    assert run(dataset, tmp_path / "out", scripted(["ok"])) == 2
    assert "dataset_sha256 changed" in capsys.readouterr().out


def test_tool_version_change_is_refused_unless_allowed(tmp_path, monkeypatch):
    dataset = make_dataset(tmp_path)
    monkeypatch.setattr(runner, "tool_versions", lambda names: {"fake_a": "1.0"})
    run(dataset, tmp_path / "out", scripted(["ok"]), limit=1)
    monkeypatch.setattr(runner, "tool_versions", lambda names: {"fake_a": "2.0"})

    assert run(dataset, tmp_path / "out", scripted(["ok"])) == 2
    assert run(dataset, tmp_path / "out", scripted(["ok"]), allow_version_change=True) == 0
    meta = json.loads((tmp_path / "out" / "run_meta.json").read_text(encoding="utf-8"))
    assert meta["tool_versions"] == {"fake_a": "2.0"}
    assert meta["tool_version_changes"][0]["to"] == {"fake_a": "2.0"}


def test_invalid_sample_refuses_before_any_review(tmp_path):
    bug = CLEAN_AGES.replace("must not be negative", "must not be below zero")
    make_sample(tmp_path / "data", bug=bug, answer=ANSWER.replace("= 8", "= 7"))
    fn = scripted(["ok"])

    assert run(str(tmp_path / "data"), tmp_path / "out", fn) == 2
    assert fn.calls == []
    assert not os.path.exists(tmp_path / "out" / "results.jsonl")


def test_fake_scores_follow_the_scorer_contract(tmp_path):
    dataset = make_dataset(tmp_path)
    run(dataset, tmp_path / "out", perfect_fake(dataset), runs=2)

    count = write_fake_scores(str(tmp_path / "out"))

    scored = read_jsonl(str(tmp_path / "out" / "scored.jsonl"))
    assert count == 4
    for line in scored:
        assert set(line) == {"review_id", "row_id", "sample_id", "version", "reviewer", "run", "caught",
                             "loose_caught", "other_bug_findings", "false_alarm", "judge_minutes"}
        if line["version"] == "bug":
            assert line["caught"] is True
            assert line["false_alarm"] is None
        else:
            assert line["caught"] is None
            assert line["false_alarm"] is False


def test_command_line_dry_run_end_to_end(tmp_path, capsys):
    dataset = make_dataset(tmp_path)
    out = str(tmp_path / "out")

    assert runner.main(["--dataset", dataset, "--out", out, "--fake", "--runs", "1"]) == 0
    assert runner.main(["--dataset", dataset, "--out", out, "--fake-scores"]) == 0
    assert len(read_jsonl(os.path.join(out, "scored.jsonl"))) == 4
    assert "4 of 4 reviews counted" in capsys.readouterr().out

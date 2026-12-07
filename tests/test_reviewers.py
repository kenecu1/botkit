import json
import os
import subprocess
import sys
import types

from toy_sample import make_sample

import botkit
from botkit.experiment.reviewers import (
    claude_reviewer,
    codex_reviewer,
    make_fake_reviewer,
    review_from_data,
)
from botkit.shapes import AgentResult, Finding, Review

FINDING = {"file": "src/a.py", "line_start": 3, "line_end": 4, "severity": "bug", "claim": "c", "evidence": "e"}
ROW = {"row_id": "S01-bug-claude-1", "sample_id": "S01", "version": "bug", "reviewer": "claude", "run": 1,
       "attempt": 1}


def claude_stream(data, is_error=False, extra_text=""):
    events = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read",
                                                       "input": {"file_path": "src/a.py"}}]}},
        {"type": "result", "subtype": "success", "is_error": is_error, "num_turns": 4,
         "result": extra_text or json.dumps(data),
         "usage": {"input_tokens": 7, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 3000,
                   "output_tokens": 250},
         "modelUsage": {"claude-opus-5-5": {"inputTokens": 7}}},
    ]
    if data is not None:
        events[-1]["structured_output"] = data
    return "".join(json.dumps(event) + "\n" for event in events)


def fake_runner(exit_code, stdout, calls):
    def runner(args, *, stdin, cwd, env, timeout):
        calls.append({"args": args, "stdin": stdin, "cwd": cwd, "env": env, "timeout": timeout})
        return exit_code, stdout
    return runner


def test_review_data_becomes_a_review_with_its_bug_count():
    data = {"summary": "s", "findings": [FINDING, {**FINDING, "severity": "risk"}]}

    review = review_from_data(data)

    assert review == Review(summary="s", findings=(Finding(**FINDING), Finding(**{**FINDING, "severity": "risk"})),
                            bug_count=1)


def test_zero_findings_is_a_valid_review():
    assert review_from_data({"summary": "s", "findings": []}) == Review(summary="s", findings=(), bug_count=0)


def test_review_data_with_a_missing_or_wrong_field_is_rejected():
    assert review_from_data({"findings": []}) is None
    assert review_from_data({"summary": "s", "findings": [{**FINDING, "severity": "nit"}]}) is None
    assert review_from_data({"summary": "s", "findings": [{**FINDING, "line_start": True}]}) is None
    assert review_from_data({"summary": "s", "findings": [{**FINDING, "claim": None}]}) is None
    assert review_from_data(["not", "a", "dict"]) is None


# Example 1
def test_claude_review_reads_structured_output_tokens_and_model(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    calls = []
    data = {"summary": "one bug", "findings": [FINDING]}

    status, result, review = claude_reviewer("PROMPT", "claude-opus-5-5", 60, str(tmp_path / "raw"), "/tmp/r_x",
                                             ROW, runner=fake_runner(0, claude_stream(data), calls))

    assert status == "ok"
    assert review.bug_count == 1
    assert result.model == "claude-opus-5-5"
    assert (result.input_tokens, result.cached_input_tokens, result.output_tokens) == (4007, 3000, 250)
    assert result.turns == 4
    assert result.raw_path == str(tmp_path / "raw" / "review_raw.jsonl")
    assert os.path.isfile(tmp_path / "raw" / "review.json")
    assert calls[0]["stdin"] == "PROMPT"
    assert calls[0]["cwd"] == "/tmp/r_x"
    assert "ANTHROPIC_API_KEY" not in calls[0]["env"]
    args = calls[0]["args"]
    assert args[:4] == ["claude", "-p", "--model", "claude-opus-5-5"]
    assert args[args.index("--tools") + 1] == "Read"
    assert args[args.index("--output-format") + 1] == "stream-json"
    assert json.loads(args[args.index("--json-schema") + 1])["required"] == ["summary", "findings"]


def test_claude_review_falls_back_to_result_text_when_there_is_no_structured_output(tmp_path):
    data = {"summary": "clean", "findings": []}
    stream = claude_stream(None, extra_text=json.dumps(data))

    status, _result, review = claude_reviewer("P", "m", 60, str(tmp_path), "/tmp", ROW,
                                              runner=fake_runner(0, stream, []))

    assert status == "ok"
    assert review == Review(summary="clean", findings=(), bug_count=0)


def test_claude_usage_limit_is_its_own_status(tmp_path):
    stream = claude_stream(None, is_error=True, extra_text="Usage limit reached, try again at 4am")

    outcome = claude_reviewer("P", "m", 60, str(tmp_path), "/tmp", ROW, runner=fake_runner(1, stream, []))

    assert outcome == ("usage_limit", None, None)
    assert "Usage limit" in (tmp_path / "review_raw.jsonl").read_text(encoding="utf-8")


def test_claude_crash_or_broken_output_is_unavailable(tmp_path):
    crash = claude_reviewer("P", "m", 60, str(tmp_path / "a"), "/tmp", ROW, runner=fake_runner(1, "boom", []))
    broken = claude_reviewer("P", "m", 60, str(tmp_path / "b"), "/tmp", ROW,
                             runner=fake_runner(0, claude_stream({"summary": 3}), []))

    assert crash == ("unavailable", None, None)
    assert broken == ("unavailable", None, None)


def test_claude_timeout_is_unavailable_and_keeps_partial_output(tmp_path):
    def slow(args, *, stdin, cwd, env, timeout):
        raise subprocess.TimeoutExpired(args, timeout, output="partial line\n")

    outcome = claude_reviewer("P", "m", 60, str(tmp_path), "/tmp", ROW, runner=slow)

    assert outcome == ("unavailable", None, None)
    assert (tmp_path / "review_raw.jsonl").read_text(encoding="utf-8") == "partial line\n"


def install_fake_agents(monkeypatch, review_fn):
    module = types.ModuleType("botkit.agents")

    class UsageLimitError(Exception):
        pass

    module.UsageLimitError = UsageLimitError
    module.review = review_fn
    monkeypatch.setitem(sys.modules, "botkit.agents", module)
    monkeypatch.setattr(botkit, "agents", module, raising=False)
    return module


def test_codex_reviewer_maps_agents_review_outcomes(tmp_path, monkeypatch):
    result = AgentResult(role="review", model="gpt", final_text=None, input_tokens=1, cached_input_tokens=0,
                         output_tokens=1, turns=None, seconds=1.0, exit_code=0, raw_path="x")
    review = Review(summary="s", findings=(), bug_count=0)
    seen = []

    def ok_review(prompt, model, timeout, out_path, cwd):
        seen.append(cwd)
        return result, review

    install_fake_agents(monkeypatch, ok_review)
    assert codex_reviewer("P", "gpt", 60, str(tmp_path), "/tmp/r_y", ROW) == ("ok", result, review)
    assert seen == ["/tmp/r_y"]

    install_fake_agents(monkeypatch, lambda *args: None)
    assert codex_reviewer("P", "gpt", 60, str(tmp_path), "/tmp", ROW) == ("unavailable", None, None)

    def limited(*args):
        raise module.UsageLimitError("review usage limit")

    module = install_fake_agents(monkeypatch, limited)
    assert codex_reviewer("P", "gpt", 60, str(tmp_path), "/tmp", ROW) == ("usage_limit", None, None)


def test_fake_reviewer_is_repeatable_and_writes_its_truth(tmp_path):
    make_sample(tmp_path / "data")
    fake = make_fake_reviewer(str(tmp_path / "data"), catch_rate=1.0, false_alarm_rate=1.0, stray_command_rate=1.0)
    bug_row = {**ROW, "version": "bug"}
    clean_row = {**ROW, "row_id": "S01-clean-claude-1", "version": "clean"}

    first = fake("P", "m", 60, str(tmp_path / "one"), "/tmp", bug_row)
    second = fake("P", "m", 60, str(tmp_path / "two"), "/tmp", bug_row)
    clean = fake("P", "m", 60, str(tmp_path / "three"), "/tmp", clean_row)

    assert first[2] == second[2]
    assert first[2].findings[0].line_start == 8
    assert json.loads((tmp_path / "one" / "fake_truth.json").read_text())["caught"] is True
    assert json.loads((tmp_path / "three" / "fake_truth.json").read_text())["false_alarm"] is True
    assert clean[2].bug_count == 1
    assert "python3 -c" in (tmp_path / "one" / "review_raw.jsonl").read_text(encoding="utf-8")

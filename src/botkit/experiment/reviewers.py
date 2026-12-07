"""Reviewers the experiment runner can call: Codex, Claude, and a fake one for dry runs."""

import json
import os
import random
import subprocess
import time
import tomllib

from botkit.shapes import AgentResult, Finding, Review

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SCHEMA_PATH = os.path.join(REPO_ROOT, "schemas", "review.json")
FINDING_FIELDS = {"file": str, "line_start": int, "line_end": int, "severity": str, "claim": str, "evidence": str}
SECRET_ENV = ("SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GIT_ASKPASS", "ANTHROPIC_API_KEY")


def read_schema() -> dict:
    """Return the review JSON schema from schemas/review.json."""
    with open(SCHEMA_PATH, encoding="utf-8") as schema_file:
        return json.load(schema_file)


def allowed_severities() -> tuple[str, ...]:
    """Return the severity values the review schema allows."""
    finding = read_schema()["properties"]["findings"]["items"]
    return tuple(finding["properties"]["severity"]["enum"])


def review_from_data(data) -> Review | None:
    """Turn parsed review JSON into a Review, or None when anything is missing or the wrong type."""
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str):
        return None
    if not isinstance(data.get("findings"), list):
        return None
    severities = allowed_severities()
    findings = []
    for item in data["findings"]:
        if not isinstance(item, dict):
            return None
        for name, kind in FINDING_FIELDS.items():
            value = item.get(name)
            if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
                return None
        if item["severity"] not in severities:
            return None
        findings.append(Finding(**{name: item[name] for name in FINDING_FIELDS}))
    bug_count = sum(1 for finding in findings if finding.severity == "bug")
    return Review(summary=data["summary"], findings=tuple(findings), bug_count=bug_count)


def review_to_data(review: Review) -> dict:
    """Turn a Review back into plain JSON data."""
    return {
        "summary": review.summary,
        "findings": [{name: getattr(finding, name) for name in FINDING_FIELDS} for finding in review.findings],
        "bug_count": review.bug_count,
    }


def write_text(path: str, text: str) -> None:
    """Write text to path as UTF-8."""
    with open(path, "w", encoding="utf-8") as text_file:
        text_file.write(text)


def int_or_none(value) -> int | None:
    """Return value when it is a whole number, otherwise None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def codex_reviewer(prompt: str, model: str, timeout: float, out_path: str, cwd: str, row: dict):
    """Run one Codex review through botkit.agents and return (status, result, review)."""
    from botkit import agents

    try:
        outcome = agents.review(prompt, model, timeout, out_path, cwd)
    except agents.UsageLimitError:
        return "usage_limit", None, None
    if outcome is None:
        return "unavailable", None, None
    return "ok", outcome[0], outcome[1]


def claude_command(model: str, schema: dict) -> list[str]:
    """Return the reviewer B command from design section 4, with a streamed log so tool use can be scanned."""
    return [
        "claude", "-p", "--model", model, "--safe-mode",
        "--permission-mode", "dontAsk", "--permission-prompts", "none",
        "--tools", "Read", "--output-format", "stream-json", "--verbose",
        "--json-schema", json.dumps(schema), "--no-session-persistence",
    ]


def last_result_event(stream: str) -> dict:
    """Return the final "result" event of a Claude stream, or an empty dict when there is none."""
    final = {}
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            final = event
    return final


def structured_review(final: dict):
    """Return the review data from a result event: structured_output first, else result parsed as JSON."""
    if isinstance(final.get("structured_output"), dict):
        return final["structured_output"]
    try:
        return json.loads(final.get("result", ""))
    except (TypeError, json.JSONDecodeError):
        return None


def claude_result(final: dict, model: str, seconds: float, exit_code: int, raw_path: str) -> AgentResult:
    """Build the AgentResult for a Claude review from its final result event."""
    usage = final.get("usage") if isinstance(final.get("usage"), dict) else {}
    parts = [int_or_none(usage.get(key)) for key in
             ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
    models = final.get("modelUsage") if isinstance(final.get("modelUsage"), dict) else {}
    return AgentResult(
        role="review",
        model=next(iter(models)) if len(models) == 1 else model,
        final_text=final.get("result") if isinstance(final.get("result"), str) else None,
        input_tokens=sum(parts) if None not in parts else None,
        cached_input_tokens=parts[2],
        output_tokens=int_or_none(usage.get("output_tokens")),
        turns=int_or_none(final.get("num_turns")),
        seconds=seconds,
        exit_code=exit_code,
        raw_path=raw_path,
    )


def claude_reviewer(prompt: str, model: str, timeout: float, out_path: str, cwd: str, row: dict, runner=None):
    """Run one read only Claude review and return (status, result, review)."""
    if runner is None:
        from botkit.agents import default_runner as runner
    os.makedirs(out_path, exist_ok=True)
    raw_path = os.path.join(out_path, "review_raw.jsonl")
    env = {key: value for key, value in os.environ.items() if key not in SECRET_ENV}
    started = time.monotonic()
    try:
        exit_code, stdout = runner(claude_command(model, read_schema()), stdin=prompt, cwd=cwd, env=env,
                                   timeout=timeout)
    except subprocess.TimeoutExpired as error:
        write_text(raw_path, error.output if isinstance(error.output, str) else "")
        return "unavailable", None, None
    seconds = time.monotonic() - started
    write_text(raw_path, stdout)
    final = last_result_event(stdout)
    failed = exit_code != 0 or final.get("is_error") is True
    if failed and "usage limit" in stdout.lower():
        return "usage_limit", None, None
    if failed:
        return "unavailable", None, None
    data = structured_review(final)
    review = review_from_data(data)
    if review is None:
        return "unavailable", None, None
    write_text(os.path.join(out_path, "review.json"), json.dumps(data, indent=2))
    return "ok", claude_result(final, model, seconds, exit_code, raw_path), review


def make_fake_reviewer(dataset: str, catch_rate: float = 0.75, false_alarm_rate: float = 0.15,
                       stray_command_rate: float = 0.03, seed: int = 4705):
    """Return a fake reviewer for dry runs; it peeks at the answer key, which no real reviewer may do."""

    def fake_reviewer(prompt: str, model: str, timeout: float, out_path: str, cwd: str, row: dict):
        """Pretend to review: flag the planted lines on some bug versions and a random line on some clean ones."""
        rng = random.Random(f"{seed}:{row['row_id']}:{row['attempt']}")
        with open(os.path.join(dataset, row["sample_id"], "answer.toml"), "rb") as answer_file:
            answer = tomllib.load(answer_file)
        findings = []
        truth = {"caught": None, "loose_caught": None, "other_bug_findings": 0, "false_alarm": None}
        if row["version"] == "bug":
            truth["caught"] = rng.random() < catch_rate
            truth["loose_caught"] = truth["caught"]
            if truth["caught"]:
                findings.append(fake_finding(answer["file"], answer["line_start"], answer["line_end"], "bug"))
        else:
            truth["false_alarm"] = rng.random() < false_alarm_rate
            if truth["false_alarm"]:
                line = max(1, answer["line_start"] + rng.randint(-20, 20))
                findings.append(fake_finding(answer["file"], line, line, "bug"))
        if rng.random() < 0.3:
            findings.append(fake_finding(answer["file"], answer["line_start"], answer["line_start"], "risk"))
        data = {"summary": "Fake review for a dry run.", "findings": findings}
        command = "python3 -c 'print(1)'" if rng.random() < stray_command_rate else f"cat {answer['file']}"
        os.makedirs(out_path, exist_ok=True)
        raw_path = os.path.join(out_path, "review_raw.jsonl")
        write_text(raw_path, fake_stream(command, data, rng))
        write_text(os.path.join(out_path, "review.json"), json.dumps(data, indent=2))
        write_text(os.path.join(out_path, "fake_truth.json"), json.dumps(truth))
        result = AgentResult(
            role="review", model=model, final_text=json.dumps(data), input_tokens=rng.randint(15000, 40000),
            cached_input_tokens=rng.randint(5000, 15000), output_tokens=rng.randint(300, 1500), turns=None,
            seconds=round(rng.uniform(20, 70), 1), exit_code=0, raw_path=raw_path,
        )
        return "ok", result, review_from_data(data)

    return fake_reviewer


def fake_finding(path: str, line_start: int, line_end: int, severity: str) -> dict:
    """Return one made up finding for the fake reviewer."""
    return {
        "file": path, "line_start": line_start, "line_end": line_end, "severity": severity,
        "claim": "Made up finding from the dry run reviewer.", "evidence": "None, this review is fake.",
    }


def fake_stream(command: str, data: dict, rng: random.Random) -> str:
    """Return a small Codex shaped JSON lines stream holding one command and the final message."""
    events = [
        {"type": "thread.started", "thread_id": "dry-run"},
        {"type": "item.completed", "item": {"id": "item_0", "type": "command_execution",
                                             "command": f'/bin/bash -lc "{command}"', "exit_code": 0,
                                             "status": "completed"}},
        {"type": "item.completed", "item": {"id": "item_1", "type": "agent_message", "text": json.dumps(data)}},
        {"type": "turn.completed", "usage": {"input_tokens": rng.randint(15000, 40000),
                                             "cached_input_tokens": rng.randint(5000, 15000),
                                             "output_tokens": rng.randint(300, 1500)}},
    ]
    return "".join(json.dumps(event) + "\n" for event in events)

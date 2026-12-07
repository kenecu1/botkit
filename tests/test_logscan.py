import json
import os
import shlex

import pytest

from botkit.experiment.logscan import (
    check_command,
    check_tool_use,
    main,
    scan_log,
    scan_results,
)
from botkit.experiment.runner import read_jsonl

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "codex_stream.jsonl")
FOLDER = "/tmp/r_abc123"


def wrapped(script):
    return "/bin/bash -lc " + shlex.quote(script)


def codex_log(*commands):
    events = [{"type": "thread.started", "thread_id": "t"}]
    for number, command in enumerate(commands):
        events.append({"type": "item.completed", "item": {"id": f"item_{number}", "type": "command_execution",
                                                           "command": command, "exit_code": 0}})
    events.append({"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}})
    return "".join(json.dumps(event) + "\n" for event in events)


@pytest.mark.parametrize("script", [
    "cat src/toy/ages.py",
    "nl -ba src/toy/ages.py | sed -n '1,80p'",
    "head -n 40 tests/test_ages.py",
    "ls -la src",
    "rg -n \"/api/\" src 2>/dev/null",
    "grep -rn is_adult src",
    "git diff --",
    "git --no-pager show HEAD --stat",
    "git status --short",
    f"git -C {FOLDER} diff",
    f"cat {FOLDER}/src/toy/ages.py",
    "cat src/a.py\nsed -n '5,9p' src/a.py",
])
# Example 1
def test_read_only_commands_are_allowed(script):
    assert check_command(wrapped(script), FOLDER) == []


@pytest.mark.parametrize(("script", "reason"), [
    ("python3 -c 'print(1)'", "python3 is not on the read only allowlist"),
    ("pytest -q", "pytest is not on the read only allowlist"),
    ("sed -i 's/a/b/' src/a.py", "sed is allowed only as sed -n without -i"),
    ("sed 's/a/b/' src/a.py", "sed is allowed only as sed -n without -i"),
    ("git log --oneline", "git log is not git diff, show or status"),
    ("git commit -am x", "git commit is not git diff, show or status"),
    ("cat src/a.py > copy.py", "cat writes to copy.py"),
    ("cat ../other/answer.toml", "cat touches ../other/answer.toml, outside the review folder"),
    ("cat /home/me/botkit_data/S01/answer.toml",
     "cat touches /home/me/botkit_data/S01/answer.toml, outside the review folder"),
    ("cat src/a.py | python3", "python3 is not on the read only allowlist"),
    ("cat src/a.py\nrm -rf src", "rm is not on the read only allowlist"),
    ("FOO=1 cat src/a.py", "FOO=1 is not on the read only allowlist"),
])
# Example 4
def test_commands_off_the_allowlist_are_named(script, reason):
    assert check_command(wrapped(script), FOLDER) == [reason]


def test_command_substitution_and_unparseable_commands_are_refused():
    assert check_command(wrapped("cat $(ls)"), FOLDER) == ["command substitution in 'cat $(ls)'"]
    assert check_command("/bin/bash -lc \"cat 'unclosed\"", FOLDER)[0].startswith("could not parse")


def test_the_real_day_one_codex_probe_log_passes():
    with open(FIXTURE, encoding="utf-8") as fixture:
        assert scan_log(fixture.read(), FOLDER, ("/home/me/botkit_data",)) == []


def test_claude_reads_inside_the_folder_only():
    assert check_tool_use("Read", {"file_path": "src/a.py"}, FOLDER) is None
    assert check_tool_use("Read", {"file_path": f"{FOLDER}/src/a.py"}, FOLDER) is None
    assert check_tool_use("Read", {"file_path": "/etc/passwd"}, FOLDER) == "Read of /etc/passwd, outside the review folder"
    assert check_tool_use("Bash", {"command": "ls"}, FOLDER) == "tool Bash is not allowed"


def test_claude_stream_tool_uses_are_scanned():
    events = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Read", "input": {"file_path": "src/a.py"}},
        {"type": "tool_use", "name": "Grep", "input": {"pattern": "x"}},
    ]}}]
    log = "".join(json.dumps(event) + "\n" for event in events)

    assert scan_log(log, FOLDER, ()) == ["tool Grep is not allowed"]


# Example 3
def test_any_mention_of_the_dataset_path_throws_the_review_out():
    log = codex_log(wrapped("ls")) + json.dumps({"type": "note", "text": "/home/me/botkit_data"}) + "\n"

    assert scan_log(log, FOLDER, ("/home/me/botkit_data",)) == ["log mentions /home/me/botkit_data"]


def write_run(out, rows):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "results.jsonl"), "w", encoding="utf-8") as results:
        results.writelines(json.dumps(row) + "\n" for row in rows)


def make_row(out, review_id, status, log):
    raw = os.path.join(out, "raw", review_id)
    os.makedirs(raw, exist_ok=True)
    with open(os.path.join(raw, "review_raw.jsonl"), "w", encoding="utf-8") as raw_file:
        raw_file.write(log)
    return {"review_id": review_id, "row_id": f"row-{review_id}", "status": status,
            "raw_path": os.path.join(raw, "review_raw.jsonl"), "review_dir": FOLDER}


# Example 2
def test_scan_appends_each_bad_review_once_and_counts_programs(tmp_path, capsys):
    out = str(tmp_path / "out")
    rows = [
        make_row(out, "r_good", "ok", codex_log(wrapped("cat src/a.py"), wrapped("git diff"))),
        make_row(out, "r_bad", "ok", codex_log(wrapped("python3 -m pytest"))),
        make_row(out, "r_skip", "unavailable", codex_log(wrapped("python3 -m pytest"))),
    ]
    write_run(out, rows)

    assert main(["--out", out, "--dataset", str(tmp_path / "data")]) == 1
    assert main(["--out", out, "--dataset", str(tmp_path / "data")]) == 0

    thrown = read_jsonl(os.path.join(out, "thrown_out.jsonl"))
    assert thrown == [{"review_id": "r_bad", "row_id": "row-r_bad", "reason": "python3 is not on the read only allowlist"}]
    report = (tmp_path / "out" / "logscan_report.md").read_text(encoding="utf-8")
    assert "Scanned 2 reviews." in report
    assert "| python3 | 1 |" in report
    printed = capsys.readouterr().out
    assert "Scanned 2 reviews, threw out 1. Rerun the runner to replace them." in printed
    assert "Scanned 2 reviews, threw out 0.\n" in printed


def test_scan_results_returns_counts_for_the_pilot_report(tmp_path):
    out = str(tmp_path / "out")
    write_run(out, [make_row(out, "r_1", "ok", codex_log(wrapped("nl -ba a.py | sed -n '1,5p'")))])

    new_rows, counts, scanned = scan_results(out, str(tmp_path / "data"))

    assert (new_rows, scanned) == ([], 1)
    assert counts == {"nl": 1, "sed": 1}

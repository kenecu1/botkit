import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from botkit import agents, sandbox
from botkit.pipeline import main, run_ticket
from botkit.shapes import Review, Verdict

FIXTURES = Path(__file__).parent / "fixtures"
INSTALL = Path(__file__).resolve().parents[1]
TICKET = "T900-demo"
TEST_CMD = f"{shlex.quote(sys.executable)} -m pytest -q -p no:cacheprovider"
GOOD_CODE = "def double(x):\n    return x * 2\n"
BAD_CODE = "def double(x):\n    return x + 2\n"
BUILDER_TEXT = "BUILDER FINAL TEXT, never shown to the reviewer"
REVIEW_JSON = {"summary": "Looks right.", "findings": []}


def git(path, *args):
    return subprocess.run(
        ["git", "-C", str(path), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def commit(path, message):
    git(path, "add", "-A")
    git(path, "-c", "user.name=Test", "-c", "user.email=test@example.com",
        "commit", "-q", "-m", message)


def ticket_toml(base, by_hand=False):
    return (
        f'base = "{base}"\n'
        f"test_cmd = {json.dumps(TEST_CMD)}\n"
        'acceptance = ["tests/test_demo.py"]\n'
        'touches = ["src/demo.py"]\n'
        f"by_hand = {'true' if by_hand else 'false'}\n"
    )


def make_repo(root, by_hand=False, base=None):
    """A small repo with one ticket. Base is the commit that holds its tests."""
    repo = root / "demo_repo"
    ticket = repo / "tickets" / TICKET
    ticket.mkdir(parents=True)
    (repo / "tests").mkdir()
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text("__pycache__/\n")
    (repo / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["src"]\n')
    (repo / "tests" / "test_demo.py").write_text(
        "from demo import double\n\n\ndef test_double():\n    assert double(3) == 6\n"
    )
    (ticket / "brief.md").write_text("# Brief: demo\nBRIEF MARKER\n")
    (ticket / "spec.md").write_text("# Spec: demo\nSPEC MARKER\n")
    (ticket / "ticket.toml").write_text(ticket_toml(""))
    commit(repo, "tests and ticket")
    (ticket / "ticket.toml").write_text(ticket_toml(base or git(repo, "rev-parse", "HEAD"), by_hand))
    commit(repo, "set base")
    return repo


def claude_stdout():
    data = json.loads((FIXTURES / "claude_ok.json").read_text())
    data["result"] = BUILDER_TEXT
    return json.dumps(data)


class FakeRunner:
    """Stands in for both CLIs. Never starts a model."""

    def __init__(self, build=None, build_exit=0, build_stdout=None, build_raises=None):
        self.build = build
        self.build_exit = build_exit
        self.build_stdout = build_stdout
        self.build_raises = build_raises
        self.calls = []

    def __call__(self, args, *, stdin, cwd, env, timeout):
        self.calls.append({"args": list(args), "stdin": stdin, "cwd": cwd, "timeout": timeout})
        if args[0] == "claude":
            if self.build is not None:
                self.build(Path(cwd))
            if self.build_raises is not None:
                raise self.build_raises
            stdout = self.build_stdout if self.build_stdout is not None else claude_stdout()
            return self.build_exit, stdout
        if args[0] == "codex":
            Path(args[args.index("-o") + 1]).write_text(json.dumps(REVIEW_JSON))
            return 0, (FIXTURES / "codex_stream.jsonl").read_text()
        raise AssertionError(f"unexpected command: {args[0]}")

    def calls_to(self, name):
        return [c for c in self.calls if c["args"][0] == name]


def writes(code):
    def action(clone):
        (clone / "src").mkdir(exist_ok=True)
        (clone / "src" / "demo.py").write_text(code)
    return action


def commits(clone):
    writes(GOOD_CODE)(clone)
    commit(clone, "bot commit")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """No real ~/.botkit, and any real claude or codex call hits a stub that exits 97."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("claude", "codex"):
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\necho 'real CLI called in a test' >&2\nexit 97\n")
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return home


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path)


def run_main(repo, monkeypatch, runner, argv=None):
    monkeypatch.setattr(agents, "default_runner", runner)
    monkeypatch.chdir(repo)
    return main(argv if argv is not None else ["run", TICKET])


def run_folders(home, repo):
    return sorted((home / ".botkit" / "runs" / repo.name / TICKET).glob("*"))


def only_verdict(home, repo):
    [run] = run_folders(home, repo)
    return run, json.loads((run / "verdict.json").read_text())


# Example 1
def test_correct_build_passes_with_review_files_and_exit_0(repo, tmp_path, monkeypatch, capsys, home):
    fake = FakeRunner(build=writes(GOOD_CODE))
    runs_root = tmp_path / "runs"

    verdict = run_ticket(str(repo), TICKET, str(runs_root), runner=fake)

    assert isinstance(verdict, Verdict)
    assert verdict.ticket_name == TICKET
    assert verdict.outcome == "PASS"
    assert verdict.reason is None
    assert verdict.guard_problems == ()
    assert verdict.tests_changed == ()
    assert verdict.tests_passed is True
    assert verdict.review == Review(summary="Looks right.", findings=(), bug_count=0)
    assert isinstance(verdict.seconds, float) and verdict.seconds >= 0

    [run] = list((runs_root / repo.name / TICKET).iterdir())
    for name in ("change.patch", "tests.txt", "verdict.json", "report.md"):
        assert (run / name).is_file()
    assert (run / "clone").is_dir()

    # Builder prompt and rules file (brief Inputs)
    [build_call] = fake.calls_to("claude")
    assert build_call["stdin"] == (
        f"Build ticket {TICKET}. Read tickets/{TICKET}/spec.md, tickets/{TICKET}/brief.md, tests/test_demo.py.\n"
        "Change only src/demo.py.\n"
        f"Test command: {TEST_CMD}\n"
    )
    args = build_call["args"]
    assert args[args.index("--append-system-prompt-file") + 1] == str(INSTALL / "prompts" / "builder_rules.md")
    assert Path(build_call["cwd"]) == run / "clone"

    # Reviewer prompt (brief Inputs)
    [review_call] = fake.calls_to("codex")
    reviewer_md = (INSTALL / "prompts" / "reviewer.md").read_text()
    prompt = review_call["stdin"]
    assert prompt.startswith(reviewer_md)
    rest = prompt[len(reviewer_md):]
    positions = [rest.index(h) for h in ("## Brief\n", "## Spec\n", "## Patch\n", "## Test output\n")]
    assert positions == sorted(positions)
    assert "BRIEF MARKER" in rest and "SPEC MARKER" in rest
    assert (run / "change.patch").read_text() in rest
    assert (run / "tests.txt").read_text() in rest
    assert BUILDER_TEXT not in prompt
    assert Path(review_call["cwd"]) == run / "clone"

    # main: exit 0, prints the run folder and the outcome
    code = run_main(repo, monkeypatch, FakeRunner(build=writes(GOOD_CODE)))

    [main_run] = run_folders(home, repo)
    assert code == 0
    assert capsys.readouterr().out.splitlines() == [str(main_run), "PASS"]


# Example 2
def test_bot_commit_in_clone_is_violation_with_no_tests_or_patch(repo, monkeypatch, home):
    fake = FakeRunner(build=commits)

    code = run_main(repo, monkeypatch, fake)

    run, verdict = only_verdict(home, repo)
    assert code == 2
    assert verdict["outcome"] == "VIOLATION"
    assert verdict["guard_problems"]
    assert (run / "guard.json").is_file()
    assert not (run / "tests.txt").exists()
    assert not (run / "change.patch").exists()
    assert fake.calls_to("codex") == []


# Example 3
def test_failing_code_is_fail_with_patch_kept_and_no_review(repo, monkeypatch, home):
    fake = FakeRunner(build=writes(BAD_CODE))

    code = run_main(repo, monkeypatch, fake)

    run, verdict = only_verdict(home, repo)
    assert code == 1
    assert verdict["outcome"] == "FAIL"
    assert verdict["tests_passed"] is False
    assert verdict["review"] is None
    assert "x + 2" in (run / "change.patch").read_text()
    assert (run / "tests.txt").is_file()
    assert fake.calls_to("codex") == []


# Example 4
def test_builder_changes_nothing_is_error_saying_no_change(repo, monkeypatch, home):
    fake = FakeRunner()

    code = run_main(repo, monkeypatch, fake)

    run, verdict = only_verdict(home, repo)
    assert code == 3
    assert verdict["outcome"] == "ERROR"
    assert "no change" in verdict["reason"]
    assert not (run / "change.patch").exists()
    assert not (run / "tests.txt").exists()


# Example 4
def test_builder_timeout_is_error_exit_3(repo, monkeypatch, home):
    fake = FakeRunner(build_raises=subprocess.TimeoutExpired(["claude"], 1200))

    code = run_main(repo, monkeypatch, fake)

    run, verdict = only_verdict(home, repo)
    assert code == 3
    assert verdict["outcome"] == "ERROR"
    assert "timed out" in verdict["reason"]
    assert (run / "report.md").is_file()


# Example 5
def test_by_hand_ticket_is_refused_with_no_run_folder_and_exit_4(tmp_path, monkeypatch, capsys, home):
    repo = make_repo(tmp_path, by_hand=True)
    fake = FakeRunner(build=writes(GOOD_CODE))
    runs_root = tmp_path / "runs"

    with pytest.raises(ValueError, match="by_hand") as err:
        run_ticket(str(repo), TICKET, str(runs_root), runner=fake)

    assert TICKET in str(err.value)
    assert not runs_root.exists()

    code = run_main(repo, monkeypatch, fake)

    assert code == 4
    assert TICKET in capsys.readouterr().err
    assert not (home / ".botkit" / "runs").exists()
    assert fake.calls == []


# Error case from the spec: refusal exit 4 for a bad command line
@pytest.mark.parametrize("argv", [[], ["fly", TICKET], ["run"], ["run", TICKET, "T901-other"]])
def test_bad_command_line_is_refused_with_exit_4(repo, monkeypatch, home, argv):
    fake = FakeRunner(build=writes(GOOD_CODE))

    code = run_main(repo, monkeypatch, fake, argv=argv)

    assert code == 4
    assert not (home / ".botkit" / "runs").exists()
    assert fake.calls == []


# Error case from the spec: refusal exit 4 for a missing ticket folder
def test_missing_ticket_folder_is_refused_naming_it(repo, monkeypatch, capsys, home):
    code = run_main(repo, monkeypatch, FakeRunner(), argv=["run", "T999-missing"])

    assert code == 4
    assert "T999-missing" in capsys.readouterr().err
    assert not (home / ".botkit" / "runs").exists()


# Error case from the spec (question 3): an unknown base is a refusal, not ERROR
def test_unknown_base_is_refused_naming_it(tmp_path, monkeypatch, capsys, home):
    bad_base = "0" * 40
    repo = make_repo(tmp_path, base=bad_base)

    code = run_main(repo, monkeypatch, FakeRunner())

    assert code == 4
    assert bad_base in capsys.readouterr().err
    assert not (home / ".botkit" / "runs").exists()


# Error case from the brief's Outputs: UsageLimitError becomes ERROR
def test_usage_limit_is_error_naming_it(repo, monkeypatch, home):
    fake = FakeRunner(build_exit=1, build_stdout='{"is_error": true, "result": "Claude usage limit reached"}')

    code = run_main(repo, monkeypatch, fake)

    _, verdict = only_verdict(home, repo)
    assert code == 3
    assert verdict["outcome"] == "ERROR"
    assert "usage limit" in verdict["reason"]


# Error case from the brief's Outputs: RuntimeError from sandbox becomes ERROR
def test_sandbox_runtime_error_is_error_with_its_text(repo, monkeypatch, home):
    def broken_export(clone_path, base):
        raise RuntimeError("git add -A failed in the clone")

    monkeypatch.setattr(sandbox, "export_patch", broken_export)

    code = run_main(repo, monkeypatch, FakeRunner(build=writes(GOOD_CODE)))

    _, verdict = only_verdict(home, repo)
    assert code == 3
    assert verdict["outcome"] == "ERROR"
    assert "git add -A failed in the clone" in verdict["reason"]


# Spec edge case (question 2): snapshot after a failed build still catches a commit
def test_commit_then_timeout_is_violation_not_error(repo, monkeypatch, home):
    fake = FakeRunner(build=commits, build_raises=subprocess.TimeoutExpired(["claude"], 1200))

    code = run_main(repo, monkeypatch, fake)

    run, verdict = only_verdict(home, repo)
    assert code == 2
    assert verdict["outcome"] == "VIOLATION"
    assert (run / "guard.json").is_file()


# T007-watch: end lines in steps.jsonl carry ok and note

def end_lines(run):
    lines = [json.loads(line) for line in (run / "steps.jsonl").read_text().splitlines()]
    return {line["step"]: (line["ok"], line["note"]) for line in lines if line["event"] == "end"}


def test_pass_run_writes_ok_and_note_on_every_end_line(repo, tmp_path):
    runs_root = tmp_path / "runs"
    base = git(repo, "rev-parse", "HEAD~1")

    run_ticket(str(repo), TICKET, str(runs_root), runner=FakeRunner(build=writes(GOOD_CODE)))

    [run] = list((runs_root / repo.name / TICKET).iterdir())
    assert end_lines(run) == {
        "clone": (True, f"base {base[:7]}"),
        "snapshot": (True, "saved"),
        "build": (True, "done"),
        "snapshot_after": (True, "no guard problems"),
        "export": (True, "1 file in patch"),
        "verify": (True, "1 of 1 passed"),
        "review": (True, "0 bugs, 0 risks"),
        "record": (True, "PASS"),
    }


def test_failing_tests_write_verify_not_ok_with_the_count(repo, monkeypatch, home):
    run_main(repo, monkeypatch, FakeRunner(build=writes(BAD_CODE)))

    run, _ = only_verdict(home, repo)
    assert end_lines(run)["verify"] == (False, "0 of 1 passed")
    assert end_lines(run)["record"] == (True, "FAIL")


def test_step_that_raises_writes_not_ok_with_the_error_text(repo, monkeypatch, home):
    run_main(repo, monkeypatch, FakeRunner(build_raises=subprocess.TimeoutExpired(["claude"], 1200)))

    run, verdict = only_verdict(home, repo)
    ok, note = end_lines(run)["build"]
    assert ok is False
    assert note == verdict["reason"]


# T007-watch: botkit watch on the command line

def finished_run(folder):
    folder.mkdir(parents=True)
    (folder / "steps.jsonl").write_text(
        json.dumps({"step": "record", "event": "start", "time": "2026-11-30T18:02:00+00:00"}) + "\n"
        + json.dumps({"step": "record", "event": "end", "time": "2026-11-30T18:02:01+00:00",
                      "ok": True, "note": "PASS"}) + "\n"
    )
    (folder / "verdict.json").write_text(json.dumps({"outcome": "PASS", "reason": None}))
    return folder


def test_main_watch_on_a_finished_run_shows_it_and_exits_0(tmp_path, capsys):
    run = finished_run(tmp_path / "run")

    code = main(["watch", str(run)])

    assert code == 0
    out = capsys.readouterr().out
    assert "PASS  tests passed   total 1s" in out
    assert str(run) in out


def test_main_watch_latest_finds_the_newest_run_under_home(home, capsys):
    runs = home / ".botkit" / "runs"
    finished_run(runs / "botkit" / "T006-pipeline" / "20261130T031211.175444Z")
    newest = finished_run(runs / "botkit" / "T007-watch" / "20261130T180200.000001Z")

    code = main(["watch", "--latest"])

    assert code == 0
    assert str(newest) in capsys.readouterr().out


def test_main_watch_missing_run_folder_is_refused_with_exit_4(tmp_path, capsys):
    code = main(["watch", str(tmp_path / "no_such_run")])

    assert code == 4
    assert "run folder does not exist" in capsys.readouterr().err


def test_main_watch_latest_with_no_runs_is_refused_with_exit_4(home, capsys):
    code = main(["watch", "--latest"])

    assert code == 4
    assert "no runs found" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [["watch"], ["watch", "a", "b"]])
def test_bad_watch_command_line_is_refused_with_exit_4(argv, capsys):
    code = main(argv)

    assert code == 4
    assert "botkit watch" in capsys.readouterr().err

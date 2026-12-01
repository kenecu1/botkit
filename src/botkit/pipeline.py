"""Run one ticket from start to verdict: clone, build, guard, export, verify, review, decide, record."""

import os
import re
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timezone

from botkit import agents, decide, guard, record, sandbox, ticket, verify, watch
from botkit.shapes import Verdict

INSTALL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROMPTS = os.path.join(INSTALL, "prompts")
RULES_PATH = os.path.join(PROMPTS, "builder_rules.md")
REVIEWER_PATH = os.path.join(PROMPTS, "reviewer.md")
DEFAULT_SETTINGS = {
    "builder_model": "claude-opus-5-5",
    "reviewer_model": "gpt-6-luna",
    "builder_timeout_s": 1200,
    "reviewer_timeout_s": 600,
    "test_dirs": ["tests"],
}
EXIT_CODES = {"PASS": 0, "FAIL": 1, "VIOLATION": 2, "ERROR": 3}
REFUSED = 4
USAGE = "usage: botkit run <ticket_name> | botkit watch <run_folder> | botkit watch --latest"
SUMMARY_COUNT = re.compile(r"(\d+) (passed|failed|errors?)\b")


def _now():
    """Return the current UTC time as an ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _read_text(path):
    """Return the full UTF-8 text of a file."""
    with open(path, encoding="utf-8") as f:
        return f.read()


def _with_newline(text):
    """Return text ending in exactly one added newline if it had none."""
    if text.endswith("\n"):
        return text
    return text + "\n"


def _error_text(exc):
    """Return the exception's message, or its class name when the message is empty."""
    return str(exc) or type(exc).__name__


def _load_settings():
    """Return the default settings with any keys from ~/.botkit/botkit.toml put over them."""
    settings = dict(DEFAULT_SETTINGS)
    path = os.path.expanduser("~/.botkit/botkit.toml")
    if os.path.isfile(path):
        with open(path, "rb") as f:
            found = tomllib.load(f)
        for key in DEFAULT_SETTINGS:
            if key in found:
                settings[key] = found[key]
    settings["test_dirs"] = tuple(settings["test_dirs"])
    return settings


def _is_commit(repo_path, base):
    """Return True if base names a commit in repo_path."""
    result = subprocess.run(
        ["git", "-C", repo_path, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _default_runs_root():
    """Return the default folder that holds every run."""
    return os.path.expanduser("~/.botkit/runs")


def _ticket_runs_folder(runs_root, repo_path, ticket_name):
    """Return the folder that holds every run of one ticket from one repo."""
    repo_name = os.path.basename(os.path.abspath(repo_path))
    return os.path.join(runs_root, repo_name, ticket_name)


def _refuse_or_read(repo_path, ticket_name):
    """Check the refusals in order and return the Ticket and settings if none apply."""
    folder = os.path.join(repo_path, "tickets", ticket_name)
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"ticket folder not found for {ticket_name}: {folder}")
    tk = ticket.read_ticket(folder)
    if tk.by_hand:
        raise ValueError(f"{ticket_name} is by_hand; write it yourself and use botkit review")
    if not _is_commit(repo_path, tk.base):
        raise ValueError(f"base {tk.base!r} of {ticket_name} is not a commit in {repo_path}")
    return tk, _load_settings()


def _count(n, word):
    """Return n and word, adding s unless n is exactly 1."""
    if n == 1:
        return f"{n} {word}"
    return f"{n} {word}s"


def _clone_note(base):
    """Return ok and the clone note naming the first 7 characters of base."""
    return True, f"base {base[:7]}"


def _guard_note(problems):
    """Return ok when there are no guard problems, and a note counting them."""
    if not problems:
        return True, "no guard problems"
    return False, _count(len(problems), "guard problem")


def _export_note(result):
    """Return ok and a note counting the files in the exported patch."""
    patch = result[0]
    files = [line for line in patch.splitlines() if line.startswith("diff --git ")]
    return True, f"{_count(len(files), 'file')} in patch"


def _summary_counts(output):
    """Return (passed, total) from the last pytest summary line in output, or (0, 0) if none."""
    for line in reversed(output.splitlines()):
        found = SUMMARY_COUNT.findall(line)
        if found:
            passed = 0
            total = 0
            for number, word in found:
                total += int(number)
                if word == "passed":
                    passed += int(number)
            return passed, total
    return 0, 0


def _verify_note(result):
    """Return whether tests passed and a note like "5 of 5 passed"."""
    passed, _, output = result
    count, total = _summary_counts(output)
    return passed is True, f"{count} of {total} passed"


def _review_note(review):
    """Return ok and a note counting bugs and risks, or saying the review is unavailable."""
    if review is None:
        return True, "review unavailable"
    severities = [f.severity for f in review.findings]
    bugs = _count(severities.count("bug"), "bug")
    risks = _count(severities.count("risk"), "risk")
    return True, f"{bugs}, {risks}"


def _saved_note(result):
    """Return ok and the snapshot note."""
    return True, "saved"


def _done_note(result):
    """Return ok and the build note."""
    return True, "done"


def _record_note(verdict):
    """Return ok and the run's outcome as the note."""
    return True, verdict.outcome


STEP_NOTES = {
    "clone": _clone_note,
    "snapshot": _saved_note,
    "build": _done_note,
    "snapshot_after": _guard_note,
    "export": _export_note,
    "verify": _verify_note,
    "review": _review_note,
    "record": _record_note,
}


def _step(run, name, action, *args):
    """Call action(*args) between start and end lines in steps.jsonl and return its result."""
    record.add_step(run, name, "start", _now())
    try:
        result = action(*args)
        ok, note = STEP_NOTES[name](result)
    except BaseException as exc:
        record.add_step(run, name, "end", _now(), ok=False, note=_error_text(exc))
        raise
    record.add_step(run, name, "end", _now(), ok=ok, note=note)
    return result


def _clone(repo_path, base, clone):
    """Make the clone at base and return base for the clone note."""
    sandbox.make_clone(repo_path, base, clone)
    return base


def _snapshot_both(clone, repo_path):
    """Return snapshots of the clone and the real repo, in that order."""
    return guard.take_snapshot(clone), guard.take_snapshot(repo_path)


def _builder_prompt(clone, tk):
    """Return the three-line prompt that tells the builder what to read, change and run."""
    files = [
        f"tickets/{tk.ticket_name}/spec.md",
        f"tickets/{tk.ticket_name}/brief.md",
    ]
    if os.path.isfile(os.path.join(clone, "src", "botkit", "shapes.py")):
        files.append("src/botkit/shapes.py")
    files += list(tk.acceptance)
    return (
        f"Build ticket {tk.ticket_name}. Read {', '.join(files)}.\n"
        f"Change only {', '.join(tk.touches)}.\n"
        f"Test command: {tk.test_cmd}\n"
    )


def _build(run, clone, tk, settings, runner):
    """Run the builder in the clone and write build.json."""
    result = agents.build(
        clone, _builder_prompt(clone, tk), settings["builder_model"],
        settings["builder_timeout_s"], RULES_PATH, tk.test_cmd, run, runner,
    )
    record.write_build(run, result)


def _check_guard(run, clone, repo_path, before):
    """Snapshot both repos again, write guard.json, and return the list of problems."""
    clone_before, real_before = before
    clone_after, real_after = _snapshot_both(clone, repo_path)
    problems = guard.compare(clone_before, clone_after) + guard.compare(real_before, real_after)
    record.write_guard(run, clone_before, clone_after, real_before, real_after, problems)
    return problems


def _outside_touches(clone, tk):
    """Return the staged paths that differ from base and are not listed in touches."""
    result = subprocess.run(
        ["git", "-C", clone, "diff", "--cached", "--name-only", tk.base],
        capture_output=True,
        text=True,
        check=True,
    )
    return [path for path in result.stdout.splitlines() if path not in tk.touches]


def _export(run, clone, tk):
    """Export the patch, write change.patch, and return the patch and the outside touches."""
    patch = sandbox.export_patch(clone, tk.base)
    record.write_patch(run, patch)
    return patch, _outside_touches(clone, tk)


def _verify(run, clone, tk, settings):
    """Run the tests in the clone, write tests.txt, and return (passed, tests_changed, output)."""
    passed, tests_changed, output = verify.verify(
        clone, tk.base, settings["test_dirs"], tk.acceptance, tk.test_cmd,
    )
    record.write_tests(run, output)
    return passed, tests_changed, output


def _reviewer_prompt(run, patch, output):
    """Return reviewer.md followed by the brief, spec, patch and test output sections."""
    ticket_copy = os.path.join(run, "ticket")
    parts = [
        _read_text(REVIEWER_PATH),
        "## Brief\n",
        _read_text(os.path.join(ticket_copy, "brief.md")),
        "## Spec\n",
        _read_text(os.path.join(ticket_copy, "spec.md")),
        "## Patch\n",
        patch,
        "## Test output\n",
        output,
    ]
    return "".join(_with_newline(part) for part in parts)


def _review(run, clone, settings, runner, patch, output):
    """Run the reviewer in the clone and return its Review, or None if it gave none."""
    res = agents.review(
        _reviewer_prompt(run, patch, output), settings["reviewer_model"],
        settings["reviewer_timeout_s"], run, clone, runner,
    )
    if res is None:
        return None
    return res[1]


def _run_steps(run, clone, repo_path, tk, settings, runner):
    """Run the steps from clone to review and return what the verdict needs."""
    error = None
    problems = []
    tests_changed = ()
    tests_passed = None
    review = None
    outside_touches = []
    before = None

    try:
        _step(run, "clone", _clone, repo_path, tk.base, clone)
        before = _step(run, "snapshot", _snapshot_both, clone, repo_path)
        _step(run, "build", _build, run, clone, tk, settings, runner)
    except Exception as exc:
        error = _error_text(exc)

    if before is not None:
        try:
            problems = _step(run, "snapshot_after", _check_guard, run, clone, repo_path, before)
        except Exception as exc:
            if error is None:
                error = _error_text(exc)

    if not problems and error is None:
        try:
            patch, outside_touches = _step(run, "export", _export, run, clone, tk)
            tests_passed, tests_changed, output = _step(run, "verify", _verify, run, clone, tk, settings)
            if tests_passed is True:
                review = _step(run, "review", _review, run, clone, settings, runner, patch, output)
        except Exception as exc:
            error = _error_text(exc)

    return problems, error, tests_changed, tests_passed, review, outside_touches


def _record(run, tk, start, results):
    """Decide the outcome, write report.md and verdict.json, and return the Verdict."""
    problems, error, tests_changed, tests_passed, review, outside_touches = results
    outcome, reason = decide.decide(tuple(problems), error, tests_passed)
    verdict = Verdict(
        ticket_name=tk.ticket_name,
        outcome=outcome,
        reason=reason,
        guard_problems=tuple(problems),
        tests_changed=tuple(tests_changed),
        tests_passed=tests_passed,
        review=review,
        seconds=float(time.monotonic() - start),
    )
    record.write_verdict(run, verdict, outside_touches)
    return verdict


def run_ticket(repo_path: str, ticket_name: str, runs_root: str | None = None,
               runner=None) -> Verdict:
    """Run one ticket in a fresh clone and return its Verdict, refusing bad tickets first."""
    start = time.monotonic()
    if runs_root is None:
        runs_root = _default_runs_root()
    if runner is None:
        runner = agents.default_runner

    tk, settings = _refuse_or_read(repo_path, ticket_name)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    run = os.path.join(_ticket_runs_folder(runs_root, repo_path, ticket_name), stamp)
    clone = os.path.join(run, "clone")

    record.copy_ticket(run, os.path.join(repo_path, "tickets", ticket_name))
    results = _run_steps(run, clone, repo_path, tk, settings, runner)
    return _step(run, "record", _record, run, tk, start, results)


def _latest_run(repo_path, ticket_name):
    """Return the newest run folder of a ticket under the default runs root."""
    folder = _ticket_runs_folder(_default_runs_root(), repo_path, ticket_name)
    return os.path.join(folder, sorted(os.listdir(folder))[-1])


def _watch_main(target):
    """Watch the given run folder, or the newest run for --latest, and return the exit code."""
    try:
        if target == "--latest":
            target = watch.latest_run(_default_runs_root())
        watch.watch(target)
    except FileNotFoundError as exc:
        print(_error_text(exc), file=sys.stderr)
        return REFUSED
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run `botkit run <ticket_name>` or `botkit watch` and return the exit code."""
    if argv is None:
        argv = sys.argv[1:]
    if len(argv) == 2 and argv[0] == "watch":
        return _watch_main(argv[1])
    if len(argv) != 2 or argv[0] != "run":
        print(USAGE, file=sys.stderr)
        return REFUSED

    repo_path = os.getcwd()
    ticket_name = argv[1]
    try:
        verdict = run_ticket(repo_path, ticket_name, runner=agents.default_runner)
    except (ValueError, FileNotFoundError, KeyError, TypeError) as exc:
        print(_error_text(exc), file=sys.stderr)
        return REFUSED

    print(_latest_run(repo_path, ticket_name))
    print(verdict.outcome)
    return EXIT_CODES[verdict.outcome]

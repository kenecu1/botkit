import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from botkit.watch import latest_run, print_screen, read_steps, read_verdict, render, watch

CLEAR = "\033[H\033[2J\033[3J"
T0 = datetime(2026, 11, 30, 18, 2, 0, tzinfo=timezone.utc)


def at(seconds):
    return (T0 + timedelta(seconds=seconds)).isoformat()


def start(step, s):
    return {"step": step, "event": "start", "time": at(s)}


def end(step, s, ok=True, note=""):
    return {"step": step, "event": "end", "time": at(s), "ok": ok, "note": note}


def row(mark, name, note, secs):
    return f"{mark} {name:<16}{note:<22}{secs:>6}"


def append(run, events):
    with open(run / "steps.jsonl", "a", encoding="utf-8") as f:
        for event in events:
            f.write(json.dumps(event) + "\n")


def write_verdict(run, outcome="PASS", reason=None):
    (run / "verdict.json").write_text(json.dumps({
        "ticket_name": "T007-watch", "outcome": outcome, "reason": reason,
        "guard_problems": [], "tests_changed": [], "tests_passed": True,
        "review": None, "seconds": 141.0,
    }))


# A full PASS run, in the order the pipeline writes it
CLONE = [start("clone", 0), end("clone", 0.4, note="base 3f2a91c"), start("snapshot", 0.4)]
TO_REVIEW = [
    end("snapshot", 0.5, note="saved"),
    start("build", 0.5), end("build", 96.5, note="done"),
    start("snapshot_after", 96.5), end("snapshot_after", 96.6, note="no guard problems"),
    start("export", 96.6), end("export", 96.8, note="2 files in patch"),
    start("verify", 96.8), end("verify", 98.9, note="5 of 5 passed"),
    start("review", 98.9), end("review", 139.9, note="0 bugs, 1 risk"),
    start("record", 139.9),
]
RECORD_END = [end("record", 140.0, note="PASS")]

FINAL_ROWS = [
    row("✓", "clone", "base 3f2a91c", "0.4s"),
    row("✓", "snapshot", "saved", "0.1s"),
    row("✓", "build", "done", "96s"),
    row("✓", "snapshot_after", "no guard problems", "0.1s"),
    row("✓", "export", "2 files in patch", "0.2s"),
    row("✓", "verify", "5 of 5 passed", "2.1s"),
    row("✓", "review", "0 bugs, 1 risk", "41s"),
    row("✓", "record", "PASS", "0.1s"),
]


def fake_sleep(monkeypatch, *actions):
    """Each time.sleep call runs the next action, like the pipeline writing between redraws."""
    queue = list(actions)
    calls = []

    def sleep(seconds):
        calls.append(seconds)
        if not queue:
            raise RuntimeError("watch kept looping after the run finished")
        queue.pop(0)()

    monkeypatch.setattr(time, "sleep", sleep)
    return calls


def screens(capsys):
    out = capsys.readouterr().out
    assert out.startswith(CLEAR)
    return [part.splitlines() for part in out.split(CLEAR)[1:]]


# Example 1
def test_watch_shows_each_step_from_start_to_end_and_stops_after_record(tmp_path, monkeypatch, capsys):
    run = tmp_path / "run"
    run.mkdir()
    append(run, CLONE[:1])

    def finish_until_record():
        append(run, TO_REVIEW)
        write_verdict(run)

    calls = fake_sleep(
        monkeypatch,
        lambda: append(run, CLONE[1:]),
        finish_until_record,
        lambda: append(run, RECORD_END),
    )

    assert watch(str(run)) is None

    shown = screens(capsys)
    assert len(shown) == 4
    assert calls == [1.0, 1.0, 1.0]
    [first] = shown[0]
    assert first.startswith("▸ clone") and "running..." in first
    assert shown[1][0] == FINAL_ROWS[0]
    assert shown[1][1].startswith("▸ snapshot") and "running..." in shown[1][1]
    # verdict.json is there but record has not ended: still drawing
    assert shown[2][7].startswith("▸ record")
    assert shown[3] == FINAL_ROWS + ["", "PASS  tests passed   total 2m 20s", str(run)]


# Example 2
def test_render_times_each_step_and_totals_in_minutes_and_seconds(tmp_path):
    events = CLONE + TO_REVIEW + [end("record", 140.7, note="PASS")]
    verdict = {"outcome": "PASS", "reason": None}

    lines = render(events, verdict, now=T0 + timedelta(seconds=500))

    assert lines[:7] == FINAL_ROWS[:7]
    assert lines[7] == row("✓", "record", "PASS", "0.8s")
    assert lines[8:] == ["", "PASS  tests passed   total 2m 20s"]


# Example 2
def test_render_running_step_counts_up_live(tmp_path):
    events = CLONE + [end("snapshot", 0.5, note="saved"), start("build", 0.5)]

    at_52 = render(events, None, now=T0 + timedelta(seconds=52.5))
    at_53 = render(events, None, now=T0 + timedelta(seconds=53.5))

    assert at_52 == FINAL_ROWS[:2] + [row("▸", "build", "running...", "52s")]
    assert at_53[2] == row("▸", "build", "running...", "53s")


# Example 2
def test_render_total_under_a_minute_has_no_minutes():
    events = [start("clone", 0), end("clone", 45.9, ok=False, note="boom"),
              start("record", 45.9), end("record", 45.95, note="ERROR")]

    lines = render(events, {"outcome": "ERROR", "reason": "boom"}, now=T0)

    assert lines[-1] == "ERROR  boom   total 45s"


# Example 3
def test_missing_steps_file_waits_instead_of_failing(tmp_path, monkeypatch, capsys):
    run = tmp_path / "run"
    run.mkdir()
    assert read_steps(str(run / "steps.jsonl")) == []

    def finish():
        append(run, CLONE + TO_REVIEW)
        write_verdict(run)
        append(run, RECORD_END)

    fake_sleep(monkeypatch, lambda: append(run, CLONE[:1]), finish)

    watch(str(run))

    shown = screens(capsys)
    assert shown[0] == []
    assert shown[1][0].startswith("▸ clone")
    assert shown[-1][-2] == "PASS  tests passed   total 2m 20s"


# Example 4
def test_failed_step_shows_x_and_its_note():
    events = [
        start("clone", 0), end("clone", 0.4, note="base 3f2a91c"),
        start("build", 0.4), end("build", 1200.4, ok=False, note="claude timed out after 1200s"),
    ]

    lines = render(events, None, now=T0)

    assert lines == [
        row("✓", "clone", "base 3f2a91c", "0.4s"),
        row("✗", "build", "claude timed out after 1200s", "1200s"),
    ]


# Example 5
def test_missing_run_folder_raises_file_not_found_saying_so(tmp_path):
    missing = tmp_path / "no_such_run"

    with pytest.raises(FileNotFoundError) as info:
        watch(str(missing))

    assert "run folder does not exist" in str(info.value)
    assert str(missing) in str(info.value)


# Error case from the spec: --latest with no runs
def test_latest_run_with_no_runs_raises_file_not_found_naming_the_root(tmp_path):
    root = tmp_path / "runs"

    with pytest.raises(FileNotFoundError) as info:
        latest_run(str(root))

    assert "no runs found" in str(info.value)
    assert str(root) in str(info.value)


# Brief Inputs: --latest across all repos and tickets
def test_latest_run_picks_the_newest_stamp_across_repos_and_tickets(tmp_path):
    root = tmp_path / "runs"
    for path in [
        "botkit/T006-pipeline/20261130T031211.175444Z",
        "other_repo/T001-a/20261130T180200.000001Z",
        "botkit/T007-watch/20261129T045117.505006Z",
    ]:
        (root / path).mkdir(parents=True)

    assert latest_run(str(root)) == str(root / "other_repo/T001-a/20261130T180200.000001Z")


# Edge case from the spec: half-written last line
def test_half_written_last_line_is_left_out_until_complete(tmp_path):
    path = tmp_path / "steps.jsonl"
    path.write_text(json.dumps(start("clone", 0)) + "\n" + '{"step": "clone", "ev')

    assert read_steps(str(path)) == [start("clone", 0)]

    path.write_text(json.dumps(start("clone", 0)) + "\n" + json.dumps(end("clone", 0.4)) + "\n")

    assert read_steps(str(path)) == [start("clone", 0), end("clone", 0.4)]


# Edge case from the spec: half-written verdict.json
def test_half_written_or_missing_verdict_reads_as_none(tmp_path):
    path = tmp_path / "verdict.json"
    assert read_verdict(str(path)) is None

    path.write_text('{"ticket_name": "T007-wa')
    assert read_verdict(str(path)) is None

    path.write_text('{"outcome": "PASS", "reason": null}')
    assert read_verdict(str(path)) == {"outcome": "PASS", "reason": None}


# Edge case from the spec: old runs have no ok or note
def test_old_run_end_lines_show_a_tick_with_blank_note():
    events = [
        {"step": "clone", "event": "start", "time": at(0)},
        {"step": "clone", "event": "end", "time": at(0.4)},
    ]

    assert render(events, None, now=T0) == [row("✓", "clone", "", "0.4s")]


# Edge case from the spec: Ctrl-C
def test_ctrl_c_stops_watch_without_a_traceback(tmp_path, monkeypatch, capsys):
    run = tmp_path / "run"
    run.mkdir()
    append(run, CLONE[:1])

    def interrupt():
        raise KeyboardInterrupt

    fake_sleep(monkeypatch, interrupt)

    assert watch(str(run)) is None


def test_print_screen_clears_then_prints_each_line(capsys):
    assert print_screen(["a", "b"]) is None

    assert capsys.readouterr().out == CLEAR + "a\nb\n"

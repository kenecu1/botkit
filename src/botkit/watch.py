"""Show the steps of one run in the terminal while the pipeline writes them."""

import json
import os
import time
from datetime import datetime, timezone

CLEAR = "\033[H\033[2J\033[3J"


def read_steps(path: str) -> list[dict]:
    """Return one dict per complete line of steps.jsonl, or [] when the file is missing."""
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    return [json.loads(line) for line in lines if line.endswith("\n")]


def read_verdict(path: str) -> dict | None:
    """Return verdict.json as a dict, or None when it is missing or not valid JSON yet."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _seconds_text(seconds):
    """Return seconds as one decimal under 10, or whole seconds from 10 up, ending in s."""
    if seconds < 10:
        return f"{seconds:.1f}s"
    return f"{int(seconds)}s"


def _total_text(seconds):
    """Return whole seconds as "2m 20s", or "45s" under a minute."""
    minutes, secs = divmod(int(seconds), 60)
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _time(event):
    """Return the event's time as a datetime."""
    return datetime.fromisoformat(event["time"])


def _row(start, end, now):
    """Return the screen row for one step from its start event and its end event or None."""
    if end is None:
        mark = "▸"
        note = "running..."
        seconds = (now - _time(start)).total_seconds()
    else:
        mark = "✗" if end.get("ok") is False else "✓"
        note = end.get("note", "")
        seconds = (_time(end) - _time(start)).total_seconds()
    return f"{mark} {start['step']:<16}{note:<22}{_seconds_text(seconds):>6}"


def _verdict_line(events, verdict):
    """Return the outcome line with the reason and the total time from first start to last end."""
    reason = verdict.get("reason") or "tests passed"
    starts = [_time(e) for e in events if e["event"] == "start"]
    ends = [_time(e) for e in events if e["event"] == "end"]
    total = 0
    if starts and ends:
        total = (ends[-1] - starts[0]).total_seconds()
    return f"{verdict['outcome']}  {reason}   total {_total_text(total)}"


def render(events: list[dict], verdict: dict | None, now: datetime | None = None) -> list[str]:
    """Return one row per started step, plus a blank line and the outcome line when there is a verdict."""
    if now is None:
        now = datetime.now(timezone.utc)
    starts = {}
    ends = {}
    for event in events:
        if event["event"] == "start":
            starts[event["step"]] = event
        else:
            ends[event["step"]] = event
    lines = [_row(start, ends.get(name), now) for name, start in starts.items()]
    if verdict is not None:
        lines += ["", _verdict_line(events, verdict)]
    return lines


def print_screen(lines: list[str]) -> None:
    """Clear the terminal and print each line."""
    print(CLEAR, end="")
    for line in lines:
        print(line)


def _folders(path):
    """Return the names of the folders directly inside path, or [] when path is missing."""
    if not os.path.isdir(path):
        return []
    return [name for name in os.listdir(path) if os.path.isdir(os.path.join(path, name))]


def latest_run(runs_root: str) -> str:
    """Return the run folder with the greatest stamp name across every repo and ticket."""
    best_stamp = None
    best_path = None
    for repo in _folders(runs_root):
        repo_path = os.path.join(runs_root, repo)
        for ticket in _folders(repo_path):
            ticket_path = os.path.join(repo_path, ticket)
            for stamp in _folders(ticket_path):
                if best_stamp is None or stamp > best_stamp:
                    best_stamp = stamp
                    best_path = os.path.join(ticket_path, stamp)
    if best_path is None:
        raise FileNotFoundError(f"no runs found in {runs_root}")
    return best_path


def _all_ended(events):
    """Return True when every step that started also has an end line."""
    started = {e["step"] for e in events if e["event"] == "start"}
    ended = {e["step"] for e in events if e["event"] == "end"}
    return started <= ended


def watch(run_folder: str, interval: float = 1.0) -> None:
    """Redraw the run's steps every interval seconds until the verdict is in and every step has ended."""
    if not os.path.isdir(run_folder):
        raise FileNotFoundError(f"run folder does not exist: {run_folder}")
    steps_path = os.path.join(run_folder, "steps.jsonl")
    verdict_path = os.path.join(run_folder, "verdict.json")
    try:
        while True:
            events = read_steps(steps_path)
            verdict = read_verdict(verdict_path)
            lines = render(events, verdict)
            if verdict is not None:
                lines.append(run_folder)
            print_screen(lines)
            if verdict is not None and _all_ended(events):
                return None
            time.sleep(interval)
    except KeyboardInterrupt:
        return None

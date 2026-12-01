# Spec: watch

## Goal
Read steps.jsonl and verdict.json as you go through the pipeline, and create a status of what's going on in the terminal based on each step in the pipeline.

## Signatures

`src/botkit/watch.py` (new)
```python
def read_steps(path: str) -> list[dict]
def read_verdict(path: str) -> dict | None
def render(events: list[dict], verdict: dict | None, now: datetime | None = None) -> list[str]
def print_screen(lines: list[str]) -> None
def latest_run(runs_root: str) -> str
def watch(run_folder: str, interval: float = 1.0) -> None
```

`src/botkit/record.py` (changed)
```python
def add_step(run_path: str, step: str, event: Literal["start", "end"], time: str,
             ok: bool | None = None, note: str | None = None) -> str
```

`src/botkit/pipeline.py` (changed): `_step` writes `ok` and `note` on every end line; `main` accepts `watch`.

## Inputs and outputs

### record.add_step
- Same as today, plus two optional keyword arguments.
- The JSON line has keys in this order: `step`, `event`, `time`, then `ok` if it is not None, then `note` if it is not None.
- Called with four arguments, the line is exactly what it is today: `{"step", "event", "time"}`.

### pipeline end lines
Every `end` line written by `_step` carries `ok` (bool) and `note` (str):

| step | ok | note |
|---|---|---|
| clone | true | `base <first 7 characters of tk.base>` |
| snapshot | true | `saved` |
| build | true | `done` |
| snapshot_after | true if no problems, false otherwise | `no guard problems`, or `<n> guard problem` / `<n> guard problems` |
| export | true | `<n> file in patch` / `<n> files in patch`, n = lines in the patch starting with `diff --git ` |
| verify | true if tests passed, false otherwise | `<p> of <t> passed`, from the last pytest summary line in the test output: p = passed, t = passed + failed + errors. `0 of 0 passed` if there is no summary line |
| review | true | `<b> bug(s), <r> risk(s)` counted by finding severity, or `review unavailable` when the review is None |
| record | true | the outcome, like `PASS` |
| any step whose action raises | false | the error text (`str(exc)`, or the class name if empty) |

Singular when the count is exactly 1 (`1 bug`, `1 risk`, `1 file`, `1 guard problem`), plural otherwise (`0 bugs`).
`start` lines stay as they are. A raised error is still raised after the end line is written, as today.

### watch.read_steps(path)
- `path` is the steps.jsonl inside a run folder.
- Returns one dict per complete line, in file order. A line is complete when it ends with `\n`.
- A last line without `\n` is still being written: it is left out, and the next read picks it up.
- Missing file: returns `[]`.

### watch.read_verdict(path)
- `path` is the verdict.json inside a run folder.
- Returns the parsed dict.
- Missing file, or a file that does not parse as JSON yet (still being written): returns `None`.

### watch.render(events, verdict, now=None)
- `now` defaults to the current UTC time. Times are ISO 8601 strings as `pipeline._now()` writes them.
- One row per step, in order of their `start` lines:
  `f"{mark} {name:<16}{note:<22}{secs:>6}"`
  - Ended with `ok` true, or with no `ok` key (old runs): mark `✓`, its note (`""` if missing), seconds = end − start.
  - Ended with `ok` false: mark `✗`, its note, seconds = end − start.
  - Started but not ended: mark `▸`, note `running...`, seconds = now − start. It counts up on every redraw.
- Seconds format: under 10 → one decimal, `0.4s`. 10 or more → whole seconds, `96s`.
- When `verdict` is not None, two more lines follow the rows:
  - `""`
  - `f"{outcome}  {reason}   total {total}"`, where reason is the verdict's `reason`, or `tests passed` when it is null.
    total = last `end` time − first `start` time, rounded down to whole seconds, written `2m 20s`, or `45s` under a minute. No milliseconds.
- No events and no verdict: returns `[]`.

### watch.print_screen(lines)
- Prints `"\033[H\033[2J"` (cursor home, clear screen) with no newline, then each line on its own line. Returns None.

### watch.latest_run(runs_root)
- Looks at every folder `runs_root/<repo>/<ticket>/<stamp>/` across all repos and tickets.
- Returns the path of the one with the greatest `<stamp>` name.
- No run folders, or `runs_root` missing: raises `FileNotFoundError(f"no runs found in {runs_root}")`.

### watch.watch(run_folder, interval=1.0)
- `run_folder` missing: raises `FileNotFoundError(f"run folder does not exist: {run_folder}")`. Checked once, before the loop.
- Loop:
  1. `events = read_steps(run_folder/steps.jsonl)`, `verdict = read_verdict(run_folder/verdict.json)`
  2. `lines = render(events, verdict)`; when verdict is not None, append `run_folder` as the last line
  3. `print_screen(lines)`
  4. Stop (return None) when verdict is not None and every step that started has an end line. The `record` step ends just after verdict.json is written, so watch waits for it.
  5. Otherwise `time.sleep(interval)` and go again.
- Ctrl-C (`KeyboardInterrupt`) anywhere in the loop: return None, no traceback.
- No timeout. A long build, or a stopped run with no verdict.json, keeps watch going until Ctrl-C.

### pipeline.main
- `botkit watch <run_folder>`: `watch.watch(run_folder)`, exit 0.
- `botkit watch --latest`: `watch.watch(watch.latest_run(~/.botkit/runs))`, exit 0.
- `FileNotFoundError` from either: message to stderr, exit 4 (`REFUSED`).
- Any other argv (including `watch` alone, or `watch` with two arguments): usage to stderr, exit 4, as today.
- `USAGE` becomes `usage: botkit run <ticket_name> | botkit watch <run_folder> | botkit watch --latest`.
- `botkit run` behaves exactly as today.

## Examples
1. Normal: I should be able to see the visual and each part of the pipeline working as it goes from start to end.
2. Worked out: the only thing that gets calculated is the time per action, so it shows the time of each step and at the bottom the total time in minutes and seconds, milliseconds not needed. It's live, so it counts for each step while running.
3. Unusual: missing steps.jsonl just means we are at the start and it hasn't been created yet, so just wait a little.
4. Unusual: a step with ok false shows x and its note.
5. Broken: the run folder doesn't exist, raise FileNotFoundError and say that the run folder doesn't exist.

## Edge cases
- steps.jsonl missing: no rows, keep waiting.
- Last line of steps.jsonl half-written: left out until complete.
- verdict.json half-written: treated as None until it parses.
- verdict.json present but `record` not ended yet: draw, keep looping until it ends.
- Old run (end lines with no `ok`/`note`): `✓` with a blank note.
- Run stopped with no verdict.json: loops until Ctrl-C.
- Error text longer than 22 characters: the row is just longer. No cutting.
- `--latest` with no runs: FileNotFoundError, exit 4.

## Out of scope
This code shouldn't write or create any new code, it should just be reading and displaying visuals in the terminal.
- watch never writes to the run folder. Only `record` writes it.
- No colours, no curses, no new dependencies.
- No `botkit status` HTML page (section 8 of the design).

## Proposed
- Assumption: the brief's Outputs lists `verdict.json found. Done.`; per your answer to question 2, the bottom follows mockup 1 instead and that line is not printed.
- Assumption: `--latest` picks by stamp folder name, not by modification time. Stamps are UTC and sort by name.
- Assumption: render takes an optional `now` so tests can fix the clock. The brief's `render(events, verdict)` call still works.
- Assumption: the run folder path line is added by `watch`, not `render`, since render does not get the folder.
- Suggestion: nits are not counted in the review note. The review schema has only `bug` and `risk`.
- Extra case not tested: a step that starts twice (it can't today).
- Extra case not tested: exact column widths for very long notes.

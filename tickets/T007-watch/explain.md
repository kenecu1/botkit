# T007-watch explain

Tier: B (the bot built it from tests I approved, so I write an interface level card)

## src/botkit/pipeline.py
- Pipeline steps now have an ok + short note, main has a new command for watch.

## src/botkit/record.py
- record add_step now takes ok and note, this is called by pipeline. Ok and note go into steps.jsonl.

## src/botkit/watch.py
- watch is a separate command that reads steps.jsonl + verdict.json. It redraws the screen every second, and stops when the verdict is in and every step ended or Ctrl-C

## Interface

src/botkit/watch.py
```python
def read_steps(path: str) -> list[dict]:
def read_verdict(path: str) -> dict | None:
def render(events: list[dict], verdict: dict | None, now: datetime | None = None) -> list[str]:
def print_screen(lines: list[str]) -> None:
def latest_run(runs_root: str) -> str:
def watch(run_folder: str, interval: float = 1.0) -> None:
```

src/botkit/record.py
```python
def add_step(run_path: str, step: str, event: Literal["start", "end"], time: str,
             ok: bool | None = None, note: str | None = None) -> str:
```

src/botkit/pipeline.py
```python
def main(argv: list[str] | None = None) -> int:
```

## Compared with the bot's summary
- What you had wrong: you thought run and watch called each other, but they only share files.
- What the bot covered that you didn't: the ok/note notes on each step, and the stop rule.
- Optional follow-ups: the corrupted-line crash and the max(ends) finding.
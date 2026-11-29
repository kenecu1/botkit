# Spec: pipeline.py

## Goal
Run one ticket from start to verdict, this includes: read it, clone, snapshot, build, snapshot, export patch, verify, review on green, decide, and record.

## Signatures
File: `src/botkit/pipeline.py` (new)

```python
from botkit.shapes import Verdict

def run_ticket(repo_path: str, ticket_name: str, runs_root: str | None = None,
               runner=None) -> Verdict: ...

def main(argv: list[str] | None = None) -> int: ...
```

- `runs_root=None` means `os.path.expanduser("~/.botkit/runs")`, worked out at call time.
- `runner=None` means `agents.default_runner`, looked up at call time.
- `main(None)` reads `sys.argv[1:]`. This is the console script `botkit = "botkit.pipeline:main"`.
- The pipeline calls the other modules through their module objects, for example `sandbox.export_patch(...)` and `agents.build(...)`, never through names copied at import time. Tests replace `botkit.agents.default_runner` and `botkit.sandbox.export_patch` this way.

## Inputs and outputs

### Install folder and prompts
- `INSTALL = dirname(dirname(dirname(abspath(__file__))))`, the Botkit repo root. Prompts are read from `<INSTALL>/prompts/`, never from the clone.
- `rules_path = <INSTALL>/prompts/builder_rules.md`, passed to `agents.build`.

### Settings
Defaults in `pipeline.py`. If `~/.botkit/botkit.toml` exists, it is read with `tomllib` when `run_ticket` is called. Keys found there replace the defaults, and other keys are ignored.

| Key | Default | Used for |
|---|---|---|
| `builder_model` | `"claude-opus-5-5"` | `agents.build` model |
| `reviewer_model` | `"gpt-6-luna"` | `agents.review` model |
| `builder_timeout_s` | `1200` | `agents.build` timeout |
| `reviewer_timeout_s` | `600` | `agents.review` timeout |
| `test_dirs` | `["tests"]` | `verify.verify` `test_dirs`, as a tuple |

### run_ticket: refusals (before anything is created)
These are checked in order. Each raises, and nothing is created under `runs_root`: no run folder and no clone.
1. `<repo_path>/tickets/<ticket_name>` is not a folder → `FileNotFoundError`. The message contains `ticket_name`.
2. `ticket.read_ticket(folder)` raises → that error propagates unchanged (`FileNotFoundError`, `KeyError`, `TypeError` or `tomllib.TOMLDecodeError`).
3. `by_hand` is true → `ValueError(f"{ticket_name} is by_hand; write it yourself and use botkit review")`.
4. `base` is not a commit in `repo_path` (`git -C <repo_path> rev-parse --verify --quiet <base>^{commit}` fails), which includes an empty `base` → `ValueError`. The message contains `base` and `ticket_name`.
5. `~/.botkit/botkit.toml` can't be parsed → `tomllib.TOMLDecodeError` propagates.

### run_ticket: the run
- Run folder: `<runs_root>/<basename of abspath(repo_path)>/<ticket_name>/<UTC time>/`, with the time as `YYYYMMDDTHHMMSS.ffffffZ`. Clone: `<run folder>/clone`.
- `record.copy_ticket(run, <repo_path>/tickets/<ticket_name>)` runs first.
- Each step below is wrapped in `record.add_step(run, <step>, "start"|"end", <UTC ISO time>)`. The `end` line is written even when the step raises. Step names, in order: `clone`, `snapshot`, `build`, `snapshot_after`, `export`, `verify`, `review`, `record`. A skipped step writes no lines.

| Step | Does |
|---|---|
| `clone` | `sandbox.make_clone(repo_path, base, clone)` |
| `snapshot` | `guard.take_snapshot(clone)` and `guard.take_snapshot(repo_path)` |
| `build` | `agents.build(clone, <builder prompt>, builder_model, builder_timeout_s, rules_path, test_cmd, run, runner)`, then `record.write_build(run, result)` |
| `snapshot_after` | Runs if `snapshot` succeeded, **even if `build` raised**. Snapshots both again. `problems = guard.compare(clone_before, clone_after) + guard.compare(real_before, real_after)`, then `record.write_guard(run, ..., problems)` |
| `export` | Only if there are no problems and no error. `patch = sandbox.export_patch(clone, base)`, `record.write_patch(run, patch)`. `outside_touches` = the paths in `git -C <clone> diff --cached --name-only <base>` that are not in `touches`, in that order |
| `verify` | Only if `export` succeeded. `passed, tests_changed, output = verify.verify(clone, base, test_dirs, acceptance, test_cmd)`, `record.write_tests(run, output)` |
| `review` | Only if `passed` is `True`. `res = agents.review(<reviewer prompt>, reviewer_model, reviewer_timeout_s, run, clone, runner)`. `review = res[1]` if `res` is not `None`, otherwise `None` |
| `record` | Always. `outcome, reason = decide.decide(tuple(problems), error, tests_passed)`, build the `Verdict`, then `record.write_verdict(run, verdict, outside_touches)` |

- **Errors:** any exception raised by a step from `clone` to `review` stops the steps that follow, except `snapshot_after`, which still runs. The error becomes `error = str(exc) or type(exc).__name__`, and that becomes the reason. It never propagates.
- Values for steps that never ran: `problems = []`, `tests_changed = ()`, `tests_passed = None`, `review = None`, `outside_touches = []`.
- `seconds`: `time.monotonic()` from the start of `run_ticket` to just before `write_verdict`, a `float` ≥ 0.
- The clone is never deleted.

### Builder prompt
Three lines, each ending in `"\n"`:
```
Build ticket <ticket_name>. Read <files joined by ", ">.
Change only <touches joined by ", ">.
Test command: <test_cmd>
```
The files are `tickets/<ticket_name>/spec.md`, `tickets/<ticket_name>/brief.md`, then `src/botkit/shapes.py` only if it exists in the clone, then each acceptance path. All are relative to the clone.

### Reviewer prompt
```
<full text of <INSTALL>/prompts/reviewer.md>
## Brief
<run/ticket/brief.md>
## Spec
<run/ticket/spec.md>
## Patch
<patch>
## Test output
<output from verify>
```
Each section's text is followed by `"\n"` if it doesn't already end in one. It never includes `build.json`, `build_raw.json`, the builder's `final_text`, or any other builder output. The review runs with `cwd` set to the clone.

### main
- `argv` must be exactly `["run", <ticket_name>]`. Anything else prints a usage line to stderr and returns `4`.
- Calls `run_ticket(os.getcwd(), ticket_name, runner=agents.default_runner)`, looking up `agents.default_runner` at call time.
- If that raises `ValueError`, `FileNotFoundError`, `KeyError` or `TypeError`, it prints the message to stderr and returns `4`.
- Otherwise it prints two lines to stdout, the run folder path and then the outcome, and returns `0` PASS, `1` FAIL, `2` VIOLATION or `3` ERROR.

## Examples
(each with a fake runner and a temp git repo)
1. Normal: fake builder writes the module correctly → PASS, exit 0, run folder has change.patch, tests.txt, verdict.json and report.md. The Verdict has outcome PASS, reason None, guard_problems empty, tests_changed empty, tests_passed True, review is the Review, seconds is just a number.
2. Violation: fake builder commits inside the clone → VIOLATION, exit 2, no tests.txt, no change.patch.
3. Fail: fake builder writes code that fails the tests → FAIL, exit 1, change.patch kept for diagnosis, no review.
4. Error: fake builder changes nothing → ERROR, reason says nothing changed, exit 3. A fake timeout → ERROR, exit 3.
5. Broken: a `by_hand = true` ticket → Raise ValueError naming the ticket and saying it is by_hand, for example "T015-scorer is by_hand; write it yourself and use botkit review". No run folder and no clone are created. main catches it, prints the message, and returns exit code 4, meaning refused before the run started.

## Edge cases
- The bot commits and then the build times out → VIOLATION, not ERROR, because `snapshot_after` still runs and `decide` puts VIOLATION first.
- The build hits a usage limit (`UsageLimitError`) → ERROR, and the reason names the usage limit.
- `sandbox` raises `RuntimeError` (a git command failed) → ERROR, with the git message as the reason.
- The reviewer returns `None` (crash, timeout or broken schema) → `review` is `None`, and the outcome is unchanged.
- The reviewer raises `UsageLimitError` after green tests → ERROR.
- The patch touches files outside `touches` → they go to `record.write_verdict` as `outside_touches`, and the outcome is unchanged.
- A missing ticket folder, an empty or unknown `base`, or a bad `ticket.toml` → refused with exit 4 and no run folder.
- `main` gets no command, an unknown command, `run` with no ticket, or `run` with two tickets → exit 4.
- Two runs of the same ticket within one second → separate run folders, because of the microseconds.

## Out of scope
- No retry, no resume, no waves, no status page.
- Never commits, pushes, or applies the patch to the real repo. I do that.
- Does not change decide.py, verify.py or any other module. It only calls them.
- Does not delete the clone.
- The open run cap is out of scope for T006.

## Proposed
**Assumptions**
1. **A builder that exits non-zero without raising** (a crash, not a timeout or usage limit) isn't turned into ERROR. The pipeline goes on, and the patch and tests decide. Design §3's table says "a tool crashed" is ERROR, so tell me if a non-zero `exit_code` should be ERROR too.
2. **`main` catches only** `ValueError`, `FileNotFoundError`, `KeyError` and `TypeError`. After the run folder exists, `run_ticket` catches everything itself, so these can only come from the refusal checks. An error inside `record` itself, such as a disk failure while writing `verdict.json`, propagates.
3. **The `ticket/` copy** is taken from the real repo's working tree, not from `base`.
4. **The reviewer's model and timeout** come from settings. `max_turns` stays hard-coded in `agents`.
5. **`main` takes `argv=None`**, so the console script, which calls `main()` with no arguments, works.
6. **Step times** use `datetime.now(timezone.utc).isoformat()`.

**Extra tests to consider**
7. `~/.botkit/botkit.toml` overrides `builder_model` and `test_dirs`. Check the `--model` argument and the guarded folder.
8. `steps.jsonl` has a start and end line for each step that ran, in order, and none for skipped steps.
9. The bot edits a test → `tests_changed` lists it, and `report.md` shows it under outside touches (the dropped example 6).
10. A reviewer that returns `None` → PASS with `review` `None`.
11. A bad `ticket.toml` (missing key) → exit 4, no run folder.
12. The real repo changes during the build → VIOLATION.

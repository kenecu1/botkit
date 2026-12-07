Drafted overnight by Claude from design section 5 and the Nov 24 plan. Rewrite it in your own words if you want it to count as your brief.

# Brief: mutate.py

## Goal
Make experiment sample candidates from a module and its approved tests by planting one operator bug at a time and keeping the bugs that some tests catch.

## Inputs
- `--source` (`str`): the module to mutate, relative to the repo root, like `src/botkit/ticket.py`.
- `--tests` (`str`): its approved test file, like `tests/test_ticket.py`.
- `--spec` (`str`): the spec that goes into every sample.
- `--extra` (`str`, repeatable): other repo files the samples need, like `src/botkit/shapes.py`.
- `--out` (`str`): the dataset folder that receives the candidates. Never inside a repo.
- `--prefix` (`str`): sample id prefix, like `TKT`.

## Outputs
- One sample folder per candidate in the dataset format (`sample.toml`, `answer.toml`, `spec.md`, `base/`, `clean/`, `bug/`, `visible/`, `hidden/`).
- `<prefix>_mutants.jsonl` with one line per mutant tried, and a printed summary: mutation score, survivors, candidates.
- Raises `RuntimeError` if the tests fail on the unchanged module.

## Examples
1. Normal: a function with `return age >= 18` and a test for 18 gives a candidate where `>=` became `>`, with that test hidden.
2. Worked out: a deleted guard clause gives `line_start = line_end =` the line after the gap in the bug version.
3. Unusual but allowed: a mutant no test catches makes no sample and is listed as a survivor.
4. Unusual but allowed: a mutant every test catches makes no sample, because no visible test would be left.
5. Broken: the tests already fail on the unchanged module. Raise `RuntimeError` naming the pytest exit code, before trying any mutant.

## Out of scope
- It does not validate samples. `validate` does that.
- It does not plant the hand made bug types (`ordering_state`, `caller_mismatch`).
- It does not pick the final 15 samples. You do.
- It does not call any model.

## Touches
- src/botkit/experiment/mutate.py (new file)
- tests/test_mutate.py (new file)

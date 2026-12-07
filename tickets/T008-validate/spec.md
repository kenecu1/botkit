# Spec: validate.py

Written overnight together with the code, not test first. Read the tests before the code.

## Goal
Check that each experiment sample is valid before any model call (design section 5, step 3).

## Signatures
File: `src/botkit/experiment/validate.py` (new)

```python
BUG_TYPES: tuple[str, ...]          # the preregistered bug types; edit at the freeze
def validate_sample(sample_dir: str, timeout: float = 120.0) -> list[str]: ...
def validate_all(root: str, only: tuple[str, ...] = (), timeout: float = 120.0) -> dict[str, list[str]]: ...
def changed_lines(old_text: str, new_text: str) -> list[int]: ...
def module_name_for(path: str) -> str | None: ...
def main(argv: list[str] | None = None) -> int: ...
```

Command: `python -m botkit.experiment.validate <root> [--only S01,S02] [--timeout 120]`

## Sample folder
`sample.toml`, `spec.md`, optional `brief.md`, `base/`, `clean/`, `bug/`, `visible/`, `hidden/`, `answer.toml`
(file, line_start, line_end, bug_type, sentence, made_by, optional hidden_tests). Full format: `docs/experiment_data.md`.

## Checks, in order (stops at the first group with a problem)
1. Layout: the three files and five folders exist; the id matches the folder; bug/ holds exactly clean/'s paths.
2. answer.toml: field types, line_end not before line_start, bug_type in `BUG_TYPES`, made_by is "hand" or "operator:<name>", hidden_tests a list of strings.
3. The answer file exists in clean/.
4. Change: clean/ and bug/ differ only in the answer file; every changed bug line is inside the answer range (a deletion counts at the first line after the gap); comments are identical; the planted lines are inside the base to clean diff.
5. Test split: each side holds a test file; no shared path; no shared test name.
6. Runs, each in a fresh temp tree built from base + version + one test side, with PYTHONPATH set to the tree's src and PYTEST_ADDOPTS, PYTEST_PLUGINS, PYTHONSTARTUP removed:
   clean + visible exits 0, clean + hidden exits 0, bug + visible exits 0, bug + hidden exits 1;
   every name in hidden_tests fails on the bug; the module under test is imported from the tree.

## Examples to tests
| Example | Test |
|---|---|
| 1 Normal | `test_valid_sample_has_no_problems` |
| 2 Worked out | `test_deleted_check_is_valid_when_the_answer_points_at_the_gap` |
| 3 Unusual | `test_bug_that_hidden_tests_miss_is_invalid`, `test_bug_that_breaks_visible_tests_is_invalid` |
| 4 Broken | `test_missing_answer_file_is_reported`, `test_sample_id_must_match_the_folder_name`, `test_unknown_bug_type_is_invalid` |

## Out of scope
No model calls, no scoring, no writing inside samples.

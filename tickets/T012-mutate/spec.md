# Spec: mutate.py

## Goal
Turn a module plus its approved tests into experiment sample candidates whose planted bug comes from a fixed mutation operator.

## Signatures
File: `src/botkit/experiment/mutate.py`

```python
def find_mutations(source: str) -> list[Mutation]: ...
def apply_mutation(source: str, mutation: Mutation) -> str: ...
def planted_lines(source: str, mutation: Mutation) -> tuple[int, int]: ...
def stub_function(source: str, name: str) -> str: ...
def split_tests(test_text: str, hidden: list[str]) -> tuple[str, str]: ...
def hidden_test_path(tests: str) -> str: ...
def sample_spec(spec_text: str) -> str: ...
def load_module(repo: str, source: str, tests: str, spec: str, extras: list[str]) -> ModuleUnderTest: ...
def run_tests(files: dict[str, str], test_path: str, timeout: float) -> tuple[int, list[str], str]: ...
def answer_sentence(mutant: Mutant) -> str: ...
def write_sample(folder: str, module: ModuleUnderTest, mutant: Mutant, bug_text: str) -> None: ...
def make_candidates(module: ModuleUnderTest, out: str, prefix: str, timeout: float = 60.0) -> list[Mutant]: ...
def summary_text(mutants: list[Mutant]) -> str: ...
def main(argv: list[str] | None = None) -> int: ...
```

Records (frozen dataclasses): `Mutation` (operator, function, start, end, new), `ModuleUnderTest` (source, text, tests, test_text, spec, support), `Mutant` (source, function, operator, bug_type, line_start, line_end, before, after, status, failed_tests, sample_id).

Command line:
`python -m botkit.experiment.mutate --source <module> --tests <test file> --spec <spec.md> [--extra <file>]... --out <dir> --prefix <ID> [--repo .] [--timeout 60]`

## Inputs and outputs

### Operators
Only code inside function bodies (top level functions and methods of top level classes) is mutated, never docstrings, never the inside of `f"..."` strings, never a span that holds `#`.

| Operator | Change | Bug type |
|---|---|---|
| `boundary` | `<` and `<=`, `>` and `>=` swapped | off_by_one |
| `int_shift` | a literal whole number that is an index, slice bound, `range` argument or compared value moves up and down by one; the `n` in `x + n` or `x - n` there moves too, never to 0; a plain name used as a slice bound gets `+ 1` and `- 1` | off_by_one |
| `compare_negate` | `==` and `!=`, `in` and `not in`, `is` and `is not` swapped | comparator |
| `compare_flip` | `<` and `>`, `<=` and `>=` swapped | comparator |
| `swap_args` | two neighboring positional arguments of one call swapped, only when their texts differ | swapped_args |
| `drop_check` | the whole lines of an `assert`, or of an `if` with no `else` whose body only raises, deleted; only when another statement shares its block and it is not the function's last statement | missing_check |
| `bool_flip` | `and` and `or` swapped, a `not` deleted, `True` and `False` swapped | wrong_boolean |

Every mutation is a splice of the original text at exact AST positions. Two mutations that give the same text are kept once. Order: text position, then the operator order above.

### One run
1. Run the test file on the unchanged module in a fresh temp folder. Not exit code 0: `RuntimeError`.
2. For each mutation, run the test file once with pytest `--junitxml` and a timeout, and read which test functions failed or errored.
3. Status: exit 0 is `survived`; exit 1 with failures is `killed`; anything else is `error`; a timeout is `timeout`. `error` and `timeout` are dropped.
4. A killed mutant whose failing test functions are fewer than all test functions becomes a candidate with id `<prefix><two digit count>`.

### One candidate folder
| Path | Content |
|---|---|
| `sample.toml` | `id`, `source`, `function`, `made_by = "operator"` |
| `answer.toml` | `file`, `line_start`, `line_end` (bug version lines; a deletion is the line after the gap), `bug_type`, `sentence`, `made_by = "operator:<name>"`, `hidden_tests` |
| `spec.md` | the spec from its `# ` title on, without the `## Acceptance tests` section |
| `base/` | `pyproject.toml` with the contract pytest settings, every `__init__.py` above the module, the extras, and the module with the target function's body replaced by `raise NotImplementedError` (signature and docstring kept) |
| `clean/` | the unchanged module |
| `bug/` | the module with the one mutation |
| `visible/` | the test file without the hidden test functions |
| `hidden/` | `<test file>_hidden.py` with only the hidden test functions |

Test split: a test function moves with its decorators, the comment lines right above it and the blank lines after it. Imports, helpers, fixtures and constants stay in both files. A parametrized function is one unit.

### Errors
- Tests fail on the unchanged module: `RuntimeError` with the pytest exit code and the end of its output.
- A test class (`class Test...`) in the test file: `ValueError`.
- A hidden name that is not a top level test function: `ValueError` naming it.
- An existing candidate folder: `FileExistsError` from `os.makedirs`.

## Examples
1. Normal: a function with `return age >= 18` and a test for 18 gives a candidate where `>=` became `>`, with that test hidden.
2. Worked out: a deleted guard clause gives `line_start = line_end =` the line after the gap in the bug version.
3. Unusual but allowed: a mutant no test catches makes no sample and is listed as a survivor.
4. Unusual but allowed: a mutant every test catches makes no sample, because no visible test would be left.
5. Broken: the tests already fail on the unchanged module. Raise `RuntimeError` naming the pytest exit code, before trying any mutant.

## Edge cases
- The function body must start on its own line (true in every Botkit module).
- A check alone in its block (the only statement of a loop) is never deleted, since that would leave an empty block.
- Test classes are refused; Botkit's tests have none.
- The module is imported from the temp folder: `PYTHONPATH` points at its `src/` and `PYTEST_` variables are dropped.

## Acceptance tests
All in `tests/test_mutate.py`:

| Test | Covers |
|---|---|
| `test_boundary_and_compare_flip_change_only_the_comparison_operator` | boundary, compare_flip |
| `test_compare_negate_swaps_equality_membership_and_identity_one_at_a_time` | compare_negate |
| `test_int_shift_moves_indexes_offsets_and_slice_names_by_one_but_never_writes_plus_zero` | int_shift |
| `test_int_shift_moves_range_arguments_and_compared_numbers_by_one` | int_shift |
| `test_swap_args_swaps_neighbors_only_when_their_texts_differ` | swap_args |
| `test_drop_check_deletes_the_whole_lines_of_a_guard_clause_or_an_assert` | drop_check |
| `test_drop_check_keeps_a_check_alone_in_its_block_or_at_the_end_of_the_function` | drop_check limits |
| `test_bool_flip_swaps_and_or_deletes_not_and_flips_true_false` | bool_flip |
| `test_docstrings_f_strings_and_spans_holding_a_comment_are_never_mutated` | skipped spans |
| `test_planted_lines_count_a_deletion_at_the_line_after_the_gap` | Example 2 |
| `test_stub_keeps_signature_docstring_and_other_functions_and_raises_not_implemented` | base/ stub |
| `test_split_moves_hidden_tests_with_decorators_and_comments_and_keeps_helpers_in_both` | test split |
| `test_split_refuses_test_classes_and_names_that_are_not_test_functions` | split errors |
| `test_sample_spec_drops_notes_above_the_title_and_the_acceptance_tests_section` | spec.md |
| `test_end_to_end_run_on_a_toy_module_writes_candidates_that_meet_the_contract` | Examples 1 to 4, command line |
| `test_tests_that_fail_on_the_unchanged_module_stop_the_run_before_any_mutant` | Example 5 |

## Out of scope
- It does not validate samples. `validate` does that.
- It does not plant the hand made bug types (`ordering_state`, `caller_mismatch`).
- It does not pick the final 15 samples.
- It does not call any model or the network.

## Proposed
1. Assumption: the visible test file keeps helpers that only hidden tests use. This follows the factory brief, but it can hint at the hidden tests (see NOTES.md).
2. Assumption: `answer.toml` `sentence` is generated from the change and the hidden test names; rewrite it for each pick.

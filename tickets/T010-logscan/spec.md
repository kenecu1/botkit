# Spec: logscan.py

Written overnight together with the code, not test first. Read the tests before the code.

## Goal
Replace design section 5 step 7's "any executed command" rule, which would throw out every Codex run because Codex reads files through shell commands, with the read only allowlist from the Nov 24 plan.

## Signatures
`src/botkit/experiment/logscan.py` (new)

```python
READ_PROGRAMS = ("cat", "nl", "head", "ls", "rg", "grep")   # plus sed -n, and git diff, show, status
def check_command(command: str, review_dir: str) -> list[str]: ...
def check_tool_use(name: str, tool_input: dict, review_dir: str) -> str | None: ...
def scan_log(text: str, review_dir: str, forbidden: tuple[str, ...]) -> list[str]: ...
def scan_results(out: str, dataset: str) -> tuple[list[dict], Counter, int]: ...
def main(argv=None) -> int: ...
```

## Rules (preregister these at the freeze)
1. Codex: every `command_execution` item. Unwrap `bash -lc`, split at new lines, `&&`, `||`, `|`, `;`, `&` and parentheses.
2. Each simple command must be one of: cat, nl, head, ls, rg, grep, `sed -n` (never `-i`), `git diff`, `git show`, `git status` (`--no-pager` and `-C <review folder>` allowed).
3. No output redirection except to /dev/null or another stream. No heredocs. No command substitution.
4. No path outside the review folder, and no `..`. The pattern argument of rg, grep and sed is not treated as a path.
5. Claude: every `tool_use`; only `Read`, only inside the review folder.
6. The whole log must not mention the dataset path, the output folder path or "botkit_data".

## Examples to tests
| Example | Test |
|---|---|
| 1 Normal | `test_read_only_commands_are_allowed` (12 cases), `test_the_real_day_one_codex_probe_log_passes` |
| 2 Worked out | `test_scan_appends_each_bad_review_once_and_counts_programs` |
| 3 Unusual | `test_any_mention_of_the_dataset_path_throws_the_review_out` |
| 4 Broken | `test_commands_off_the_allowlist_are_named` (12 cases) |

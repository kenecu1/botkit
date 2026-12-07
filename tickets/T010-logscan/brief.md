Drafted overnight by Claude from design section 5 and the Nov 24 plan. Rewrite it in your own words if you want it to count as your brief.

# Brief: logscan.py

## Goal
Throw out any review whose log shows a command off the read only allowlist or any sign it read the dataset.

## Inputs
- `out` (`str`): the runner's output folder. `dataset` (`str`): the dataset folder.

## Outputs
- Appends `{"review_id", "row_id", "reason"}` lines to thrown_out.jsonl, once per review.
- Writes logscan_report.md with the programs and tools seen, which is how the pilot checks the allowlist.
- Exit code 1 when it threw anything out (rerun the runner), else 0.

## Examples
1. Normal: cat, sed -n, nl, head, ls, rg, grep, git diff, git show and git status inside the review folder pass, including pipes.
2. Worked out: a run with one bad command is thrown out once, even when the scan runs twice.
3. Unusual: any mention of the dataset path anywhere in the log throws the review out.
4. Broken: python, pytest, sed -i, git log, writing a file, reading outside the folder, command substitution are each named.

## Out of scope
- Never deletes logs or results. Never reruns reviews (the runner does).

## Touches
- src/botkit/experiment/logscan.py (new file)

Drafted overnight by Claude from design section 5 and the Nov 24 plan. Rewrite it in your own words if you want it to count as your brief.

# Brief: analyze.py

## Goal
Turn the runner's results, the log scan's thrown out list and my scored.jsonl into the numbers, tables and charts for the talk and the report.

## Inputs
- `results` (`str`): results.jsonl from the runner, one line per attempt.
- `scored` (`str`): scored.jsonl from my hand written scorer, one line per counted attempt.
- `dataset` (`str`): the samples folder; only each sample's `answer.toml` `bug_type` is read.
- `out` (`str`): the report folder to write.
- `thrown_out` (`str`, optional): thrown_out.jsonl from the log scan. A missing file means nothing was thrown out.
- `prices` (`str`, optional): TOML of list prices in dollars per million tokens, one table per model.

## Outputs
- results.md: readable tables, counts before percentages, the method named for every interval and test.
- summary.json (every number), cells.csv (one row per reviewer, sample and version).
- catch_rate.svg and false_alarm_rate.svg: one bar per reviewer with a Wilson 95% whisker.
- A missing results or scored file raises `FileNotFoundError` naming it, before anything is written.

## Examples
1. Normal: a small experiment (3 samples, 2 reviewers, 3 runs) gives a results.md with the expected count lines, and both charts parse as SVG.
2. Worked out: Wilson 95% for 12 of 15 is 54.8% to 93.0%; mid p McNemar for b = 9, c = 2 is 79/2048.
3. Unusual but allowed: a cell with only 2 or 1 counted runs uses more than half of them and is listed as incomplete; a retry counts over the first attempt; a thrown out attempt never counts; fake reviewer models label everything DRY RUN.
4. Broken: a scored.jsonl path that does not exist raises `FileNotFoundError` naming it, and no report is written.

## Out of scope
- Does not score reviews (my scorer does) and never reads a review's findings.
- Does not run reviewers or scan logs (runner and logscan do).
- Never writes into the dataset or the run folder; only into `out`.

## Touches
- src/botkit/experiment/analyze.py (new file; no existing files change)

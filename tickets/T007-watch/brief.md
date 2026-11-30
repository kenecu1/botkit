# Brief: watch

## Goal
Read steps.jsonl and verdict.json as you go through the pipeline, and create a status of what's going on in the terminal based on each step in the pipeline.

## Inputs
- watch doesn't run inside pipeline, it's a separate command that reads files as pipeline writes them, as they appear. It should work in a second terminal and on old runs.
- watch(run_folder): the loop. run_folder is the path.
- read_steps(steps.jsonl in that run folder): turns steps.jsonl into a list of events. Just reads and returns data.
- read_verdict(verdict.json in that run folder): turns verdict into a dict or None. Just reads and returns data.
- render(events, verdict): takes in the events and verdict and outputs a readable format.
- print_screen(lines): clears the terminal and prints the new lines, or we would get repeated blocks.
- `botkit watch --latest`: watches the latest run across all of ~/.botkit/runs/.
- Once verdict exists that's the last part, so the loop stops.

## Outputs
- read_steps returns a list of events.
- read_verdict returns a dict, or None.
- render returns a list of strings, looking like:
    ✓ clone          base 3f2a91c        0.4s
    ✓ snapshot       saved               0.1s
    ▸ build          running...           52s
  and when finished:
    ✓ review         0 bugs, 1 risk       41s
    verdict.json found. Done.
- print_screen returns nothing, it just clears and prints.
- watch returns nothing, it just runs the other functions.
- If the run folder doesn't exist, raise FileNotFoundError and say that the run folder doesn't exist.
- steps.jsonl gets two fields on end lines:
    before: {"step": "verify", "event": "end", "time": "..."}
    after:  {"step": "verify", "event": "end", "time": "...", "ok": true, "note": "5 of 5 passed"}

## Examples
1. Normal: I should be able to see the visual and each part of the pipeline working as it goes from start to end.
2. Worked out: the only thing that gets calculated is the time per action, so it shows the time of each step and at the bottom the total time in minutes and seconds, milliseconds not needed. It's live, so it counts for each step while running.
3. Unusual: missing steps.jsonl just means we are at the start and it hasn't been created yet, so just wait a little.
4. Unusual: a step with ok false shows x and its note.
5. Broken: the run folder doesn't exist, raise FileNotFoundError and say that the run folder doesn't exist.

## Out of scope
This code shouldn't write or create any new code, it should just be reading and displaying visuals in the terminal.

## Touches
- src/botkit/watch.py
- src/botkit/pipeline.py
- src/botkit/record.py

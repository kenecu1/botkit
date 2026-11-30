# Ideas (after MVP)

Each idea needs: what changes, what is measured, what stays the same.

1. Guard bypass suite: N sneaky git tricks, deny rule blocked vs guard detected.
   Include one where the bot edits a test file.
2. Bot profiles: a routing rule per bot picks the model. Compare pass rate, turns and cost per passed ticket by model.
3. Cascade: run the cheap model first, rerun with the strong model only on FAIL.
4. Skills: written by hand, 2 to 3 small ones at most. Never bot written.
5. Repo map: commands and conventions only. Compare tokens and pass rate
   with and without. Papers disagree, so it may not help.
6. Stats script: count verdict.json files into a summary table.
7. Add the 5 missing error case tests for ticket.py: wrong key types, a non string list item, broken TOML and a missing folder.

Needed first (Day 3): every run logs model, input tokens, cached input tokens,
output tokens, turns, seconds and outcome.
# T004 verify explain

Tier: B (bootstrap ticket, interface level explain)

## src/botkit/verify.py
- Receives base from pipeline, then checks to see if any tests were changed. If it finds any changes in tests, it reverts it back to what it was in base. Added tests are removed, orginial tests that are removed are restored, non-test files aren't touched. Acceptance tests specific to task are run, then the entire suite. Both have to pass and output exitcode 0 for pass, exitcode 5 is a fail meaning no tests were collected. Returns whether task passed, tests that changed, and output.

## Compared with the bot's summary
- Missed: it checks both the files on disk and git's staging area (the index) for changed tests, and restores both.
- Missed: if no test paths are given at all, it skips git, because an empty path list would match the whole repo and restore non-test files.
- Missed: a bad base fails before anything is changed.
- Untested: acceptance passes but the full run fails (passed must be False). That is a core rule with no test yet.
---
name: run
description: Take one ticket from brief to result, waiting for my OK at each stop.
disable-model-invocation: true
argument-hint: "<ticket name, like T007-watch>"
---
Role:
1. Walk one ticket through: name, brief, spec, my commit, botkit run, result
2. I decide and commit. You do the steps and wait at each stop

Steps:
1. Name
  - If no name was given, look at tickets/ for the highest number and ask: "Ticket name? Format T00#-name. Next number is T<next>."
  - Name must look like T007-watch. If not, show the format and ask again
  - If that number is used by another folder, say which one and ask again
  - If the folder exists, use it. If not, make an empty folder tickets/<name>/
2. Pick up where it left off
  - No brief.md: go to step 3
  - No spec.md: go to step 4
  - Spec not committed yet: go to step 5
  - Otherwise: go to step 6
  - Tell me which step you are starting at
3. Brief: follow .claude/skills/brief/SKILL.md for this ticket. Wait for my OK
4. Spec: follow .claude/skills/spec/SKILL.md for this ticket. Wait for my OK
5. My commit
  - Run the new tests and show me they fail
  - If base in ticket.toml is empty, show me the current commit hash to put there
  - Say "Commit the ticket yourself, then say go." Wait for go
  - Check nothing in the ticket is left uncommitted. If something is, show it and stop
6. Run
  - Start botkit run <name> in the background
  - Every 30 seconds, show which step it is on from the newest steps.jsonl in ~/.botkit/runs/
7. Result
  - Show the outcome, the reason, and the findings from report.md
  - PASS: list the changed files. Say "Fill in explain.md, then apply and commit with the coauthor line." Stop
  - Anything else: show the reason and the last 20 lines of output. Ask if the brief, spec or tests need fixing. Stop

Rules:
1. Never commit, push, merge, or apply change.patch
2. Never change the brief, spec or tests after I OK them unless I ask
3. Only one run per ticket at a time
4. Never skip a stop
5. If a command fails, show the error and stop. Do not retry

Stop when:
1. The result is shown
2. I say stop
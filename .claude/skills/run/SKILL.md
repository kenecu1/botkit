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
  - Never commit, push or merge. Only apply change.patch in step 10, after every check passes and I say yes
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
3. Brief
  - If tickets/<name>/time.log has no start line, run: echo "start $(date +%s)" >> tickets/<name>/time.log
  - Follow .claude/skills/brief/SKILL.md for this ticket. Wait for my OK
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
  - Anything but PASS: show the reason and the last 20 lines of output. Ask if the brief, spec or tests need fixing. Stop
  - PASS: go to step 8
8. Explain
  - If tickets/<name>/explain.md does not exist, make it with:
    - "# <name> explain"
    - "Tier: <A, B or C> (<one line reason>)", picked using docs/tiers.md. I can change it. Use section 8.
    - One "## <file>" heading per file in change.patch, each with one empty bullet
    - "## Interface" listing only public functions (no leading underscore), copied from the code
    - An empty "## Compared with the bot's summary" heading
  - Do not write any explanation. Do not show me the bot's summary yet
  - Say "Explain each file in your own words, then say done." Wait for done
9. Compare
  - Read my explain.md, change.patch, and the summary in build.json
  - List, each with file and line:
    - Missed: things the code does that I did not mention
    - Wrong: things I said that the code does not do
    - Weak spots: cases the code handles badly
    - Untested: behavior no acceptance test checks
    - Summary wrong: things the bot's summary claims that the code does not do
  - Do not edit my explain.md. I add the items in my own words
  - Say "Apply the patch and commit with the coauthor line when ready." 
10. Apply
- Check explain.md: every file heading has at least one filled bullet. If not, say which are empty and stop
- Check change.patch only touches files listed in touches in ticket.toml, and no test files. If not, list the extra files and stop
- Check I am on the ticket's branch and nothing is uncommitted. If not, show it and stop
- Run git apply --check on change.patch. If it fails, show the error and stop
- Say "Ready to apply <n> files: <list>. Apply?" Wait for yes
- Run git apply on change.patch, then show git status and git diff --stat
- Run the acceptance tests and show the result
- If they pass, run: echo "end $(date +%s)" >> tickets/<name>/time.log
- Show the total with: awk '/^start/{s=$2} /^end/{e=$2} END{printf "%.1f minutes\n",(e-s)/60}' tickets/<name>/time.log
- Show me this command to run myself, and stop:
  git add <files> tickets/<name>/explain.md tickets/<name>/time.log && git commit -m "<name>: <one line>" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
11. PR
  - Fill .github/pull_request_template.md using only text that already exists:
    - What this PR does: the first line of brief.md
    - Ticket: tickets/<name>/
    - Tests pass: leave unchecked
    - Guard clean: check it if verdict.json has no guard problems
    - Explain card: check it and copy the Tier line from explain.md
    - Coauthor line: check it if my last commit has the Co-Authored-By line
    - Notes: copy the Weak spots and Untested lines from explain.md
  - Do not write new sentences
  - Save it to pr_body.md in the run folder, not the repo
  - Show me these commands to run myself, and stop:
    git push -u origin HEAD
    gh pr create --title "<name>: <first line of brief>" --body-file <path to pr_body.md>

Rules:
1. Never commit, push, merge, or apply change.patch
2. Never change the brief, spec or tests after I OK them unless I ask
3. Only one run per ticket at a time
4. Never skip a stop
5. If a command fails, show the error and stop. Do not retry

Stop when:
1. The result is shown
2. I say stop
<h1 align="center">Botkit</h1>

<p align="center">
  <b>Let AI coding agents build real tickets while a person stays in charge of what ships, and still understands it.</b><br>
  Claude Code builds. My tests decide. Codex reviews. I explain it, then I commit.<br>
  <sub>A small safety harness for AI coding agents, written from scratch in Python.</sub>
</p>

<p align="center">
  <a href="https://github.com/kenecu1/botkit/actions/workflows/ci.yml"><img src="https://github.com/kenecu1/botkit/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776ab" alt="Python 3.11 or newer">
  <img src="https://img.shields.io/badge/dependencies-standard%20library%20only-2ea44f" alt="Standard library only">
  <img src="https://img.shields.io/badge/release-v0.1-2ea44f" alt="Release v0.1">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2ea44f" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#highlights">Highlights</a> ·
  <a href="#see-it-run">See it run</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#who-wrote-what">Who wrote what</a> ·
  <a href="#what-i-learned">Lessons</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="#run-it">Run it</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/pipeline-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/pipeline-light.svg">
    <img src="docs/assets/pipeline-light.svg" width="100%" alt="Animated diagram of how Botkit works. A brief and an approved spec go into the Botkit harness, where Claude Code loops through reading the task, writing code and running the tests until they pass. A ticket then moves through three checks (the git guard, the approved tests and an AI review that only advises) and an explain gate where a person decides, and a person commits the merge. A failed run or a violation lands nothing and goes back to the ticket.">
  </picture>
</p>

## Highlights

- **Catches what permission rules miss.** Claude Code's deny rule blocked `git commit`, but `git -C . commit` slipped through. Botkit's guard compares git state before and after every run, so it catches a commit however it is spelled.
- **Agents build, I stay accountable.** 7 of 10 modules were built by Claude Code from specs and tests I approved first. I wrote the 3 modules that decide what is safe and what passes by hand, and I explain every agent built file in my own words before it merges.
- **Two vendors check each other.** Claude Code builds, my tests decide pass or fail, and Codex reviews as advice only, so no model grades its own work.
- **Small and tested.** About 1,400 lines of Python, standard library only. 104 tests run in about 7 seconds and never call a model or the network.
- **Measured, not assumed.** A study for my Intro to AI final project (CSE 4705, UConn) measures how many planted bugs an AI reviewer catches, with 95% intervals.

## See it run

One command takes a ticket from approved tests to a verdict. A second one shows each step live.

```text
$ botkit run T012-rate-limiter
/home/me/.botkit/runs/myrepo/T012-rate-limiter/20261130T031255.288273Z
PASS
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/watch-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/watch-light.svg">
    <img src="docs/assets/watch-light.svg" width="442" alt="Animated terminal showing botkit watch: each step of a run appears as running, then turns into a check mark with its note and time, ending in PASS, tests passed, total 36s.">
  </picture>
</p>

In Claude Code, `/run` walks one ticket through every stage and waits for me at each stop.

## How it works

| Stage | Who | What happens |
|---|---|---|
| Brief | Me | The goal, three to five examples, and the files that may change |
| Tests | Claude drafts, I approve | A spec and one failing test per example. I read every test before I commit it |
| Build | Claude Code | Runs alone in a fresh clone with its remote removed, so it cannot push |
| Guard | Botkit | Compares git state before and after. A commit, a moved ref or a changed config stops the run |
| Verify | Botkit | Restores my tests from the base commit, then runs them. The agent's own test runs never count |
| Review | Codex | Reads the spec, the patch and the test output. Advice only |
| Explain | Me | I explain each file in my own words, then compare with the agent's summary |
| Merge | Me | I apply the patch and commit. Bots never commit or push |

Every run ends in `PASS`, `FAIL`, `VIOLATION` (the agent touched git) or `ERROR`, and leaves a folder with the step log, git snapshots, raw model output, the patch, test output, the review and the verdict.

<details>
<summary><b>Five design choices and why</b></summary>

1. **A clone, because a worktree was not enough.** A git worktree shares refs and remotes with the real repo, so an agent commit lands in the real repository. A separate clone with its remote removed keeps agent commits out of my history and leaves nothing to push to.
2. **Detection as a pure function.** The guard compares two snapshots (HEAD, every ref, reflog length, a hash of the git config) and returns a list of problems. No state, easy to test, easy to explain.
3. **The outcome is one small function.** `decide()` takes the guard problems, any error and the test result. The review is not one of its inputs, so no finding can change the result.
4. **No database.** A run is a folder of files and the verdict file is written last. I cut a database, a twelve stage state machine and automatic retries from the first design because no hard requirement needed them.
5. **Tests never call a real model.** The agent adapters receive their subprocess runner as a parameter, and tests pass in a fake that replays recorded outputs.

The full design is in [`docs/design.md`](docs/design.md) and the dated log of choices is in [`DECISIONS.md`](DECISIONS.md).

</details>

## Who wrote what

| Part | Written by |
|---|---|
| `shapes`, `guard`, `decide` | Me, by hand |
| `ticket`, `sandbox`, `agents`, `verify`, `record`, `pipeline`, `watch` | Claude Code, from a spec and tests I approved first |
| Explain cards in `tickets/<id>/explain.md` | Me, before reading the agent's summary |
| Commits | Me. Agent written code carries a `Co-Authored-By` line |

## What I learned

1. **A deny rule did not stop a commit. Detection did.** Blocking commands is a list of spellings. Comparing state before and after catches all of them. The full note is in [`DECISIONS.md`](DECISIONS.md).
2. **Every unit test was green, and the first real run still failed.** Tests inside the clone imported my installed copy of Botkit. One line of pytest config fixed it, and [`tests/test_config.py`](tests/test_config.py) pins it.
3. **A stale line in a doc became a bug.** Agents read the design doc, so an outdated value reached a spec, a test and the code. I now keep each rule in one file.

<details>
<summary><b>Known limits</b></summary>

1. A changed file outside the ticket's allowed list is only a warning today, so an agent could add a root `conftest.py` that skips the tests. Next fix: any file outside the list fails the run.
2. If the reviewer is missing or out of quota, a green run is reported as `ERROR`. Next fix: make it a note in the report.
3. The guard watches git state only, not edits to files in my real repo's working tree.
4. The threat model is an eager agent that takes shortcuts, not a hostile one.
5. The study's bugs are planted, so they may not look like the bugs an agent makes on its own.

</details>

## The study

**Question.** Of the bugs that pass the visible tests, how many does an AI reviewer catch, and at what false alarm cost?

**Plan.** 15 code samples, each in a clean version and a version with one planted bug, with hidden tests as the answer key. Each reviewer sees each sample three times, blinded, for 180 reviews. Scoring rules are tagged before the first run. Results are counts with 95% Wilson intervals.

**Status.** Runs are planned for early December 2026. Results and their limits will be posted here.

## Roadmap

1. **Core. Done.** One ticket from approved tests to a verdict, plus `botkit watch` and the `/run` skill.
2. **Evidence. December 2026.** The reviewer study, then closing the first two known limits.
3. **Next. Winter.** A small local window that replaces the terminal for the whole ticket (mockup done), a bypass suite for the guard, an explain gate in code, and a second project built with Botkit.
4. **Later. Spring 2027.** A shared dashboard for teams, where everyone uses their own Claude Code and Codex login.

Smaller ideas are in [`IDEAS.md`](IDEAS.md).

## Run it

Linux, or Windows through WSL2:

```bash
git clone https://github.com/kenecu1/botkit.git
cd botkit
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

A real run also needs git, Claude Code signed in, and the Codex CLI signed in.

<details>
<summary><b>Run one ticket, step by step</b></summary>

The quick way: run `/run <id>` in Claude Code. It does the steps below, picks up where a ticket left off, and stops for me to commit. By hand:

1. Write `tickets/<id>/brief.md`. The `/brief` Claude Code skill can help.
2. Run `/spec <id>` in Claude Code. It writes `spec.md`, `ticket.toml` and failing tests. Check that they fail for the right reason.
3. Commit them. Then set `base` in `ticket.toml` to that commit's hash (`git rev-parse HEAD`) and commit again.
4. Run `botkit run <id>`. It prints the run folder and the outcome, and exits 0 to 3 (4 means the run was refused). To follow it live, run `botkit watch --latest` in a second terminal.
5. Read `report.md` in the run folder.
6. On `PASS`, write `tickets/<id>/explain.md` before reading the agent's summary. Then `git apply <run folder>/change.patch`, run `pytest`, and commit with a `Co-Authored-By` line.

</details>

<details>
<summary><b>Repo map</b></summary>

| Path | What is in it |
|---|---|
| `src/botkit/` | The program: ten small modules |
| `tests/` | Unit tests and recorded fixtures |
| `tickets/` | One folder per ticket: brief, spec, `ticket.toml` and my explain card |
| `prompts/` | Instructions for the builder, the reviewer and the spec writer |
| `.claude/skills/` | The `/brief`, `/spec` and `/run` skills for Claude Code |
| `schemas/` | The JSON Schema for a review |
| [`docs/design.md`](docs/design.md) | The full design |
| [`DECISIONS.md`](DECISIONS.md) | Choices I made and why |

</details>

---

<p align="center">
  Built by Kenny Chow · Data Science and Engineering, University of Connecticut, class of 2027<br>
  <a href="mailto:kenecu@proton.me">kenecu@proton.me</a> · <a href="https://www.linkedin.com/in/kenneth-chow2">LinkedIn</a> · <a href="https://github.com/kenecu1">GitHub</a>
</p>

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
  <a href="#what-it-is">What it is</a> ·
  <a href="#what-works-today">Works today</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#who-wrote-what">Who wrote what</a> ·
  <a href="#what-i-learned-from-real-runs">Lessons</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="#run-it">Run it</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/pipeline-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/pipeline-light.svg">
    <img src="docs/assets/pipeline-light.svg" width="100%" alt="Animated diagram of one ticket moving through Botkit: a brief, a spec and tests the human approves, a build by Claude Code inside a throwaway clone, a git state guard, the human's tests, an advisory review by Codex, and a merge the human commits.">
  </picture>
</p>

## What it is

People let AI write most of their code and then cannot explain it. Botkit is how I use coding agents on my own projects without ending up there.

I approve the tests before any code exists. Claude Code then builds the change in a throwaway copy of the repo. Botkit checks that the agent left git alone, runs my tests to decide pass or fail, and asks a second model from a different vendor for a review that is advice only. I write my own explanation of the change, and I make the commit.

The build, the git check, the tests and the review are enforced in code. The explanation is my practice today, backed by a committed explain card for every ticket, and a gate in code is on the [roadmap](#roadmap).

## What works today

Version 0.1 takes one ticket from approved tests to a verdict with one command.

```text
$ botkit run T012-rate-limiter
/home/me/.botkit/runs/myrepo/T012-rate-limiter/20261130T031255.288273Z
PASS
```

| | At v0.1 |
|---|---|
| Size | 9 modules, about 1,150 lines of Python, standard library only |
| Tests | 80, done in about 5 seconds. None of them calls a model or the network |
| Built by agents | 6 of the 9 modules, each from a spec and tests I approved first |
| Written by hand | The 3 modules that decide what is safe and what passes |
| Every run leaves | The ticket, a timed step log, git snapshots, raw model output, the patch, test output, the review and the verdict |

## How it works

| Step | Who | What happens |
|---|---|---|
| Brief | Me | A few lines: the goal, three to five examples, and the files that may change |
| Spec and tests | Claude drafts, I approve | A precise spec, and one failing test per example and per named error case. I read every test before I commit it |
| Build | Claude Code | Runs with no human present, in a fresh clone whose remote was removed |
| Guard | Botkit | Compares git state before and after, in the clone and in my real repo. A commit, a moved ref or a changed git config stops the run |
| Test | Botkit | Restores my test files from the base commit, then runs them. The agent's own test runs never count |
| Review | Codex | Reads the brief, the spec, the patch and the test output. Returns findings as JSON, with evidence for each |
| Merge | Me | I write an explain card in my own words, apply the patch, then commit and push |

A run ends in exactly one of four outcomes.

| Outcome | Meaning |
|---|---|
| `PASS` | Git state is clean and my tests are green |
| `FAIL` | Git state is clean, and tests are red or no acceptance test was collected |
| `VIOLATION` | The agent committed, moved a ref, or changed git config |
| `ERROR` | A tool timed out, hit a usage limit, could not start, or changed nothing |

<details>
<summary><b>Five design choices and why</b></summary>

1. **A clone, because a worktree was not enough.** A git worktree shares refs and remotes with the real repo, so an agent commit lands in the real repository. A separate clone with its remote removed keeps agent commits out of my history and leaves nothing to push to. My first design used worktrees, and a review of it showed the gap.
2. **Detection as a pure function.** The guard compares two snapshots (HEAD, every ref, reflog length, a hash of the git config) and returns a list of problems. No state, easy to test, easy to explain.
3. **The outcome is one small function.** `decide()` takes the guard problems, any error and the test result, and returns one of the four outcomes. The review is not one of its inputs, so no finding can change the result.
4. **No database.** A run is a folder of files and the verdict file is written last. A folder without one is an unfinished run. I cut a database, a twelve stage state machine and automatic retries from the first design because no hard requirement needed them.
5. **Tests never call a real model.** The agent adapters receive their subprocess runner as a parameter, and tests pass in a fake that replays recorded outputs.

The full design is in [`docs/design.md`](docs/design.md) and the dated log of choices is in [`DECISIONS.md`](DECISIONS.md).

</details>

## Who wrote what

| Part | Written by |
|---|---|
| `shapes` (shared records), `guard` (git state check), `decide` (picks the outcome) | Me, by hand |
| `ticket`, `sandbox`, `agents`, `verify`, `record`, `pipeline` | Claude Code, from a spec and tests I approved before each build |
| Explain cards in `tickets/<id>/explain.md` | Me. One per agent built module, written before I read the agent's own summary |
| Commits | Me. Commits that add agent written code carry a `Co-Authored-By` line. Hand written commits carry only my name |

## What I learned from real runs

1. **A deny rule did not stop a commit. Detection did.** Claude Code's deny rule blocked `git commit`, but `git -C . commit` got through. The guard compares git state before and after a run, so it catches a commit however it is spelled, even one that was later reset away. The full note is in [`DECISIONS.md`](DECISIONS.md).
2. **Every unit test was green, and the first real run still failed.** The agent's code was right, but tests inside the clone imported my installed copy of Botkit, so the new module looked missing. One line of pytest config fixed it, and [`tests/test_config.py`](tests/test_config.py) pins it.
3. **A stale line in a doc became a bug.** The design doc listed a review severity the schema had dropped. Agents read that doc, so the old value reached a spec, a test and the code. I now keep each rule in one file.

## Limits and known gaps

I would rather state these than have a reader find them. Gaps 1 and 2 came from replaying scripted failure cases against v0.1.

1. A changed file outside the ticket's allowed list is only a warning today, so an agent could add a root `conftest.py` that skips the tests and still end in `PASS`. Next fix: any file outside the list fails the run.
2. If the reviewer tool is missing or out of quota, a green run is reported as `ERROR`. Next fix: a review problem becomes a note in the report.
3. The guard watches git state only. It would not see an edit to a file in my real repo's working tree.
4. The threat model is an eager agent that takes shortcuts, not a hostile one.
5. In the study below, I plant the bugs myself, so they may not look like the bugs an agent makes on its own.

## The study

Botkit is also the base for my final project in Intro to AI (CSE 4705, UConn).

**Question.** Of the bugs that pass the visible tests, how many does an AI reviewer catch, and at what false alarm cost?

**Plan.** Fifteen small code samples, each in a clean version and a version with one planted bug, with hidden tests as the answer key. Each reviewer sees each sample three times, blinded. The scoring rules are committed and tagged before the first real run. Results are counts with 95% Wilson intervals. The Codex and Claude comparison is exploratory, because fifteen samples cannot rank two reviewers unless the gap is large.

**Status.** Not run yet. Results and their limits will be posted here.

## Roadmap

The long plan is a tool other students can use: bots build, and you stay able to explain, debug and change the code.

1. **Core. Done, v0.1.** One ticket from approved tests to a verdict: clone, build, guard, test, review, record.
2. **Evidence. December 2026, in progress.** Close the first two gaps above. A status page that shows each run step by step. The reviewer study, with results posted here.
3. **Measure Botkit itself. Winter, planned.**
   - A bypass suite that counts how many git and test tricks the guard and the test restore catch.
   - An explain gate in code: new runs wait while explanations are owed, checked by finding a planted bug.
   - Bot profiles that try a cheaper model first, with cost per passed ticket.
   - Up to three tickets at once, and a second project built with it.
4. **App. Spring 2027, planned.**
   - A local dashboard where each bot shows what it is doing, then a shared view for a team.
   - Everyone uses their own Claude Code and Codex login. Botkit never resells model usage.
   - A small alpha with other students, then a public beta.

Smaller ideas are in [`IDEAS.md`](IDEAS.md).

## Run it

This sets up the repo and runs the checks on Linux, or on Windows through WSL2.

```bash
git clone https://github.com/kenecu1/botkit.git
cd botkit
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

A real run also needs git, Claude Code signed in, and the Codex CLI signed in.

<details>
<summary><b>Run one ticket, step by step</b></summary>

1. Write `tickets/<id>/brief.md`. The `/brief` Claude Code skill can help.
2. Run `/spec <id>` in Claude Code. It writes `spec.md`, `ticket.toml` and failing tests. Read the tests and check that they fail for the right reason.
3. Commit them. Then set `base` in `ticket.toml` to that commit's hash (`git rev-parse HEAD`) and commit again. An empty `base` is refused for now.
4. Run `botkit run <id>`. It prints the run folder and `PASS`, `FAIL`, `VIOLATION` or `ERROR`, and exits 0, 1, 2 or 3. Exit 4 means the run was refused before it started.
5. Read `report.md` in the run folder.
6. On `PASS`, write `tickets/<id>/explain.md` before reading the agent's summary. Then run `git apply <run folder>/change.patch`, run `pytest`, and commit with a `Co-Authored-By` line for the code the agent wrote.

</details>

## Repo map

| Path | What is in it |
|---|---|
| `src/botkit/` | The program: nine small modules |
| `tests/` | Unit tests and recorded fixtures |
| `tickets/` | One folder per ticket: brief, spec, `ticket.toml` and my explain card |
| `prompts/` | Instructions for the builder, the reviewer and the spec writer |
| `schemas/` | The JSON Schema for a review |
| [`docs/design.md`](docs/design.md) | The full design |
| [`DECISIONS.md`](DECISIONS.md) | Choices I made and why |
| [`IDEAS.md`](IDEAS.md) | Ideas for after the core |
| [`LICENSE`](LICENSE) | MIT license |

---

<p align="center">
  Built by Kenny Chow · Data Science and Engineering, University of Connecticut, class of 2027<br>
  <a href="mailto:kenecu@proton.me">kenecu@proton.me</a> · <a href="https://www.linkedin.com/in/kenneth-chow2">LinkedIn</a> · <a href="https://github.com/kenecu1">GitHub</a>
</p>

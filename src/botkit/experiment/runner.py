"""Run every planned review of the experiment, in shuffled order, each in a fresh git folder."""

import argparse
import hashlib
import json
import os
import random
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import tomllib
from collections import Counter
from datetime import UTC, datetime

from botkit.experiment.reviewers import (
    REPO_ROOT,
    claude_reviewer,
    codex_reviewer,
    make_fake_reviewer,
    review_to_data,
)
from botkit.experiment.validate import (
    list_files,
    read_text,
    run_pytest,
    sample_dirs,
    validate_all,
)

PROMPT_TEMPLATE = """{rules}

{brief_section}## Spec

{spec}

## Diff

```diff
{diff}
```

## Test output

{tests}
"""
FROZEN_KEYS = (
    "reviewers", "runs", "seed", "reviewer_prompt_sha256", "schema_sha256",
    "prompt_template_sha256", "dataset_sha256", "tool_versions",
)
VERSION_COMMANDS = {"codex": ["codex", "--version"], "claude": ["claude", "--version"]}
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "reviewer",
    "GIT_AUTHOR_EMAIL": "reviewer@localhost",
    "GIT_COMMITTER_NAME": "reviewer",
    "GIT_COMMITTER_EMAIL": "reviewer@localhost",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
}
FAKE_REVIEWERS = {"fake_a": ("fake-model-a", 0.8, 0.13), "fake_b": ("fake-model-b", 0.6, 0.2)}


def utc_now() -> str:
    """Return the current UTC time as an ISO string."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def text_sha256(text: str) -> str:
    """Return the SHA-256 hex digest of some text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_jsonl(path: str) -> list[dict]:
    """Return every JSON object in a JSON lines file, or an empty list when the file is missing."""
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as lines_file:
        return [json.loads(line) for line in lines_file if line.strip()]


def append_jsonl(path: str, row: dict) -> None:
    """Append one JSON object as a line."""
    with open(path, "a", encoding="utf-8") as lines_file:
        lines_file.write(json.dumps(row) + "\n")


def write_json(path: str, value) -> None:
    """Write a value as indented JSON."""
    with open(path, "w", encoding="utf-8") as json_file:
        json.dump(value, json_file, indent=2)


def make_plan(sample_ids: list[str], reviewer_names: list[str], runs: int, seed: int) -> list[dict]:
    """Return one planned row per sample, version, reviewer and run, shuffled by the seed."""
    rows = []
    for sample_id in sorted(sample_ids):
        for version in ("clean", "bug"):
            for reviewer in sorted(reviewer_names):
                for run in range(1, runs + 1):
                    rows.append({
                        "row_id": f"{sample_id}-{version}-{reviewer}-{run}",
                        "sample_id": sample_id, "version": version, "reviewer": reviewer, "run": run,
                    })
    random.Random(seed).shuffle(rows)
    return rows


def counted_attempts(results: list[dict], thrown_out: list[dict]) -> dict[str, dict]:
    """Return, per row id, the latest ok attempt whose review was not thrown out."""
    thrown_ids = {row["review_id"] for row in thrown_out}
    counted = {}
    for row in results:
        if row["status"] == "ok" and row["review_id"] not in thrown_ids:
            counted[row["row_id"]] = row
    return counted


def dataset_fingerprint(dirs: list[str]) -> str:
    """Return one hash over every file of every sample, so later edits are noticed."""
    digest = hashlib.sha256()
    for sample_dir in sorted(dirs):
        for path in list_files(sample_dir):
            digest.update(f"{os.path.basename(sample_dir)}/{path}\n".encode())
            with open(os.path.join(sample_dir, path), "rb") as sample_file:
                digest.update(sample_file.read())
    return digest.hexdigest()


def tool_versions(reviewer_names: list[str]) -> dict[str, str]:
    """Return the version each reviewer's command line tool reports."""
    versions = {}
    for name in sorted(reviewer_names):
        command = VERSION_COMMANDS.get(name)
        if command is None:
            versions[name] = "none"
            continue
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
        except (FileNotFoundError, subprocess.TimeoutExpired) as error:
            versions[name] = f"unavailable: {type(error).__name__}"
            continue
        versions[name] = (result.stdout or result.stderr).strip() or f"exit code {result.returncode}"
    return versions


def current_meta(dirs: list[str], reviewers: dict[str, str], runs: int, seed: int, repo: str) -> dict:
    """Return the settings that must stay frozen for the whole experiment."""
    return {
        "reviewers": reviewers,
        "runs": runs,
        "seed": seed,
        "reviewer_prompt_sha256": text_sha256(read_text(os.path.join(repo, "prompts", "reviewer.md"))),
        "schema_sha256": text_sha256(read_text(os.path.join(repo, "schemas", "review.json"))),
        "prompt_template_sha256": text_sha256(PROMPT_TEMPLATE),
        "dataset_sha256": dataset_fingerprint(dirs),
        "tool_versions": tool_versions(list(reviewers)),
        "first_started_at": utc_now(),
    }


def check_meta(saved: dict, current: dict, allow_version_change: bool) -> list[str]:
    """Return what changed since the first run; a tool version change is allowed only on request."""
    problems = []
    for key in FROZEN_KEYS:
        if saved.get(key) == current.get(key):
            continue
        if key == "tool_versions" and allow_version_change:
            continue
        problems.append(f"{key} changed since the first run: {saved.get(key)} became {current.get(key)}")
    return problems


def git(folder: str, *args: str) -> str:
    """Run one git command in a review folder with a neutral identity and no user config."""
    result = subprocess.run(
        ["git", *args], cwd=folder, env={**os.environ, **GIT_ENV}, capture_output=True, text=True,
        check=True, timeout=60,
    )
    return result.stdout


def make_review_folder(sample_dir: str, version: str, folder: str) -> str:
    """Fill a new git folder with base, the visible tests and one version's change, and return the diff."""
    os.makedirs(folder)
    before = set()
    for layer in ("base", "visible"):
        shutil.copytree(os.path.join(sample_dir, layer), folder, dirs_exist_ok=True)
        before.update(list_files(os.path.join(sample_dir, layer)))
    git(folder, "init", "-q")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "--no-verify", "--allow-empty", "-m", "base")
    shutil.copytree(os.path.join(sample_dir, version), folder, dirs_exist_ok=True)
    added = [path for path in list_files(os.path.join(sample_dir, version)) if path not in before]
    if added:
        git(folder, "add", "-N", "--", *added)
    return git(folder, "diff", "--no-color", "--no-ext-diff")


def visible_test_line(folder: str, timeout: float) -> str:
    """Run the visible tests on a copy of a review folder and return pytest's summary without the timing."""
    with tempfile.TemporaryDirectory(prefix="botkit_visible_") as scratch:
        tree = shutil.copytree(folder, os.path.join(scratch, "tree"), ignore=shutil.ignore_patterns(".git"))
        _code, output = run_pytest(tree, timeout)
    lines = [line.strip("= ") for line in output.strip().splitlines() if line.strip()]
    last = lines[-1] if lines else "no output"
    return "Visible tests: " + re.sub(r" in [0-9.]+s.*$", "", last)


def build_prompt(rules: str, brief: str, spec: str, diff: str, tests: str) -> str:
    """Return the reviewer prompt: the rules, the brief if any, the spec, the diff and the test output."""
    brief_section = f"## Brief\n\n{brief.strip()}\n\n" if brief.strip() else ""
    return PROMPT_TEMPLATE.format(
        rules=rules.strip(), brief_section=brief_section, spec=spec.strip(), diff=diff.rstrip(), tests=tests,
    )


def run_one(planned: dict, sample_dir: str, reviewer_fn, model: str, timeout: float, out: str, rules: str,
            attempt: int) -> dict:
    """Run one review of one sample version and return its results row."""
    review_id = "r_" + secrets.token_hex(6)
    out_path = os.path.join(out, "raw", review_id)
    os.makedirs(out_path)
    brief_path = os.path.join(sample_dir, "brief.md")
    brief = read_text(brief_path) if os.path.isfile(brief_path) else ""
    folder = os.path.join(tempfile.gettempdir(), review_id)
    try:
        diff = make_review_folder(sample_dir, planned["version"], folder)
        prompt = build_prompt(rules, brief, read_text(os.path.join(sample_dir, "spec.md")), diff,
                              visible_test_line(folder, timeout))
        with open(os.path.join(out_path, "prompt.txt"), "w", encoding="utf-8") as prompt_file:
            prompt_file.write(prompt)
        started_at = utc_now()
        clock = time.monotonic()
        status, result, review = reviewer_fn(prompt, model, timeout, out_path, folder, {**planned, "attempt": attempt})
        seconds = result.seconds if result is not None else round(time.monotonic() - clock, 3)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return {
        **planned,
        "attempt": attempt,
        "review_id": review_id,
        "status": status,
        "model": result.model if result is not None else model,
        "started_at": started_at,
        "seconds": seconds,
        "input_tokens": result.input_tokens if result is not None else None,
        "cached_input_tokens": result.cached_input_tokens if result is not None else None,
        "output_tokens": result.output_tokens if result is not None else None,
        "exit_code": result.exit_code if result is not None else None,
        "raw_path": result.raw_path if result is not None else os.path.join(out_path, "review_raw.jsonl"),
        "review_dir": folder,
        "review": review_to_data(review) if status == "ok" and review is not None else None,
        "prompt_sha256": text_sha256(prompt),
        "reviewer_prompt_sha256": text_sha256(rules),
    }


def prepare(dataset: str, out: str, reviewers: dict[str, str], runs: int, seed: int, only: tuple[str, ...],
            allow_version_change: bool, repo: str) -> list[dict] | None:
    """Validate the samples on the first start, check the frozen settings, and return the plan or None."""
    dirs = [path for path in sample_dirs(dataset) if not only or os.path.basename(path) in only]
    if not dirs:
        print(f"No samples found in {dataset}")
        return None
    os.makedirs(out, exist_ok=True)
    meta = current_meta(dirs, reviewers, runs, seed, repo)
    meta_path = os.path.join(out, "run_meta.json")
    if not os.path.isfile(meta_path):
        invalid = {sample_id: problems for sample_id, problems in validate_all(dataset, only).items() if problems}
        if invalid:
            for sample_id, problems in invalid.items():
                print(f"{sample_id} is invalid: {'; '.join(problems)}")
            print("Refusing to run. Fix or remove the invalid samples first.")
            return None
        write_json(meta_path, meta)
    else:
        with open(meta_path, encoding="utf-8") as meta_file:
            saved = json.load(meta_file)
        problems = check_meta(saved, meta, allow_version_change)
        if problems:
            for problem in problems:
                print(problem)
            print("Refusing to run: the experiment is frozen. Use a new --out folder to start over.")
            return None
        if saved.get("tool_versions") != meta["tool_versions"]:
            saved.setdefault("tool_version_changes", []).append({"at": utc_now(), "to": meta["tool_versions"]})
            saved["tool_versions"] = meta["tool_versions"]
            write_json(meta_path, saved)
    plan_path = os.path.join(out, "plan.json")
    if not os.path.isfile(plan_path):
        sample_ids = [os.path.basename(path) for path in dirs]
        write_json(plan_path, make_plan(sample_ids, list(reviewers), runs, seed))
    with open(plan_path, encoding="utf-8") as plan_file:
        return json.load(plan_file)


def run_experiment(dataset: str, out: str, reviewers: dict[str, str], reviewer_fns: dict, runs: int = 3,
                   seed: int = 4705, timeout: float = 600.0, only: tuple[str, ...] = (), max_attempts: int = 3,
                   limit: int | None = None, allow_version_change: bool = False, repo: str = REPO_ROOT) -> int:
    """Run the reviews that still need a counted attempt and return an exit code (0 means all counted)."""
    plan = prepare(dataset, out, reviewers, runs, seed, only, allow_version_change, repo)
    if plan is None:
        return 2
    rules = read_text(os.path.join(repo, "prompts", "reviewer.md"))
    results_path = os.path.join(out, "results.jsonl")
    thrown_out = read_jsonl(os.path.join(out, "thrown_out.jsonl"))
    counted = counted_attempts(read_jsonl(results_path), thrown_out)
    attempts = Counter(row["row_id"] for row in read_jsonl(results_path))
    started = 0
    for planned in plan:
        row_id = planned["row_id"]
        if row_id in counted or attempts[row_id] >= max_attempts:
            continue
        if limit is not None and started >= limit:
            break
        started += 1
        attempts[row_id] += 1
        sample_dir = os.path.join(dataset, planned["sample_id"])
        reviewer = planned["reviewer"]
        try:
            row = run_one(planned, sample_dir, reviewer_fns[reviewer], reviewers[reviewer], timeout, out, rules,
                          attempts[row_id])
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, RuntimeError) as error:
            append_jsonl(results_path, {**planned, "attempt": attempts[row_id], "review_id": "none",
                                        "status": "error", "error": repr(error), "review": None})
            print(f"Stopped: {row_id} raised {error!r}")
            return 4
        append_jsonl(results_path, row)
        print(f"[{started}] {row_id} attempt {row['attempt']}: {row['status']} in {row['seconds']}s")
        if row["status"] == "usage_limit":
            print("Usage limit reached. Rerun the same command after the window resets; counted rows are skipped.")
            return 3
    counted = counted_attempts(read_jsonl(results_path), thrown_out)
    print(f"{len(counted)} of {len(plan)} reviews counted")
    return 0 if len(counted) == len(plan) else 1


def write_fake_scores(out: str) -> int:
    """Write scored.jsonl for a dry run from the fake reviewers' truth files and return the row count."""
    counted = counted_attempts(read_jsonl(os.path.join(out, "results.jsonl")),
                               read_jsonl(os.path.join(out, "thrown_out.jsonl")))
    lines = []
    for row_id in sorted(counted):
        row = counted[row_id]
        with open(os.path.join(out, "raw", row["review_id"], "fake_truth.json"), encoding="utf-8") as truth_file:
            truth = json.load(truth_file)
        lines.append({
            "review_id": row["review_id"], "row_id": row_id, "sample_id": row["sample_id"],
            "version": row["version"], "reviewer": row["reviewer"], "run": row["run"], **truth,
            "judge_minutes": 4.0 if truth["false_alarm"] else None,
        })
    with open(os.path.join(out, "scored.jsonl"), "w", encoding="utf-8") as scored_file:
        scored_file.writelines(json.dumps(line) + "\n" for line in lines)
    return len(lines)


def default_reviewers(repo: str) -> dict[str, str]:
    """Return reviewer A (Codex) and reviewer B (Claude) with the models set in botkit.toml."""
    with open(os.path.join(repo, "botkit.toml"), "rb") as config_file:
        config = tomllib.load(config_file)
    return {"codex": config["reviewer_model"], "claude": config["builder_model"]}


def main(argv: list[str] | None = None) -> int:
    """Run the experiment reviews from the command line."""
    parser = argparse.ArgumentParser(description="Run the planted bug review experiment.")
    parser.add_argument("--dataset", required=True, help="folder of validated samples, outside every repo")
    parser.add_argument("--out", required=True, help="folder for plan, results and raw logs, outside every repo")
    parser.add_argument("--reviewer", action="append", default=[], help="name=model, for example codex=gpt-6.1-sol")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--seed", type=int, default=4705)
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds allowed per review")
    parser.add_argument("--only", default="", help="comma separated sample ids, for the pilot")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--limit", type=int, default=None, help="stop after this many reviews")
    parser.add_argument("--allow-version-change", action="store_true")
    parser.add_argument("--fake", action="store_true", help="dry run with fake reviewers that peek at the answers")
    parser.add_argument("--fake-scores", action="store_true", help="write scored.jsonl from a dry run, then stop")
    args = parser.parse_args(argv)
    if args.fake_scores:
        print(f"Wrote {write_fake_scores(args.out)} fake scored rows")
        return 0
    if args.fake:
        reviewers = {name: model for name, (model, _catch, _alarm) in FAKE_REVIEWERS.items()}
        reviewer_fns = {
            name: make_fake_reviewer(args.dataset, catch, alarm)
            for name, (_model, catch, alarm) in FAKE_REVIEWERS.items()
        }
    else:
        pairs = [item.split("=", 1) for item in args.reviewer]
        reviewers = {name: model for name, model in pairs} if pairs else default_reviewers(REPO_ROOT)
        known = {"codex": codex_reviewer, "claude": claude_reviewer}
        unknown = [name for name in reviewers if name not in known]
        if unknown:
            parser.error(f"unknown reviewer {unknown}; use codex or claude")
        reviewer_fns = {name: known[name] for name in reviewers}
    only = tuple(name for name in args.only.split(",") if name)
    return run_experiment(
        args.dataset, args.out, reviewers, reviewer_fns, args.runs, args.seed, args.timeout, only,
        args.max_attempts, args.limit, args.allow_version_change,
    )


if __name__ == "__main__":
    raise SystemExit(main())

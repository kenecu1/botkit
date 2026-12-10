"""Grade every counted review in a run folder against its sample's answer key."""
import argparse
import json
import os
import tomllib

from botkit.experiment.runner import read_jsonl

WINDOW = 5
COUNTED_SEVERITY = "bug"


def matches(finding, answer):
    """Return True when a finding is in the answer's file and within WINDOW lines of it."""
    if finding["file"] != answer["file"]:
        return False
    low = answer["line_start"] - WINDOW
    high = answer["line_end"] + WINDOW
    return finding["line_start"] <= high and finding["line_end"] >= low


def score_review(row, answer):
    """Return one scored.jsonl line for one counted review."""
    ids = {
        "review_id": row["review_id"],
        "row_id": row["row_id"],
        "sample_id": row["sample_id"],
        "version": row["version"],
        "reviewer": row["reviewer"],
        "run": row["run"],
    }
    if row["version"] == "clean":
        return {**ids, "caught": None, "loose_caught": None, "other_bug_findings": None,
                "false_alarm": None, "judge_minutes": None}

    bugs = [f for f in row["review"]["findings"] if f["severity"] == COUNTED_SEVERITY]
    hits = sum(1 for f in bugs if matches(f, answer))
    return {**ids, "caught": hits > 0, "loose_caught": len(bugs) > 0, "other_bug_findings": len(bugs) - hits,
            "false_alarm": None, "judge_minutes": None}


def counted_rows(results, thrown_out_ids):
    """Return the latest ok attempt per row_id whose review was not thrown out."""
    latest = {}
    for r in results:
        if r["status"] == "ok" and r["review_id"] not in thrown_out_ids:
            latest[r["row_id"]] = r
    return list(latest.values())


def load_answer(dataset, sample_id):
    """Read one sample's answer.toml into a dict."""
    with open(os.path.join(dataset, sample_id, "answer.toml"), "rb") as f:
        return tomllib.load(f)


def main(argv=None):
    """Score a run folder and write scored.jsonl next to results.jsonl."""
    parser = argparse.ArgumentParser(description="Score every counted review against its answer key.")
    parser.add_argument("--out", required=True, help="run folder with results.jsonl")
    parser.add_argument("--dataset", required=True, help="folder of samples with answer.toml")
    args = parser.parse_args(argv)

    results = read_jsonl(os.path.join(args.out, "results.jsonl"))
    thrown_path = os.path.join(args.out, "thrown_out.jsonl")
    thrown_out_ids = {t["review_id"] for t in read_jsonl(thrown_path)} if os.path.exists(thrown_path) else set()

    lines = [score_review(row, load_answer(args.dataset, row["sample_id"]))
             for row in counted_rows(results, thrown_out_ids)]
    with open(os.path.join(args.out, "scored.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps(line) + "\n" for line in lines)
    print(f"Scored {len(lines)} reviews")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

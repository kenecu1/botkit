"""Turn the experiment's results, scores and answer keys into the report folder: tables, numbers and charts."""

import argparse
import csv
import html
import json
import math
import os
import statistics
import tomllib
from itertools import product
from pathlib import Path

Z_95 = 1.959964
RUNS = (1, 2, 3)
VERSIONS = ("bug", "clean")
VERDICTS = {"bug": ("caught", "loose_caught"), "clean": ("false_alarm",)}
COST_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "seconds", "dollars")
CELL_COLUMNS = ["reviewer", "sample_id", "version", "bug_type", "runs", "caught_runs", "caught",
                "loose_caught_runs", "loose_caught", "false_alarm_runs", "false_alarm", "runs_agree"]
GAPS = {"rows_without_counted_attempt": "Rows with no counted attempt",
        "counted_rows_without_score": "Counted rows with no score line",
        "incomplete_cells": "Cells with fewer than 3 counted runs"}
DRY_RUN_LABEL = "DRY RUN, fabricated data"
REPORT = """\
# Reviewer experiment results{label}
{dry_run_note}
## Method

1. The sample is the unit. A cell is one reviewer, one sample and one version (bug or clean).
2. Each planned row (sample, version, reviewer, run) counts through its latest ok attempt that was not thrown
   out, scored by that attempt's line in scored.jsonl.
3. A bug version cell is caught when `caught` is true in at least 2 of its 3 counted runs, or in more than half
   of them when fewer counted (2 of 2, 1 of 1). The looser catch applies the same rule to `loose_caught` (any
   `bug` finding at all). A clean version cell is a false alarm when `false_alarm` passes the same rule.
4. Cells with no counted run are left out of every rate.
5. Every interval is a Wilson score 95% confidence interval (CI) with z = 1.959964.

## Data

{data}

## Catch and false alarm rates

Each rate counts cells with a counted run. Stable cells: every counted run gave the same verdict (`caught` on bug
versions, `false_alarm` on clean versions), out of cells with 2 or more counted runs. Intervals: Wilson score 95% CI.

{rates}

## Catches by bug type (descriptive only)

Bug versions caught, out of bug versions with a counted run. No intervals or tests.

{bug_types}

{head_to_head}

## Cost per counted review

Missing values are skipped. `input_tokens` includes `cached_input_tokens`. {prices}

{cost}

## Judging time

Minutes from `judge_minutes` on counted clean reviews with `false_alarm` true.

{judging}

## Charts

Bars show the share of samples. Whiskers show the Wilson score 95% CI.

![Catch rate per reviewer](catch_rate.svg)

![False alarm rate per reviewer](false_alarm_rate.svg)
"""
HEAD_TO_HEAD = """\
## Head to head (exploratory)

Bug versions paired by sample: {samples} samples where both reviewers have a counted bug run. Exploratory: with
this few samples only a large difference can show.

{paired}

1. Discordant pairs: b = {b} (only {first} caught), c = {c} (only {second} caught).
2. Mid p McNemar test, two sided: p = {mid_p:.3f}, from 2 * [P(X < m) + 0.5 * P(X = m)] with m = min(b, c)
   and X ~ Binomial(b + c, 0.5), capped at 1.
3. Exact conditional McNemar test, more conservative, for reference: p = {exact_p:.3f}.

## Combined reviewer

Caught by either reviewer: {combined}, over the same paired samples. Interval: Wilson score 95% CI."""
COST_HEADER = ["Reviewer", "Counted reviews", "Statistic", "Input tokens", "Cached input tokens", "Output tokens",
               "Seconds", "Dollars (estimate at list price)"]

CHART_WIDTH = 720
PLOT_LEFT = 110
PLOT_WIDTH = 300
PLOT_TOP = 76
ROW_HEIGHT = 44
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"
CHART_STYLE = """
.surface { fill: #ffffff; } .ink { fill: #191919; } .ink2 { fill: #666666; } .bar { fill: #257de0; }
.grid { stroke: #e7e7e7; } .axis { stroke: #c2c2c2; } .whisker { stroke: #191919; } .halo { stroke: #ffffff; }
@media (prefers-color-scheme: dark) {
  .surface { fill: #191919; } .ink { fill: #efefef; } .ink2 { fill: #9c9c9c; } .bar { fill: #338ced; }
  .grid { stroke: #303030; } .axis { stroke: #474747; } .whisker { stroke: #efefef; } .halo { stroke: #191919; }
}
"""
CHARTS = (("catch_rate.svg", "catch", "Catch rate per reviewer", "Bug versions caught in at least 2 of 3 runs."),
          ("false_alarm_rate.svg", "false_alarm", "False alarm rate per reviewer",
           "Clean versions flagged in at least 2 of 3 runs."))


def read_jsonl(path):
    """Return the JSON objects of a file that holds one object per line, skipping blank lines."""
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_toml(path):
    """Return the contents of a TOML file as a dict."""
    with open(path, "rb") as f:
        return tomllib.load(f)


def read_bug_types(dataset):
    """Return a dict from sample id to the bug type in its answer.toml, for each sample folder in dataset."""
    bug_types = {}
    for sample_id in sorted(os.listdir(dataset)):
        answer_path = os.path.join(dataset, sample_id, "answer.toml")
        if os.path.isfile(answer_path):
            bug_types[sample_id] = read_toml(answer_path)["bug_type"]
    return bug_types


def wilson_interval(count, total):
    """Return the Wilson score 95% interval (low, high) for count successes out of total."""
    share, z2 = count / total, Z_95 * Z_95
    center = (share + z2 / (2 * total)) / (1 + z2 / total)
    margin = Z_95 * math.sqrt(share * (1 - share) / total + z2 / (4 * total * total)) / (1 + z2 / total)
    return max(0.0, center - margin), min(1.0, center + margin)


def mcnemar_mid_p(b, c):
    """Return the two sided mid p McNemar value 2 * [P(X < m) + 0.5 * P(X = m)], m = min(b, c), capped at 1."""
    n, m = b + c, min(b, c)
    below = sum(math.comb(n, k) for k in range(m)) / 2 ** n
    return min(1.0, 2 * (below + 0.5 * math.comb(n, m) / 2 ** n))


def mcnemar_exact_p(b, c):
    """Return the two sided exact conditional McNemar value 2 * P(X <= min(b, c)), capped at 1."""
    n = b + c
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n)


def majority(values):
    """Return True when more than half of the values are True: 2 of 3, 2 of 2 or 1 of 1."""
    return 2 * sum(values) > len(values)


def counted_attempts(attempts, thrown_out_ids):
    """Return a dict from row id to its counted attempt: the last ok attempt in the file that was not thrown out."""
    counted = {}
    for attempt in attempts:
        if attempt["status"] == "ok" and attempt["review_id"] not in thrown_out_ids:
            counted[attempt["row_id"]] = attempt
    return counted


def make_cell(reviewer, sample_id, version, bug_type, lines):
    """Return one cell: its counted runs, how many runs had each verdict true, and the majority verdicts."""
    cell = dict.fromkeys(CELL_COLUMNS)
    cell.update(reviewer=reviewer, sample_id=sample_id, version=version, bug_type=bug_type, runs=len(lines))
    for field in VERDICTS[version]:
        values = [line[field] for line in lines]
        cell[field + "_runs"] = sum(values)
        cell[field] = majority(values) if values else None
    if len(lines) >= 2:
        cell["runs_agree"] = len({line[VERDICTS[version][0]] for line in lines}) == 1
    return cell


def reviewer_cells(reviewer, counted, scores, bug_types):
    """Return one reviewer's cells and its gaps: rows with no counted attempt or no score, cells missing runs."""
    cells, gaps = [], {key: [] for key in GAPS}
    for sample_id, version in product(bug_types, VERSIONS):
        lines = []
        for run in RUNS:
            row_id = f"{sample_id}-{version}-{reviewer}-{run}"
            if row_id not in counted:
                gaps["rows_without_counted_attempt"].append(row_id)
            elif counted[row_id]["review_id"] not in scores:
                gaps["counted_rows_without_score"].append(row_id)
            else:
                lines.append(scores[counted[row_id]["review_id"]])
        cells.append(make_cell(reviewer, sample_id, version, bug_types[sample_id], lines))
        if len(lines) < len(RUNS):
            gaps["incomplete_cells"].append(f"{reviewer} {sample_id} {version} ({len(lines)} of 3 runs)")
    return cells, gaps


def percent(share):
    """Return a share between 0 and 1 as a whole percent with halves rounded up, like "80%"."""
    return f"{math.floor(100 * share + 0.5)}%"


def proportion(count, total):
    """Return a count out of a total with its Wilson interval and text like "12 of 15 (80%, 95% CI 55% to 93%)"."""
    if total == 0:
        return {"count": 0, "total": 0, "share": None, "low": None, "high": None, "text": "no data"}
    low, high = wilson_interval(count, total)
    text = f"{count} of {total} ({percent(count / total)}, 95% CI {percent(low)} to {percent(high)})"
    return {"count": count, "total": total, "share": count / total, "low": low, "high": high, "text": text}


def judged(cells, version):
    """Return the cells of one version that have at least one counted run."""
    return [cell for cell in cells if cell["version"] == version and cell["runs"] > 0]


def rate(cells, version, field):
    """Return the proportion of judged cells of one version whose majority verdict for field is true."""
    cells = judged(cells, version)
    return proportion(sum(cell[field] for cell in cells), len(cells))


def stability(cells, version):
    """Return how many cells of one version with 2 or more counted runs have every run agreeing, as text."""
    several = [cell for cell in judged(cells, version) if cell["runs"] >= 2]
    agree = sum(cell["runs_agree"] for cell in several)
    return f"{agree} of {len(several)} ({percent(agree / len(several))})" if several else "no data"


def bug_type_rows(cells, bug_types, reviewers):
    """Return one table row per bug type: its sample count, then each reviewer's caught bug versions as "x of n"."""
    rows = []
    for bug_type in sorted(set(bug_types.values())):
        row = [bug_type, list(bug_types.values()).count(bug_type)]
        for reviewer in reviewers:
            typed = [c for c in judged(cells, "bug") if c["reviewer"] == reviewer and c["bug_type"] == bug_type]
            row.append(f"{sum(c['caught'] for c in typed)} of {len(typed)}")
        rows.append(row)
    return rows


def head_to_head(cells, first, second):
    """Return two reviewers' paired table on bug versions, both McNemar p values and the combined reviewer."""
    caught = {(cell["reviewer"], cell["sample_id"]): cell["caught"] for cell in judged(cells, "bug")}
    samples = sorted(s for reviewer, s in caught if reviewer == first and (second, s) in caught)
    pairs = [(caught[first, s], caught[second, s]) for s in samples]
    both = sum(a and b for a, b in pairs)
    first_only = sum(a and not b for a, b in pairs)
    second_only = sum(b and not a for a, b in pairs)
    return {"first": first, "second": second, "samples": len(pairs), "both": both, "first_only": first_only,
            "second_only": second_only, "neither": len(pairs) - both - first_only - second_only,
            "mid_p": mcnemar_mid_p(first_only, second_only), "exact_p": mcnemar_exact_p(first_only, second_only),
            "combined": proportion(both + first_only + second_only, len(pairs))}


def dollars(attempt, prices):
    """Return one review's dollar estimate at list price, or None without a price or a token count."""
    price = prices.get(attempt.get("model"))
    tokens = [attempt.get(field) for field in COST_FIELDS[:3]]
    if price is None or None in tokens:
        return None
    fresh_input, cached_input, output = tokens[0] - tokens[1], tokens[1], tokens[2]
    return (fresh_input * price["input"] + cached_input * price["cached_input"] + output * price["output"]) / 1e6


def cost(attempts, prices):
    """Return the median and total of tokens, seconds and dollars over counted reviews, skipping missing values."""
    stats = {}
    for field in COST_FIELDS:
        values = [dollars(a, prices) if field == "dollars" else a.get(field) for a in attempts]
        values = [value for value in values if value is not None]
        stats[field] = {"median": None, "total": None}
        if values:
            stats[field] = {"median": statistics.median(values), "total": sum(values)}
    return stats


def judging(clean_lines):
    """Return the judging minutes on false alarm reviews that have a time, and the minutes per false alarm."""
    minutes = [line["judge_minutes"] for line in clean_lines
               if line["false_alarm"] and line.get("judge_minutes") is not None]
    return {"false_alarm_reviews": len(minutes), "minutes": sum(minutes),
            "minutes_per_false_alarm": sum(minutes) / len(minutes) if minutes else None}


def summarize(attempts, thrown_out_ids, score_lines, bug_types, prices):
    """Compute every number of the report from the loaded inputs and return them as one dict."""
    counted = counted_attempts(attempts, thrown_out_ids)
    scores = {line["review_id"]: line for line in score_lines}
    reviewers = sorted({attempt["reviewer"] for attempt in attempts})
    summary = {"dry_run": any(str(a.get("model")).startswith("fake") for a in attempts), "reviewers": {}, "cells": []}
    for reviewer in reviewers:
        cells, gaps = reviewer_cells(reviewer, counted, scores, bug_types)
        own = [a for a in counted.values() if a["reviewer"] == reviewer and a["sample_id"] in bug_types]
        clean_lines = [scores[a["review_id"]] for a in own if a["version"] == "clean" and a["review_id"] in scores]
        summary["cells"] += cells
        summary["reviewers"][reviewer] = {
            "planned_rows": len(bug_types) * len(VERSIONS) * len(RUNS), "counted_rows": len(own), **gaps,
            "catch": rate(cells, "bug", "caught"), "loose_catch": rate(cells, "bug", "loose_caught"),
            "false_alarm": rate(cells, "clean", "false_alarm"),
            "stability": {version: stability(cells, version) for version in VERSIONS},
            "cost": cost(own, prices), "judging": judging(clean_lines)}
    summary["bug_types"] = bug_type_rows(summary["cells"], bug_types, reviewers)
    summary["head_to_head"] = head_to_head(summary["cells"], *reviewers) if len(reviewers) == 2 else None
    return summary


def table(header, rows):
    """Return a markdown table as text."""
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(str(value) for value in row) + " |" for row in rows])


def number_text(value, field=""):
    """Return a number for a table: dollars with 3 decimals, others with thousands separators and 1 decimal."""
    if value is None:
        return "no price" if field == "dollars" else "none"
    if field == "dollars":
        return f"${value:,.3f}"
    value = round(value, 1)
    return f"{value:,.0f}" if value == int(value) else f"{value:,.1f}"


def data_text(reviewers):
    """Return the data table (planned rows, counted rows and gaps per reviewer), then a numbered list per gap."""
    rows = [[name, r["planned_rows"], r["counted_rows"]] + [len(r[key]) for key in GAPS]
            for name, r in reviewers.items()]
    text = table(["Reviewer", "Planned rows", "Counted rows", *GAPS.values()], rows)
    for key, heading in GAPS.items():
        names = [name for r in reviewers.values() for name in r[key]]
        if names:
            text += f"\n\n{heading}:\n\n" + "\n".join(f"{i}. `{name}`" for i, name in enumerate(names, 1))
    return text


def head_to_head_text(h2h):
    """Return the head to head and combined reviewer sections from the HEAD_TO_HEAD template, or a note."""
    if h2h is None:
        return "## Head to head (exploratory)\n\nNeeds exactly two reviewers."
    first, second = h2h["first"], h2h["second"]
    paired = table(["", f"{second} caught", f"{second} missed"],
                   [[f"{first} caught", h2h["both"], h2h["first_only"]],
                    [f"{first} missed", h2h["second_only"], h2h["neither"]]])
    return HEAD_TO_HEAD.format(samples=h2h["samples"], paired=paired, first=first, second=second,
                               b=h2h["first_only"], c=h2h["second_only"], mid_p=h2h["mid_p"],
                               exact_p=h2h["exact_p"], combined=h2h["combined"]["text"])


def results_markdown(summary):
    """Return the full text of results.md: the REPORT template with every table filled in."""
    reviewers = summary["reviewers"]
    rates, costs, minutes = [], [], []
    for name, r in reviewers.items():
        rates.append([name, r["catch"]["text"], r["loose_catch"]["text"], r["false_alarm"]["text"],
                      r["stability"]["bug"], r["stability"]["clean"]])
        for stat in ("median", "total"):
            costs.append([name, r["counted_rows"], stat] + [number_text(r["cost"][f][stat], f) for f in COST_FIELDS])
        minutes.append([name, r["judging"]["false_alarm_reviews"], number_text(r["judging"]["minutes"]),
                        number_text(r["judging"]["minutes_per_false_alarm"])])
    prices = "No prices file was given, so there is no dollar estimate."
    if summary["prices_file"]:
        prices = (f"Dollars are an estimate at list price from `{summary['prices_file']}`: input minus cached input "
                  "at the input price, cached input at the cached input price, output at the output price.")
    dry_run_note = "\n**DRY RUN.** A reviewer model name starts with \"fake\": every number here is fabricated.\n"
    return REPORT.format(
        label=f" ({DRY_RUN_LABEL})" if summary["dry_run"] else "",
        dry_run_note=dry_run_note if summary["dry_run"] else "",
        data=data_text(reviewers),
        rates=table(["Reviewer", "Catch rate", "Looser catch rate", "False alarm rate", "Stable bug cells",
                     "Stable clean cells"], rates),
        bug_types=table(["Bug type", "Samples", *reviewers], summary["bug_types"]),
        head_to_head=head_to_head_text(summary["head_to_head"]),
        prices=prices,
        cost=table(COST_HEADER, costs),
        judging=table(["Reviewer", "False alarm reviews with a time", "Minutes", "Minutes per false alarm"], minutes))


def svg_text(x, y, text, css_class, size, anchor="start", weight=400):
    """Return one SVG text element with its text escaped."""
    return (f'<text x="{x:.1f}" y="{y:.1f}" class="{css_class}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}">{html.escape(text)}</text>')


def chart_row(index, name, result):
    """Return the SVG group of one reviewer: a hover title, its name, bar, whisker and count text."""
    top = PLOT_TOP + index * ROW_HEIGHT
    middle = top + ROW_HEIGHT // 2
    parts = [f"<g><title>{html.escape(name + ': ' + result['text'])}</title>",
             f'<rect y="{top}" width="{CHART_WIDTH}" height="{ROW_HEIGHT}" fill-opacity="0"/>',
             svg_text(PLOT_LEFT - 12, middle + 4, name, "ink", 13, anchor="end"),
             svg_text(PLOT_LEFT + PLOT_WIDTH + 16, middle + 4, result["text"], "ink", 13)]
    if result["count"]:
        width = result["share"] * PLOT_WIDTH
        parts.append(f'<rect class="bar" x="{PLOT_LEFT}" y="{middle - 10}" width="{width:.1f}" height="20" rx="4"/>')
        parts.append(f'<rect class="bar" x="{PLOT_LEFT}" y="{middle - 10}" width="{min(width, 4):.1f}" height="20"/>')
    if result["total"]:
        low, high = PLOT_LEFT + result["low"] * PLOT_WIDTH, PLOT_LEFT + result["high"] * PLOT_WIDTH
        whisker = (f"M{low:.1f},{middle} H{high:.1f} M{low:.1f},{middle - 6} V{middle + 6} "
                   f"M{high:.1f},{middle - 6} V{middle + 6}")
        parts.append(f'<path class="halo" d="{whisker}" fill="none" stroke-width="6" stroke-linecap="round"/>')
        parts.append(f'<path class="whisker" d="{whisker}" fill="none" stroke-width="2" stroke-linecap="round"/>')
    return parts + ["</g>"]


def chart_svg(title, subtitle, rows):
    """Return a complete SVG chart of one rate per reviewer, with its Wilson 95% interval as a whisker."""
    bottom = PLOT_TOP + len(rows) * ROW_HEIGHT
    height = bottom + 36
    parts = [(f'<svg xmlns="http://www.w3.org/2000/svg" width="{CHART_WIDTH}" height="{height}" '
              f'viewBox="0 0 {CHART_WIDTH} {height}" font-family="{FONT}" role="img">'),
             f"<title>{html.escape(title)}</title>", f"<style>{CHART_STYLE}</style>",
             f'<rect class="surface" width="{CHART_WIDTH}" height="{height}"/>',
             svg_text(16, 28, title, "ink", 16, weight=600), svg_text(16, 50, subtitle, "ink2", 12)]
    for tick in (0, 25, 50, 75, 100):
        x = PLOT_LEFT + tick * PLOT_WIDTH // 100
        css_class = "axis" if tick == 0 else "grid"
        parts.append(f'<line class="{css_class}" x1="{x}" y1="{PLOT_TOP}" x2="{x}" y2="{bottom}" stroke-width="1"/>')
        parts.append(svg_text(x, bottom + 18, f"{tick}%", "ink2", 11, anchor="middle"))
    for index, (name, result) in enumerate(rows):
        parts += chart_row(index, name, result)
    return "\n".join(parts + ["</svg>"]) + "\n"


def write_report(out, summary):
    """Write results.md, summary.json, cells.csv and the two charts into the report folder."""
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "results.md").write_text(results_markdown(summary), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with open(folder / "cells.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CELL_COLUMNS)
        writer.writeheader()
        writer.writerows(summary["cells"])
    label = f" ({DRY_RUN_LABEL})" if summary["dry_run"] else ""
    for file_name, key, title, what in CHARTS:
        rows = [(name, r[key]) for name, r in summary["reviewers"].items()]
        svg = chart_svg(title + label, what + " Whiskers: Wilson score 95% CI.", rows)
        (folder / file_name).write_text(svg, encoding="utf-8")


def analyze(results, scored, dataset, out, thrown_out=None, prices=None):
    """Read the input files (a missing thrown out file means none thrown out), write the report, return the summary."""
    thrown_out_ids = set()
    if thrown_out and os.path.isfile(thrown_out):
        thrown_out_ids = {line["review_id"] for line in read_jsonl(thrown_out)}
    summary = summarize(read_jsonl(results), thrown_out_ids, read_jsonl(scored), read_bug_types(dataset),
                        read_toml(prices) if prices else {})
    summary["prices_file"] = os.path.basename(prices) if prices else None
    write_report(out, summary)
    return summary


def main(argv=None):
    """Read the command line, write the report folder and print where it went."""
    parser = argparse.ArgumentParser(description="Turn the experiment's results into the report folder.")
    parser.add_argument("--results", required=True, help="results.jsonl from the runner")
    parser.add_argument("--scored", required=True, help="scored.jsonl from the scorer")
    parser.add_argument("--dataset", required=True, help="samples folder, one folder with answer.toml per sample")
    parser.add_argument("--out", required=True, help="report folder to write")
    parser.add_argument("--thrown-out", help="thrown_out.jsonl from the log scan")
    parser.add_argument("--prices", help="TOML of input, cached_input and output dollars per million tokens, per model")
    args = parser.parse_args(argv)
    analyze(args.results, args.scored, args.dataset, args.out, args.thrown_out, args.prices)
    print(f"Wrote the report to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

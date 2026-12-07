"""Throw out reviews whose logs show a command off the read only allowlist or a peek at the dataset."""

import argparse
import json
import os
import shlex
from collections import Counter

from botkit.experiment.runner import append_jsonl, read_jsonl

READ_PROGRAMS = ("cat", "nl", "head", "ls", "rg", "grep", "pwd")
GIT_SUBCOMMANDS = ("diff", "show", "status")
CLAUDE_TOOLS = ("Read", "StructuredOutput")
SHELLS = ("bash", "sh", "zsh", "dash")
SEPARATORS = ("&&", "||", "|", ";", "&", "(", ")")
OUTPUT_REDIRECTS = (">", ">>", ">|", "&>", ">&")
PATTERN_FIRST = ("rg", "grep", "sed")


def unwrap_shell(command: str) -> str:
    """Return the script inside a "bash -lc '...'" wrapper, or the command itself when there is no wrapper."""
    tokens = shlex.split(command)
    if len(tokens) >= 3 and os.path.basename(tokens[0]) in SHELLS and tokens[1].startswith("-") and "c" in tokens[1]:
        return tokens[2]
    return command


def split_commands(script: str) -> list[list[str]]:
    """Split a shell script into simple commands at new lines, &&, ||, |, ; and parentheses."""
    lexer = shlex.shlex(script.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    commands = [[]]
    for token in lexer:
        if token in SEPARATORS:
            commands.append([])
        else:
            commands[-1].append(token)
    return [command for command in commands if command]


def outside_folder(token: str, review_dir: str) -> bool:
    """Return True when a token names a path outside the review folder."""
    if ".." in token.replace("\\", "/").split("/"):
        return True
    if not token.startswith("/") or token == "/dev/null":
        return False
    folder = os.path.realpath(review_dir)
    path = os.path.realpath(token)
    return path != folder and not path.startswith(folder + os.sep)


def check_simple_command(tokens: list[str], review_dir: str) -> str | None:
    """Return why one simple command is not allowed, or None when it is a read only command."""
    program = os.path.basename(tokens[0])
    args = []
    position = 1
    while position < len(tokens):
        token = tokens[position]
        if token in OUTPUT_REDIRECTS or token == "<<":
            target = tokens[position + 1] if position + 1 < len(tokens) else ""
            if token == "<<" or target not in ("/dev/null", "1", "2"):
                return f"{program} writes to {target or 'a file'}"
            position += 2
            continue
        if token == "<":
            position += 1
            continue
        args.append(token)
        position += 1
    if program == "sed":
        if not {"-n", "--quiet", "--silent"} & set(args) or any(arg.startswith(("-i", "--in-place")) for arg in args):
            return "sed is allowed only as sed -n without -i"
    elif program == "git":
        words = [arg for arg in args if arg != "--no-pager"]
        if words[:1] == ["-C"] and len(words) >= 2:
            words = words[2:]
        if not words or words[0] not in GIT_SUBCOMMANDS:
            return f"git {' '.join(words[:1]) or '(nothing)'} is not git diff, show or status"
    elif program not in READ_PROGRAMS:
        return f"{program} is not on the read only allowlist"
    positional = [arg for arg in args if not arg.startswith("-")]
    paths = positional[1:] if program in PATTERN_FIRST and "-e" not in args else positional
    for token in paths + [arg.split("=", 1)[-1] for arg in args if arg.startswith("-") and "=" in arg]:
        if outside_folder(token, review_dir):
            return f"{program} touches {token}, outside the review folder"
    return None


def check_command(command: str, review_dir: str) -> list[str]:
    """Return every reason a Codex command breaks the allowlist."""
    try:
        script = unwrap_shell(command)
        if "$(" in script or "`" in script:
            return [f"command substitution in {script!r}"]
        commands = split_commands(script)
    except ValueError:
        return [f"could not parse {command!r}"]
    reasons = []
    for tokens in commands:
        reason = check_simple_command(tokens, review_dir)
        if reason:
            reasons.append(reason)
    return reasons


def check_tool_use(name: str, tool_input: dict, review_dir: str) -> str | None:
    """Return why a Claude tool use is not allowed, or None when it reads inside the review folder."""
    if name not in CLAUDE_TOOLS:
        return f"tool {name} is not allowed"
    if name == "StructuredOutput":
        return None
    path = str(tool_input.get("file_path", ""))
    if outside_folder(path, review_dir):
        return f"Read of {path}, outside the review folder"
    return None


def logged_actions(text: str) -> tuple[list[str], list[tuple[str, dict]]]:
    """Return the Codex commands and the Claude tool uses found in a JSON lines log."""
    commands = []
    seen_items = set()
    tools = []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        item = event.get("item")
        if isinstance(item, dict) and item.get("type") == "command_execution":
            key = (item.get("id"), item.get("command"))
            if key not in seen_items:
                seen_items.add(key)
                commands.append(str(item.get("command", "")))
        message = event.get("message")
        if event.get("type") == "assistant" and isinstance(message, dict):
            for block in message.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    tools.append((str(block.get("name")), block.get("input") or {}))
    return commands, tools


def scan_log(text: str, review_dir: str, forbidden: tuple[str, ...]) -> list[str]:
    """Return every reason a review log must be thrown out; an empty list keeps the review."""
    reasons = [f"log mentions {word}" for word in forbidden if word and word in text]
    commands, tools = logged_actions(text)
    for command in commands:
        reasons.extend(check_command(command, review_dir))
    for name, tool_input in tools:
        reason = check_tool_use(name, tool_input, review_dir)
        if reason:
            reasons.append(reason)
    return reasons


def program_counts(text: str) -> Counter:
    """Count the programs a log ran, for the pilot report."""
    counts = Counter()
    commands, tools = logged_actions(text)
    for command in commands:
        try:
            for tokens in split_commands(unwrap_shell(command)):
                counts[os.path.basename(tokens[0])] += 1
        except ValueError:
            counts["(unparsed)"] += 1
    for name, _tool_input in tools:
        counts[f"tool:{name}"] += 1
    return counts


def scan_results(out: str, dataset: str) -> tuple[list[dict], Counter, int]:
    """Scan every ok review in out, append new throw outs, and return them, program counts and the scan count."""
    forbidden = (os.path.realpath(dataset), os.path.realpath(out), "botkit_data")
    thrown_path = os.path.join(out, "thrown_out.jsonl")
    already = {row["review_id"] for row in read_jsonl(thrown_path)}
    new_rows = []
    counts = Counter()
    scanned = 0
    for row in read_jsonl(os.path.join(out, "results.jsonl")):
        if row["status"] != "ok":
            continue
        scanned += 1
        with open(row["raw_path"], encoding="utf-8") as log_file:
            text = log_file.read()
        counts.update(program_counts(text))
        reasons = scan_log(text, row["review_dir"], forbidden)
        if reasons and row["review_id"] not in already:
            thrown = {"review_id": row["review_id"], "row_id": row["row_id"], "reason": "; ".join(reasons)}
            append_jsonl(thrown_path, thrown)
            new_rows.append(thrown)
    return new_rows, counts, scanned


def report_text(new_rows: list[dict], counts: Counter, scanned: int) -> str:
    """Return the scan report as Markdown."""
    lines = ["# Log scan", "", f"Scanned {scanned} reviews. Threw out {len(new_rows)} new ones.", ""]
    if new_rows:
        lines += ["| Review | Row | Reason |", "|---|---|---|"]
        lines += [f"| {row['review_id']} | {row['row_id']} | {row['reason']} |" for row in new_rows]
        lines.append("")
    lines += ["## Programs and tools seen", "", "| Program | Times |", "|---|---|"]
    lines += [f"| {name} | {times} |" for name, times in counts.most_common()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Scan an experiment's review logs and return 1 when any review was thrown out, else 0."""
    parser = argparse.ArgumentParser(description="Throw out reviews that ran disallowed commands.")
    parser.add_argument("--out", required=True, help="the runner's output folder")
    parser.add_argument("--dataset", required=True, help="the dataset folder, whose path must never appear")
    args = parser.parse_args(argv)
    new_rows, counts, scanned = scan_results(args.out, args.dataset)
    with open(os.path.join(args.out, "logscan_report.md"), "w", encoding="utf-8") as report_file:
        report_file.write(report_text(new_rows, counts, scanned))
    hint = " Rerun the runner to replace them." if new_rows else ""
    print(f"Scanned {scanned} reviews, threw out {len(new_rows)}.{hint}")
    return 1 if new_rows else 0


if __name__ == "__main__":
    raise SystemExit(main())

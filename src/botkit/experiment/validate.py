"""Check that experiment samples are valid before any model reviews them."""

import argparse
import ast
import difflib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import tokenize
import tomllib

BUG_TYPES = (
    "off_by_one",
    "comparator",
    "swapped_args",
    "missing_check",
    "wrong_boolean",
    "ordering_state",
    "caller_mismatch",
)
SKIPPED_NAMES = ("__pycache__", ".pytest_cache")
DROPPED_ENV = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONSTARTUP")


def read_toml(path: str) -> dict:
    """Return the parsed contents of a TOML file."""
    with open(path, "rb") as toml_file:
        return tomllib.load(toml_file)


def read_text(path: str) -> str:
    """Return the full UTF-8 text of a file."""
    with open(path, encoding="utf-8") as text_file:
        return text_file.read()


def list_files(folder: str) -> list[str]:
    """Return every file path under folder, relative to it, sorted, without caches."""
    found = []
    for current, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if name not in SKIPPED_NAMES]
        for name in files:
            if name.endswith(".pyc"):
                continue
            full_path = os.path.join(current, name)
            found.append(os.path.relpath(full_path, folder).replace(os.sep, "/"))
    return sorted(found)


def module_name_for(path: str) -> str | None:
    """Return the import name for a file under src/, or None for any other file."""
    if not path.startswith("src/") or not path.endswith(".py"):
        return None
    parts = path[len("src/"):-len(".py")].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def changed_lines(old_text: str, new_text: str) -> list[int]:
    """Return the line numbers in new_text where it differs from old_text, deletions included."""
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    numbers = set()
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if j1 < j2:
            numbers.update(range(j1 + 1, j2 + 1))
        elif j1 < len(new_lines):
            numbers.add(j1 + 1)
        else:
            numbers.add(max(len(new_lines), 1))
    return sorted(numbers)


def comments_in(text: str) -> list[str]:
    """Return every comment in Python source text, in order."""
    reader = io.StringIO(text).readline
    return [token.string for token in tokenize.generate_tokens(reader) if token.type == tokenize.COMMENT]


def defined_test_names(text: str) -> set[str]:
    """Return the names of test functions and test methods defined in a test file."""
    names = set()
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            names.add(node.name)
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    names.add(f"{node.name}.{item.name}")
    return names


def check_layout(sample_dir: str) -> list[str]:
    """Return problems with the files and folders a sample must have."""
    problems = []
    for name in ("sample.toml", "spec.md", "answer.toml"):
        if not os.path.isfile(os.path.join(sample_dir, name)):
            problems.append(f"missing {name}")
    for name in ("base", "clean", "bug", "visible", "hidden"):
        if not os.path.isdir(os.path.join(sample_dir, name)):
            problems.append(f"missing folder {name}/")
    if problems:
        return problems
    sample_id = read_toml(os.path.join(sample_dir, "sample.toml")).get("id")
    if sample_id != os.path.basename(os.path.normpath(sample_dir)):
        problems.append(f"sample.toml id {sample_id!r} does not match the folder name")
    clean_files = list_files(os.path.join(sample_dir, "clean"))
    bug_files = list_files(os.path.join(sample_dir, "bug"))
    if not clean_files:
        problems.append("clean/ is empty")
    if clean_files != bug_files:
        problems.append("bug/ must hold exactly the same file paths as clean/")
    return problems


def check_answer(answer: dict) -> list[str]:
    """Return problems with the fields of answer.toml."""
    problems = []
    for key in ("file", "sentence", "made_by", "bug_type"):
        if not isinstance(answer.get(key), str) or not answer.get(key):
            problems.append(f"answer.toml needs a non empty string {key}")
    for key in ("line_start", "line_end"):
        value = answer.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            problems.append(f"answer.toml needs a positive whole number {key}")
    if problems:
        return problems
    if answer["line_end"] < answer["line_start"]:
        problems.append("answer.toml line_end is before line_start")
    if answer["bug_type"] not in BUG_TYPES:
        problems.append(f"bug_type {answer['bug_type']!r} is not one of {', '.join(BUG_TYPES)}")
    if answer["made_by"] != "hand" and not answer["made_by"].startswith("operator:"):
        problems.append("made_by must be 'hand' or start with 'operator:'")
    hidden_tests = answer.get("hidden_tests", [])
    if not isinstance(hidden_tests, list) or not all(isinstance(name, str) for name in hidden_tests):
        problems.append("hidden_tests must be a list of test names")
    return problems


def check_change(sample_dir: str, answer: dict) -> list[str]:
    """Return problems with where the bug was planted, comments, and what the reviewer's diff shows."""
    target = answer["file"]
    clean_dir = os.path.join(sample_dir, "clean")
    bug_dir = os.path.join(sample_dir, "bug")
    differing = [
        path for path in list_files(clean_dir)
        if read_text(os.path.join(clean_dir, path)) != read_text(os.path.join(bug_dir, path))
    ]
    if differing != [target]:
        return [f"clean/ and bug/ must differ only in {target}, but these differ: {differing}"]
    clean_text = read_text(os.path.join(clean_dir, target))
    bug_text = read_text(os.path.join(bug_dir, target))
    problems = []
    planted = changed_lines(clean_text, bug_text)
    outside = [n for n in planted if not answer["line_start"] <= n <= answer["line_end"]]
    if outside:
        problems.append(
            f"bug version changes lines {outside}, outside the answer range "
            f"{answer['line_start']} to {answer['line_end']}"
        )
    if target.endswith(".py") and comments_in(clean_text) != comments_in(bug_text):
        problems.append("comments differ between the clean and bug versions")
    base_path = os.path.join(sample_dir, "base", target)
    base_text = read_text(base_path) if os.path.isfile(base_path) else ""
    reviewed = set(changed_lines(base_text, clean_text))
    unseen = [n for n in changed_lines(bug_text, clean_text) if n not in reviewed]
    if unseen:
        problems.append(f"the planted change sits on clean lines {unseen}, which the base to clean diff does not show")
    return problems


def check_test_split(sample_dir: str) -> list[str]:
    """Return problems with the visible and hidden test files."""
    problems = []
    names_by_side = {}
    for side in ("visible", "hidden"):
        folder = os.path.join(sample_dir, side)
        test_files = [p for p in list_files(folder) if os.path.basename(p).startswith("test") and p.endswith(".py")]
        if not test_files:
            problems.append(f"{side}/ holds no test file")
        names = set()
        for path in test_files:
            names |= defined_test_names(read_text(os.path.join(folder, path)))
        names_by_side[side] = (set(list_files(folder)), names)
    shared_paths = names_by_side["visible"][0] & names_by_side["hidden"][0]
    if shared_paths:
        problems.append(f"files in both visible/ and hidden/: {sorted(shared_paths)}")
    shared_names = names_by_side["visible"][1] & names_by_side["hidden"][1]
    if shared_names:
        problems.append(f"test names in both visible/ and hidden/: {sorted(shared_names)}")
    return problems


def build_tree(sample_dir: str, version: str, tests_side: str, dest: str) -> str:
    """Copy base/, then the version's files, then one test side into dest, and return dest."""
    for layer in ("base", version, tests_side):
        shutil.copytree(os.path.join(sample_dir, layer), dest, dirs_exist_ok=True)
    return dest


def clean_env(tree: str) -> dict[str, str]:
    """Return an environment that imports from the tree's src/ and ignores pytest settings from outside."""
    env = {key: value for key, value in os.environ.items() if key not in DROPPED_ENV}
    env["PYTHONPATH"] = os.path.join(tree, "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_pytest(tree: str, timeout: float) -> tuple[int, str]:
    """Run pytest inside a tree and return its exit code and output."""
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rfE"]
    try:
        result = subprocess.run(
            args, check=False, cwd=tree, env=clean_env(tree), capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return -1, f"pytest timed out after {timeout}s"
    return result.returncode, result.stdout + result.stderr


def imported_from(tree: str, module_name: str, timeout: float) -> str:
    """Return the file path a module is imported from when Python runs inside a tree."""
    code = f"import importlib; print(importlib.import_module({module_name!r}).__file__)"
    try:
        result = subprocess.run(
            [sys.executable, "-c", code], check=False, cwd=tree, env=clean_env(tree), capture_output=True,
            text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return ""
    return result.stdout.strip()


def failed_test_names(output: str) -> set[str]:
    """Return the test names pytest listed as FAILED or ERROR in its short summary."""
    names = set()
    for line in output.splitlines():
        if line.startswith(("FAILED ", "ERROR ")) and "::" in line:
            node_id = line.split(" ", 1)[1].split(" - ", 1)[0]
            names.add(node_id.split("::", 1)[1].replace("::", ".").split("[", 1)[0])
    return names


def check_runs(sample_dir: str, answer: dict, timeout: float) -> list[str]:
    """Run the four pytest checks and the import check, and return any problems."""
    expected = (
        ("clean", "visible", 0),
        ("clean", "hidden", 0),
        ("bug", "visible", 0),
        ("bug", "hidden", 1),
    )
    problems = []
    with tempfile.TemporaryDirectory(prefix="botkit_validate_") as scratch:
        for version, side, want in expected:
            tree = build_tree(sample_dir, version, side, os.path.join(scratch, f"{version}_{side}"))
            code, output = run_pytest(tree, timeout)
            if code != want:
                last_line = output.strip().splitlines()[-1] if output.strip() else "no output"
                problems.append(f"{version} + {side} tests: pytest exit code {code}, wanted {want} ({last_line})")
            if version == "bug" and side == "hidden" and code == 1:
                missing = [name for name in answer.get("hidden_tests", []) if name not in failed_test_names(output)]
                if missing:
                    problems.append(f"hidden_tests {missing} do not fail on the bug version")
        module_name = module_name_for(answer["file"])
        if module_name:
            tree = os.path.join(scratch, "clean_visible")
            origin = os.path.realpath(imported_from(tree, module_name, timeout) or "?")
            if not origin.startswith(os.path.realpath(tree) + os.sep):
                problems.append(f"{module_name} was imported from {origin}, not from the sample")
    return problems


def validate_sample(sample_dir: str, timeout: float = 120.0) -> list[str]:
    """Return every problem found in one sample folder, or an empty list when it is valid."""
    problems = check_layout(sample_dir)
    if problems:
        return problems
    answer = read_toml(os.path.join(sample_dir, "answer.toml"))
    problems = check_answer(answer)
    if problems:
        return problems
    if not os.path.isfile(os.path.join(sample_dir, "clean", answer["file"])):
        return [f"answer file {answer['file']} is not in clean/"]
    problems = check_change(sample_dir, answer) + check_test_split(sample_dir)
    if problems:
        return problems
    return check_runs(sample_dir, answer, timeout)


def sample_dirs(root: str) -> list[str]:
    """Return the sample folders under root, or root itself when it is one sample."""
    if os.path.isfile(os.path.join(root, "sample.toml")):
        return [root]
    return sorted(
        os.path.join(root, name) for name in os.listdir(root)
        if os.path.isfile(os.path.join(root, name, "sample.toml"))
    )


def validate_all(root: str, only: tuple[str, ...] = (), timeout: float = 120.0) -> dict[str, list[str]]:
    """Validate every sample under root and return problems by sample id."""
    results = {}
    for path in sample_dirs(root):
        sample_id = os.path.basename(os.path.normpath(path))
        if only and sample_id not in only:
            continue
        results[sample_id] = validate_sample(path, timeout)
    return results


def main(argv: list[str] | None = None) -> int:
    """Validate samples from the command line and return 0 only when every sample is valid."""
    parser = argparse.ArgumentParser(description="Check experiment samples before any review runs.")
    parser.add_argument("root", help="a folder of samples, or one sample folder")
    parser.add_argument("--only", default="", help="comma separated sample ids to check")
    parser.add_argument("--timeout", type=float, default=120.0, help="seconds allowed per pytest run")
    args = parser.parse_args(argv)
    only = tuple(name for name in args.only.split(",") if name)
    results = validate_all(args.root, only, args.timeout)
    for sample_id, problems in results.items():
        print(f"{sample_id}  {'ok' if not problems else 'INVALID'}")
        for problem in problems:
            print(f"    {problem}")
    valid = sum(1 for problems in results.values() if not problems)
    print(f"{valid} of {len(results)} samples valid")
    return 0 if results and valid == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

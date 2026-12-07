"""Make experiment sample candidates by planting one operator bug at a time in a module's functions."""

import argparse
import ast
import itertools
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from xml.etree import ElementTree

BUG_TYPES = {
    "boundary": "off_by_one",
    "int_shift": "off_by_one",
    "compare_negate": "comparator",
    "compare_flip": "comparator",
    "swap_args": "swapped_args",
    "drop_check": "missing_check",
    "bool_flip": "wrong_boolean",
}
BOUNDARY = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
NEGATE = {"==": "!=", "!=": "==", "in": "not in", "not in": "in", "is": "is not", "is not": "is"}
FLIP = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}
AND_OR = {"and": "or", "or": "and"}
PYPROJECT = '[tool.pytest.ini_options]\ntestpaths = ["tests"]\npythonpath = ["src"]\n'


@dataclass(frozen=True)
class Mutation:
    """One planted change: inside function, the text from start to end becomes new."""

    operator: str
    function: str
    start: int
    end: int
    new: str


@dataclass(frozen=True)
class ModuleUnderTest:
    """The module to mutate, its approved tests, the spec for its samples and the files every sample needs."""

    source: str
    text: str
    tests: str
    test_text: str
    spec: str
    support: dict[str, str]


@dataclass(frozen=True)
class Mutant:
    """What one mutation changed, what the tests did with it, and its sample id when it became a candidate."""

    source: str
    function: str
    operator: str
    bug_type: str
    line_start: int
    line_end: int
    before: str
    after: str
    status: str
    failed_tests: tuple[str, ...]
    sample_id: str | None


def _offset(text, line, column):
    """Turn an AST line number and UTF-8 byte column into a character position in text."""
    lines = text.split("\n")
    before = sum(len(earlier) + 1 for earlier in lines[:line - 1])
    return before + len(lines[line - 1].encode("utf-8")[:column].decode("utf-8"))


def _span(text, node):
    """Return the start and end character positions of an AST node in text."""
    return _offset(text, node.lineno, node.col_offset), _offset(text, node.end_lineno, node.end_col_offset)


def _operator_changes(text, operands, table):
    """Return a change for each operator between two neighboring operands that table maps to another operator."""
    changes = []
    for left, right in itertools.pairwise(operands):
        start = _span(text, left)[1]
        end = _span(text, right)[0]
        between = text[start:end]
        operator = " ".join(between.replace("(", " ").replace(")", " ").split())
        if operator in table:
            changes.append((start, end, between.replace(operator, table[operator])))
    return changes


def _int_value(node):
    """Return the whole number a node writes literally, like 5 or -5, or None for anything else."""
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        sign = -1
        node = node.operand
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return sign * node.value
    return None


def _shift_number(text, node, keep_zero):
    """Return changes that write a literal whole number one higher and one lower, leaving out 0 unless keep_zero."""
    value = _int_value(node)
    if value is None:
        return []
    start, end = _span(text, node)
    return [(start, end, str(new)) for new in (value + 1, value - 1) if keep_zero or new != 0]


def _shift_places(node):
    """Return the indexes, slice bounds, range arguments and compared values held by one node."""
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        return [bound for bound in (node.slice.lower, node.slice.upper) if bound is not None]
    if isinstance(node, ast.Subscript):
        return [node.slice]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range":
        return node.args
    if isinstance(node, ast.Compare):
        return [node.left, *node.comparators]
    return []


def _int_shift_changes(text, node):
    """Return the changes that move a whole number, or a name used as a slice bound, up or down by one."""
    changes = []
    for place in _shift_places(node):
        if isinstance(place, ast.BinOp) and isinstance(place.op, (ast.Add, ast.Sub)):
            changes += _shift_number(text, place.right, keep_zero=False)
        else:
            changes += _shift_number(text, place, keep_zero=True)
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        for bound in (node.slice.lower, node.slice.upper):
            if isinstance(bound, ast.Name):
                start, end = _span(text, bound)
                changes += [(start, end, f"{bound.id} + 1"), (start, end, f"{bound.id} - 1")]
    return changes


def _swap_args_changes(text, node):
    """Return a swap of each two neighboring positional arguments of a call whose texts differ."""
    changes = []
    for first, second in itertools.pairwise(node.args):
        first_start, first_end = _span(text, first)
        second_start, second_end = _span(text, second)
        first_text = text[first_start:first_end]
        second_text = text[second_start:second_end]
        if first_text != second_text:
            middle = text[first_end:second_start]
            changes.append((first_start, second_end, second_text + middle + first_text))
    return changes


def _bool_flip_changes(text, node):
    """Return the changes that swap and with or, delete a not, or swap True with False."""
    if isinstance(node, ast.BoolOp):
        return _operator_changes(text, node.values, AND_OR)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        start, end = _span(text, node)
        return [(start, end, text[start:end].removeprefix("not").lstrip())]
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        start, end = _span(text, node)
        return [(start, end, str(not node.value))]
    return []


def _node_changes(text, node):
    """Return (operator, start, end, new) for every change the expression operators make at one node."""
    changes = [("int_shift", *change) for change in _int_shift_changes(text, node)]
    changes += [("bool_flip", *change) for change in _bool_flip_changes(text, node)]
    if isinstance(node, ast.Compare):
        operands = [node.left, *node.comparators]
        for operator, table in (("boundary", BOUNDARY), ("compare_negate", NEGATE), ("compare_flip", FLIP)):
            changes += [(operator, *change) for change in _operator_changes(text, operands, table)]
    if isinstance(node, ast.Call):
        changes += [("swap_args", *change) for change in _swap_args_changes(text, node)]
    return changes


def _is_check(statement):
    """Return True for an assert, or for an if with no else whose body only raises (a guard clause)."""
    if isinstance(statement, ast.Assert):
        return True
    if not isinstance(statement, ast.If) or statement.orelse:
        return False
    return all(isinstance(inner, ast.Raise) for inner in statement.body)


def _drop_check_changes(text, function, nodes):
    """Return whole line deletions of the checks that share their block with other code and do not end the function."""
    changes = []
    for node in [function, *nodes]:
        for block in (getattr(node, "body", None), getattr(node, "orelse", None), getattr(node, "finalbody", None)):
            if not isinstance(block, list) or len(block) < 2:
                continue
            for statement in block:
                if _is_check(statement) and statement.end_lineno < function.end_lineno:
                    start = _offset(text, statement.lineno, 0)
                    changes.append((start, _offset(text, statement.end_lineno + 1, 0), ""))
    return changes


def _functions(tree):
    """Return (name, node) for each top level function and each method of a top level class."""
    found = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append((node.name, node))
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found.append((f"{node.name}.{item.name}", item))
    return found


def _body(function):
    """Return the statements of a function after its docstring."""
    if ast.get_docstring(function, clean=False) is not None:
        return function.body[1:]
    return function.body


def _nodes(statements):
    """Return every AST node inside the statements, leaving out the inside of f-strings."""
    found = []
    waiting = list(statements)
    while waiting:
        node = waiting.pop()
        found.append(node)
        if not isinstance(node, ast.JoinedStr):
            waiting.extend(ast.iter_child_nodes(node))
    return found


def apply_mutation(source: str, mutation: Mutation) -> str:
    """Return source with one mutation spliced in."""
    return source[:mutation.start] + mutation.new + source[mutation.end:]


def find_mutations(source: str) -> list[Mutation]:
    """Return every distinct mutation the operators make inside function bodies, in text order."""
    order = list(BUG_TYPES)
    mutations = []
    seen = {source}
    for name, function in _functions(ast.parse(source)):
        nodes = _nodes(_body(function))
        changes = [("drop_check", *change) for change in _drop_check_changes(source, function, nodes)]
        for node in nodes:
            changes += _node_changes(source, node)
        for operator, start, end, new in sorted(changes, key=lambda c: (c[1], c[2], order.index(c[0]), c[3])):
            mutation = Mutation(operator, name, start, end, new)
            mutated = apply_mutation(source, mutation)
            if "#" not in source[start:end] and mutated not in seen:
                seen.add(mutated)
                mutations.append(mutation)
    return mutations


def planted_lines(source: str, mutation: Mutation) -> tuple[int, int]:
    """Return the first and last planted line in the bug version; a deletion counts as the line after the gap."""
    first = source.count("\n", 0, mutation.start) + 1
    if mutation.operator == "drop_check":
        return first, first
    return first, first + mutation.new.count("\n")


def _first_line(node):
    """Return the first line of a statement, counting its decorators."""
    return min([node.lineno] + [decorator.lineno for decorator in getattr(node, "decorator_list", [])])


def stub_function(source: str, name: str) -> str:
    """Return source with one function's body replaced by raise NotImplementedError, keeping signature and docstring."""
    function = dict(_functions(ast.parse(source)))[name]
    first = _first_line(_body(function)[0])
    lines = source.splitlines(keepends=True)
    indent = lines[first - 1][:len(lines[first - 1]) - len(lines[first - 1].lstrip())]
    return "".join(lines[:first - 1]) + indent + "raise NotImplementedError\n" + "".join(lines[function.end_lineno:])


def _test_nodes(test_text):
    """Return the top level test functions of a test file, refusing test classes."""
    found = []
    for node in ast.parse(test_text).body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            raise ValueError(f"test classes are not supported: {node.name}")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            found.append(node)
    return found


def _test_lines(lines, node):
    """Return the line numbers of a test with its decorators, the comment lines right above it and the blank lines after."""
    first = _first_line(node)
    while first > 1 and lines[first - 2].lstrip().startswith("#"):
        first -= 1
    last = node.end_lineno
    while last < len(lines) and lines[last].strip() == "":
        last += 1
    return set(range(first, last + 1))


def split_tests(test_text: str, hidden: list[str]) -> tuple[str, str]:
    """Split a test file into a visible text without the hidden test functions and a hidden text with only them."""
    nodes = _test_nodes(test_text)
    unknown = set(hidden) - {node.name for node in nodes}
    if unknown:
        raise ValueError(f"not top level test functions: {sorted(unknown)}")
    lines = test_text.splitlines(keepends=True)
    visible_drop = set()
    hidden_drop = set()
    for node in nodes:
        if node.name in hidden:
            visible_drop |= _test_lines(lines, node)
        else:
            hidden_drop |= _test_lines(lines, node)
    visible = "".join(line for number, line in enumerate(lines, start=1) if number not in visible_drop)
    hidden_text = "".join(line for number, line in enumerate(lines, start=1) if number not in hidden_drop)
    return visible.rstrip() + "\n", hidden_text.rstrip() + "\n"


def hidden_test_path(tests: str) -> str:
    """Return the hidden test file path for a test file path, like tests/test_x_hidden.py for tests/test_x.py."""
    return tests.removesuffix(".py") + "_hidden.py"


def _from_title(lines):
    """Return the lines from the first # title on, or every line when there is no title."""
    for number, line in enumerate(lines):
        if line.startswith("# "):
            return lines[number:]
    return lines


def sample_spec(spec_text: str) -> str:
    """Return the spec from its # title on, without the Acceptance tests section, which names tests that may be hidden."""
    kept = []
    skipping = False
    for line in _from_title(spec_text.splitlines(keepends=True)):
        if line.startswith("## "):
            skipping = line.strip() == "## Acceptance tests"
        if not skipping:
            kept.append(line)
    return "".join(kept)


def _read_text(path):
    """Return the full text of a file."""
    with open(path, encoding="utf-8") as text_file:
        return text_file.read()


def _write_files(root, files):
    """Write each relative path in files under root with its text."""
    for relative, text in files.items():
        path = os.path.join(root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as out_file:
            out_file.write(text)


def load_module(repo: str, source: str, tests: str, spec: str, extras: list[str]) -> ModuleUnderTest:
    """Read the module, its tests, the spec, and the files every sample needs: pyproject, package inits, extras."""
    source = os.path.normpath(source)
    tests = os.path.normpath(tests)
    support = {"pyproject.toml": PYPROJECT}
    folder = os.path.dirname(source)
    while folder:
        init = os.path.join(folder, "__init__.py")
        if os.path.isfile(os.path.join(repo, init)):
            support[init] = _read_text(os.path.join(repo, init))
        folder = os.path.dirname(folder)
    for extra in extras:
        support[os.path.normpath(extra)] = _read_text(os.path.join(repo, extra))
    return ModuleUnderTest(
        source=source,
        text=_read_text(os.path.join(repo, source)),
        tests=tests,
        test_text=_read_text(os.path.join(repo, tests)),
        spec=sample_spec(_read_text(spec)),
        support=support,
    )


def _failed_tests(report_path):
    """Return each test function with a failure or an error in a pytest JUnit XML report, once, in run order."""
    names = []
    if not os.path.isfile(report_path):
        return names
    for case in ElementTree.parse(report_path).iter("testcase"):
        name = case.get("name", "").split("[")[0]
        broken = case.find("failure") is not None or case.find("error") is not None
        if broken and name not in names:
            names.append(name)
    return names


def run_tests(files: dict[str, str], test_path: str, timeout: float) -> tuple[int, list[str], str]:
    """Write files into a fresh temporary folder, run pytest on one test file there, and return exit code, failures, output."""
    with tempfile.TemporaryDirectory(prefix="botkit_mutate_") as tree:
        _write_files(tree, files)
        report = os.path.join(tree, "junit.xml")
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", test_path]
        env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
        env["PYTHONPATH"] = os.path.join(tree, "src")
        result = subprocess.run(
            command, check=False, cwd=tree, env=env, capture_output=True, text=True, timeout=timeout
        )
        return result.returncode, _failed_tests(report), result.stdout + result.stderr


def _try_mutant(module, bug_text, timeout):
    """Return the status of one mutant (killed, survived, error or timeout) and the test functions that fail on it."""
    files = {**module.support, module.source: bug_text, module.tests: module.test_text}
    try:
        exit_code, failed, _ = run_tests(files, module.tests, timeout)
    except subprocess.TimeoutExpired:
        return "timeout", ()
    if exit_code == 0:
        return "survived", ()
    if exit_code == 1 and failed:
        return "killed", tuple(failed)
    return "error", tuple(failed)


def _joined_lines(text, first, last):
    """Return lines first to last of text, each stripped, joined by single spaces."""
    return " ".join(line.strip() for line in text.splitlines()[first - 1:last])


def _describe(module, mutation, status, failed, sample_id):
    """Build the Mutant record for one tried mutation."""
    line_start, line_end = planted_lines(module.text, mutation)
    clean_end = module.text.count("\n", 0, max(mutation.start, mutation.end - 1)) + 1
    after = "(deleted)"
    if mutation.operator != "drop_check":
        after = _joined_lines(apply_mutation(module.text, mutation), line_start, line_end)
    return Mutant(
        source=module.source,
        function=mutation.function,
        operator=mutation.operator,
        bug_type=BUG_TYPES[mutation.operator],
        line_start=line_start,
        line_end=line_end,
        before=_joined_lines(module.text, line_start, clean_end),
        after=after,
        status=status,
        failed_tests=failed,
        sample_id=sample_id,
    )


def answer_sentence(mutant: Mutant) -> str:
    """Return a factual one sentence answer naming the change and the tested behavior it breaks."""
    behaviors = "; ".join(name.removeprefix("test_").replace("_", " ") for name in mutant.failed_tests)
    change = f"`{mutant.before}` became `{mutant.after}`"
    if mutant.operator == "drop_check":
        change = f"the check `{mutant.before}` was deleted"
    return f"In {mutant.function}, {change}, which breaks this tested behavior: {behaviors}."


def _toml_text(values):
    """Return one TOML line per key; json.dumps writes numbers, strings and string lists in a form TOML reads too."""
    return "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in values.items())


def write_sample(folder: str, module: ModuleUnderTest, mutant: Mutant, bug_text: str) -> None:
    """Write one sample folder in the dataset format, refusing to overwrite an existing folder."""
    os.makedirs(folder)
    visible, hidden = split_tests(module.test_text, list(mutant.failed_tests))
    layers = {
        "base": {**module.support, module.source: stub_function(module.text, mutant.function)},
        "clean": {module.source: module.text},
        "bug": {module.source: bug_text},
        "visible": {module.tests: visible},
        "hidden": {hidden_test_path(module.tests): hidden},
    }
    for layer, files in layers.items():
        _write_files(os.path.join(folder, layer), files)
    sample = {"id": mutant.sample_id, "source": module.source, "function": mutant.function, "made_by": "operator"}
    answer = {
        "file": module.source,
        "line_start": mutant.line_start,
        "line_end": mutant.line_end,
        "bug_type": mutant.bug_type,
        "sentence": answer_sentence(mutant),
        "made_by": f"operator:{mutant.operator}",
        "hidden_tests": list(mutant.failed_tests),
    }
    _write_files(folder, {"spec.md": module.spec, "sample.toml": _toml_text(sample), "answer.toml": _toml_text(answer)})


def make_candidates(module: ModuleUnderTest, out: str, prefix: str, timeout: float = 60.0) -> list[Mutant]:
    """Try every mutation against the module's tests and write a sample for each one some, but not all, tests catch."""
    files = {**module.support, module.source: module.text, module.tests: module.test_text}
    exit_code, _, output = run_tests(files, module.tests, timeout)
    if exit_code != 0:
        raise RuntimeError(f"the tests fail on the unchanged module (pytest exit code {exit_code}):\n{output[-2000:]}")
    test_count = len(_test_nodes(module.test_text))
    mutants = []
    candidates = 0
    for mutation in find_mutations(module.text):
        bug_text = apply_mutation(module.text, mutation)
        status, failed = _try_mutant(module, bug_text, timeout)
        sample_id = None
        if status == "killed" and len(failed) < test_count:
            candidates += 1
            sample_id = f"{prefix}{candidates:02d}"
        mutant = _describe(module, mutation, status, failed, sample_id)
        if sample_id is not None:
            write_sample(os.path.join(out, sample_id), module, mutant, bug_text)
        mutants.append(mutant)
    return mutants


def _change_line(mutant):
    """Return one readable line naming a mutant's function, line, operator and change."""
    return f"{mutant.function} line {mutant.line_start}, {mutant.operator}: `{mutant.before}` -> `{mutant.after}`"


def summary_text(mutants: list[Mutant]) -> str:
    """Return the mutation score, the survivors, and the candidates with the fewest hidden tests first."""
    count = {status: sum(m.status == status for m in mutants) for status in ("killed", "survived", "error", "timeout")}
    candidates = sorted((m for m in mutants if m.sample_id is not None), key=lambda m: len(m.failed_tests))
    dropped = count["error"] + count["timeout"]
    lines = [
        f"{len(mutants)} mutants: {count['killed']} killed, {count['survived']} survived, {dropped} dropped",
        f"{len(candidates)} candidates; {count['killed'] - len(candidates)} killed mutants left no visible test",
        "",
        "Survivors (no test checks this behavior):",
    ]
    lines += [f"- {_change_line(m)}" for m in mutants if m.status == "survived"] or ["- none"]
    lines += ["", "Candidates, fewest hidden tests first:"]
    lines += [f"- {m.sample_id} ({len(m.failed_tests)} hidden) {_change_line(m)}" for m in candidates]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Make candidates from the command line, write one JSON line per mutant, and print the summary."""
    parser = argparse.ArgumentParser(description="Make experiment sample candidates from operator mutations.")
    parser.add_argument("--source", required=True, help="module to mutate, relative to the repo root")
    parser.add_argument("--tests", required=True, help="its approved test file, relative to the repo root")
    parser.add_argument("--spec", required=True, help="spec.md to put in every sample")
    parser.add_argument("--extra", action="append", default=[], help="another repo file every sample needs")
    parser.add_argument("--out", required=True, help="folder that receives one folder per candidate")
    parser.add_argument("--prefix", required=True, help="sample id prefix, like TKT")
    parser.add_argument("--repo", default=".", help="repo root, the current folder by default")
    parser.add_argument("--timeout", type=float, default=60.0, help="seconds allowed per pytest run")
    args = parser.parse_args(argv)
    module = load_module(args.repo, args.source, args.tests, args.spec, args.extra)
    mutants = make_candidates(module, args.out, args.prefix, args.timeout)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, f"{args.prefix}_mutants.jsonl"), "w", encoding="utf-8") as log_file:
        log_file.writelines(json.dumps(asdict(mutant)) + "\n" for mutant in mutants)
    print(summary_text(mutants), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())

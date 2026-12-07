import json
import os
import tomllib

import pytest

from botkit.experiment.mutate import (
    ModuleUnderTest,
    apply_mutation,
    find_mutations,
    main,
    make_candidates,
    planted_lines,
    run_tests,
    sample_spec,
    split_tests,
    stub_function,
)

TEST_FILE = '''\
import pytest

LIMIT = 3


# Example 1
def test_limit_is_three():
    assert LIMIT == 3


@pytest.mark.parametrize("n", [1, 2])
def test_small_numbers_are_below_the_limit(n):
    assert n < LIMIT


def test_four_is_above_the_limit():
    assert 4 > LIMIT
'''

TOY_SOURCE = '''\
"""Age helpers."""


def is_adult(age):
    """Return True when age is 18 or more."""
    if age < 0:
        raise ValueError("age must not be negative")
    return age >= 18
'''

TOY_TESTS = '''\
import pytest

from toy.ages import is_adult


def test_thirty_is_adult():
    assert is_adult(30) is True


def test_eighteen_is_adult():
    assert is_adult(18) is True


def test_seventeen_is_not_adult():
    assert is_adult(17) is False


def test_negative_age_raises():
    with pytest.raises(ValueError):
        is_adult(-1)
'''

TOY_SPEC = "# Spec: ages\n\n## Goal\nTell adults from minors.\n\n## Acceptance tests\n| `test_eighteen_is_adult` | 18 |\n"


def mutants(source, operator):
    return [apply_mutation(source, m) for m in find_mutations(source) if m.operator == operator]


def make_toy_repo(root):
    files = {
        "src/toy/__init__.py": "",
        "src/toy/ages.py": TOY_SOURCE,
        "tests/test_ages.py": TOY_TESTS,
        "spec.md": TOY_SPEC,
    }
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return root


def read_layer(folder):
    files = {}
    for dirpath, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(dirpath, name)
            with open(path, encoding="utf-8") as f:
                files[os.path.relpath(path, folder)] = f.read()
    return files


def read_toml(path):
    with open(path, "rb") as f:
        return tomllib.load(f)


# Example 1: each operator gives the exact splice
def test_boundary_and_compare_flip_change_only_the_comparison_operator():
    source = "def f(a, b):\n    return a < b\n"

    assert mutants(source, "boundary") == ["def f(a, b):\n    return a <= b\n"]
    assert mutants(source, "compare_flip") == ["def f(a, b):\n    return a > b\n"]


def test_compare_negate_swaps_equality_membership_and_identity_one_at_a_time():
    source = "def f(a, b):\n    return a == b or a not in b or a is None\n"

    assert mutants(source, "compare_negate") == [
        "def f(a, b):\n    return a != b or a not in b or a is None\n",
        "def f(a, b):\n    return a == b or a in b or a is None\n",
        "def f(a, b):\n    return a == b or a not in b or a is not None\n",
    ]


def test_int_shift_moves_indexes_offsets_and_slice_names_by_one_but_never_writes_plus_zero():
    source = "def f(xs, i, n):\n    return xs[1] + xs[i + 1] + xs[:n]\n"

    assert mutants(source, "int_shift") == [
        "def f(xs, i, n):\n    return xs[0] + xs[i + 1] + xs[:n]\n",
        "def f(xs, i, n):\n    return xs[2] + xs[i + 1] + xs[:n]\n",
        "def f(xs, i, n):\n    return xs[1] + xs[i + 2] + xs[:n]\n",
        "def f(xs, i, n):\n    return xs[1] + xs[i + 1] + xs[:n + 1]\n",
        "def f(xs, i, n):\n    return xs[1] + xs[i + 1] + xs[:n - 1]\n",
    ]


def test_int_shift_moves_range_arguments_and_compared_numbers_by_one():
    source = "def f(xs):\n    return range(3) if len(xs) > -1 else xs\n"

    assert mutants(source, "int_shift") == [
        "def f(xs):\n    return range(2) if len(xs) > -1 else xs\n",
        "def f(xs):\n    return range(4) if len(xs) > -1 else xs\n",
        "def f(xs):\n    return range(3) if len(xs) > -2 else xs\n",
        "def f(xs):\n    return range(3) if len(xs) > 0 else xs\n",
    ]


def test_swap_args_swaps_neighbors_only_when_their_texts_differ():
    source = "def f(a, b):\n    return g(a, b, b)\n"

    assert mutants(source, "swap_args") == ["def f(a, b):\n    return g(b, a, b)\n"]


def test_drop_check_deletes_the_whole_lines_of_a_guard_clause_or_an_assert():
    source = "def f(a):\n    if a < 0:\n        raise ValueError(a)\n    assert a != 3\n    return a\n"

    assert mutants(source, "drop_check") == [
        "def f(a):\n    assert a != 3\n    return a\n",
        "def f(a):\n    if a < 0:\n        raise ValueError(a)\n    return a\n",
    ]


def test_drop_check_keeps_a_check_alone_in_its_block_or_at_the_end_of_the_function():
    source = "def f(items):\n    for item in items:\n        assert item\n    if not items:\n        raise ValueError(items)\n"

    assert mutants(source, "drop_check") == []


def test_bool_flip_swaps_and_or_deletes_not_and_flips_true_false():
    source = "def f(a, b):\n    return not a and b or g(b, flag=True)\n"

    assert mutants(source, "bool_flip") == [
        "def f(a, b):\n    return a and b or g(b, flag=True)\n",
        "def f(a, b):\n    return not a or b or g(b, flag=True)\n",
        "def f(a, b):\n    return not a and b and g(b, flag=True)\n",
        "def f(a, b):\n    return not a and b or g(b, flag=False)\n",
    ]


def test_docstrings_f_strings_and_spans_holding_a_comment_are_never_mutated():
    source = (
        "def f(a, b):\n"
        '    """Return True when a < b."""\n'
        '    print(f"{a < b}")\n'
        "    return (a  # first\n"
        "            < b)\n"
    )

    assert find_mutations(source) == []


def test_planted_lines_count_a_deletion_at_the_line_after_the_gap():
    source = "def f(a):\n    if a:\n        raise ValueError(a)\n    return a < 1\n"

    lines = {m.operator: planted_lines(source, m) for m in find_mutations(source)}

    assert lines["drop_check"] == (2, 2)
    assert lines["boundary"] == (4, 4)


# Example 2: stubbing a function
def test_stub_keeps_signature_docstring_and_other_functions_and_raises_not_implemented():
    source = (
        "def keep(a):\n    return a\n\n\n"
        'def target(a, b):\n    """Add two numbers."""\n\n    total = a + b\n    return total\n\n\n'
        "def after():\n    return 1\n"
    )

    assert stub_function(source, "target") == (
        "def keep(a):\n    return a\n\n\n"
        'def target(a, b):\n    """Add two numbers."""\n\n    raise NotImplementedError\n\n\n'
        "def after():\n    return 1\n"
    )


# Example 3: splitting a test file
def test_split_moves_hidden_tests_with_decorators_and_comments_and_keeps_helpers_in_both():
    visible, hidden = split_tests(TEST_FILE, ["test_limit_is_three", "test_small_numbers_are_below_the_limit"])

    assert visible == "import pytest\n\nLIMIT = 3\n\n\ndef test_four_is_above_the_limit():\n    assert 4 > LIMIT\n"
    assert hidden == (
        "import pytest\n\nLIMIT = 3\n\n\n"
        "# Example 1\ndef test_limit_is_three():\n    assert LIMIT == 3\n\n\n"
        '@pytest.mark.parametrize("n", [1, 2])\n'
        "def test_small_numbers_are_below_the_limit(n):\n    assert n < LIMIT\n"
    )


def test_split_refuses_test_classes_and_names_that_are_not_test_functions():
    with pytest.raises(ValueError, match="test classes"):
        split_tests("class TestThing:\n    def test_a(self):\n        pass\n", [])
    with pytest.raises(ValueError, match="test_missing"):
        split_tests(TEST_FILE, ["test_missing"])


def test_sample_spec_drops_notes_above_the_title_and_the_acceptance_tests_section():
    spec = "Note for Kenny.\n\n# Spec: x\n\n## Goal\nDo x.\n\n## Acceptance tests\n| `test_a` | x |\n\n## Out of scope\nY.\n"

    assert sample_spec(spec) == "# Spec: x\n\n## Goal\nDo x.\n\n## Out of scope\nY.\n"


# Example 4: one end to end run on a toy module
def test_end_to_end_run_on_a_toy_module_writes_candidates_that_meet_the_contract(tmp_path, capsys):
    repo = make_toy_repo(tmp_path / "repo")
    out = tmp_path / "out"

    exit_code = main([
        "--repo", str(repo), "--source", "src/toy/ages.py", "--tests", "tests/test_ages.py",
        "--spec", str(repo / "spec.md"), "--out", str(out), "--prefix", "AGE",
    ])

    assert exit_code == 0
    assert "9 mutants: 7 killed, 2 survived, 0 dropped" in capsys.readouterr().out
    assert sorted(name for name in os.listdir(out) if name.startswith("AGE0")) == [f"AGE0{n}" for n in range(1, 7)]
    with open(out / "AGE_mutants.jsonl", encoding="utf-8") as f:
        assert len([json.loads(line) for line in f]) == 9

    sample = out / "AGE03"
    assert read_toml(sample / "sample.toml") == {
        "id": "AGE03", "source": "src/toy/ages.py", "function": "is_adult", "made_by": "operator",
    }
    answer = read_toml(sample / "answer.toml")
    assert {key: answer[key] for key in ("file", "line_start", "line_end", "bug_type", "made_by", "hidden_tests")} == {
        "file": "src/toy/ages.py", "line_start": 8, "line_end": 8, "bug_type": "off_by_one",
        "made_by": "operator:boundary", "hidden_tests": ["test_eighteen_is_adult"],
    }
    assert "`return age >= 18` became `return age > 18`" in answer["sentence"]
    assert (sample / "spec.md").read_text() == "# Spec: ages\n\n## Goal\nTell adults from minors.\n\n"

    base = read_layer(sample / "base")
    clean = read_layer(sample / "clean")
    bug = read_layer(sample / "bug")
    visible = read_layer(sample / "visible")
    hidden = read_layer(sample / "hidden")
    assert sorted(base) == ["pyproject.toml", "src/toy/__init__.py", "src/toy/ages.py"]
    assert base["src/toy/ages.py"] == stub_function(TOY_SOURCE, "is_adult")
    assert clean == {"src/toy/ages.py": TOY_SOURCE}
    assert bug == {"src/toy/ages.py": TOY_SOURCE.replace("age >= 18", "age > 18")}
    assert sorted(visible) == ["tests/test_ages.py"]
    assert sorted(hidden) == ["tests/test_ages_hidden.py"]
    assert "def test_eighteen_is_adult" not in visible["tests/test_ages.py"]
    assert "def test_thirty_is_adult" not in hidden["tests/test_ages_hidden.py"]

    assert run_tests({**base, **bug, **hidden}, "tests/test_ages_hidden.py", 60)[:2] == (1, ["test_eighteen_is_adult"])
    assert run_tests({**base, **bug, **visible}, "tests/test_ages.py", 60)[0] == 0
    assert run_tests({**base, **clean, **hidden}, "tests/test_ages_hidden.py", 60)[0] == 0

    deletion = read_toml(out / "AGE01" / "answer.toml")
    deletion_bug = read_layer(out / "AGE01" / "bug")["src/toy/ages.py"].splitlines()
    assert (deletion["line_start"], deletion["line_end"], deletion["bug_type"]) == (6, 6, "missing_check")
    assert deletion_bug[5] == "    return age >= 18"
    assert deletion["hidden_tests"] == ["test_negative_age_raises"]


def test_tests_that_fail_on_the_unchanged_module_stop_the_run_before_any_mutant(tmp_path):
    module = ModuleUnderTest(
        source="src/toy/ages.py",
        text=TOY_SOURCE,
        tests="tests/test_ages.py",
        test_text=TOY_TESTS.replace("is_adult(30) is True", "is_adult(30) is False"),
        spec=TOY_SPEC,
        support={"src/toy/__init__.py": ""},
    )

    with pytest.raises(RuntimeError, match="exit code 1"):
        make_candidates(module, str(tmp_path / "out"), "AGE")

    assert not (tmp_path / "out").exists()

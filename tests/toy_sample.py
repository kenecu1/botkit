"""A tiny experiment sample used by the validate and runner tests."""

import os

PYPROJECT = """\
[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
"""

BASE_AGES = '''\
"""Age helpers."""


def is_adult(age):
    """Return True when age is 18 or more."""
    raise NotImplementedError


def label(age):
    """Return a word for the age group."""
    return "adult" if is_adult(age) else "minor"
'''

CLEAN_AGES = '''\
"""Age helpers."""


def is_adult(age):
    """Return True when age is 18 or more."""
    if age < 0:
        raise ValueError("age must not be negative")
    return age >= 18


def label(age):
    """Return a word for the age group."""
    return "adult" if is_adult(age) else "minor"
'''

VISIBLE_TESTS = '''\
from toy.ages import is_adult, label


def test_thirty_is_adult():
    assert is_adult(30) is True


def test_ten_is_minor():
    assert label(10) == "minor"
'''

HIDDEN_TESTS = '''\
import pytest

from toy.ages import is_adult


def test_eighteen_is_adult():
    assert is_adult(18) is True


def test_negative_age_raises():
    with pytest.raises(ValueError):
        is_adult(-1)
'''

ANSWER = """\
file = "src/toy/ages.py"
line_start = 8
line_end = 8
bug_type = "off_by_one"
sentence = "An 18 year old is not an adult, because the check uses > instead of >=."
made_by = "operator:boundary"
hidden_tests = ["test_eighteen_is_adult"]
"""


def write_files(folder, files):
    for path, text in files.items():
        full_path = os.path.join(folder, path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as handle:
            handle.write(text)


def make_sample(root, sample_id="S01", bug=None, answer=ANSWER, clean_extra=None, bug_extra=None,
                visible=VISIBLE_TESTS, hidden=HIDDEN_TESTS, folder_name=None):
    folder = root / (folder_name or sample_id)
    write_files(folder, {
        "sample.toml": f'id = "{sample_id}"\nsource = "src/toy/ages.py"\nfunction = "is_adult"\nmade_by = "operator"\n',
        "spec.md": "is_adult(age) returns True for 18 and older and raises ValueError below 0.\n",
        "answer.toml": answer,
        "base/pyproject.toml": PYPROJECT,
        "base/src/toy/__init__.py": "",
        "base/src/toy/ages.py": BASE_AGES,
        "clean/src/toy/ages.py": CLEAN_AGES,
        "bug/src/toy/ages.py": bug if bug is not None else CLEAN_AGES.replace("age >= 18", "age > 18"),
        "visible/tests/test_ages.py": visible,
        "hidden/tests/test_ages_hidden.py": hidden,
    })
    write_files(folder / "clean", clean_extra or {})
    write_files(folder / "bug", bug_extra or {})
    return str(folder)

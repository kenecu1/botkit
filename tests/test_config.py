import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_pytest_imports_from_the_repos_own_src():
    """In a clone, tests must import the clone's code, not the installed copy."""
    with open(ROOT / "pyproject.toml", "rb") as f:
        settings = tomllib.load(f)
    assert settings["tool"]["pytest"]["ini_options"]["pythonpath"] == ["src"]
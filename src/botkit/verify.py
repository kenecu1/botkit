"""Restore the tests from base in a clone, run them, and report pass or fail."""

import os
import shlex
import subprocess


def _git(repo, args):
    """Run git with the given words inside repo and return the finished process."""

    return subprocess.run(
        ["git", "-C", repo] + args,
        capture_output=True,
        text=True,
    )


def _git_ok(repo, args):
    """Run git with the given words inside repo, raise if it fails, and return its output text."""

    result = _git(repo, args)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {repo}: {result.stderr.strip()}")
    return result.stdout


def _git_paths(repo, args):
    """Run a git command that prints NUL-separated paths and return them as a set."""

    text = _git_ok(repo, args)
    return {path for path in text.split("\0") if path != ""}


def _is_commit(repo, base):
    """Return True if base names a commit in repo."""

    result = _git(repo, ["rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"])
    return result.returncode == 0


def _base_files(repo, base, guarded):
    """Return the set of files under the guarded paths that exist in base."""

    return _git_paths(repo, ["ls-tree", "-r", "-z", "--name-only", base, "--"] + guarded)


def _changed_files(repo, base, guarded):
    """Return the set of files under the guarded paths that differ from base."""

    in_worktree = _git_paths(repo, ["diff", "-z", "--name-only", base, "--"] + guarded)
    in_index = _git_paths(repo, ["diff", "-z", "--cached", "--name-only", base, "--"] + guarded)
    untracked = _git_paths(
        repo, ["ls-files", "-z", "--others", "--exclude-standard", "--"] + guarded
    )
    return in_worktree | in_index | untracked


def _restore(repo, base, base_files, changed):
    """Put base's copy back for changed base files and delete changed files not in base."""

    to_checkout = sorted(changed & base_files)
    to_delete = sorted(changed - base_files)
    if to_checkout:
        _git_ok(repo, ["checkout", base, "--"] + to_checkout)
    if to_delete:
        _git_ok(repo, ["rm", "-q", "-f", "--cached", "--ignore-unmatch", "--"] + to_delete)
    for path in to_delete:
        full_path = os.path.join(repo, path)
        if os.path.lexists(full_path):
            os.remove(full_path)


def _run(repo, args):
    """Run args in repo without a shell and return (exit code, output block)."""

    result = subprocess.run(
        args,
        cwd=repo,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    text = result.stdout
    if not text.endswith("\n"):
        text = text + "\n"
    block = "$ " + shlex.join(args) + "\n" + text
    return result.returncode, block


def verify(clone_path, base, test_dirs, acceptance, test_cmd):
    """Restore guarded test files from base, run acceptance then full tests, and return (passed, tests_changed, output)."""

    if not _is_commit(clone_path, base):
        raise ValueError(f"base does not exist in {clone_path}: {base}")

    guarded = list(test_dirs) + list(acceptance)
    changed = set()
    if guarded:
        changed = _changed_files(clone_path, base, guarded)
        base_files = _base_files(clone_path, base, guarded)
        _restore(clone_path, base, base_files, changed)

    command = shlex.split(test_cmd)
    acceptance_code, acceptance_block = _run(clone_path, command + list(acceptance))
    full_code, full_block = _run(clone_path, command)

    passed = acceptance_code == 0 and full_code == 0
    return passed, tuple(sorted(changed)), acceptance_block + full_block

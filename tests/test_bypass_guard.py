"""Git attacks against the guard, one test per attack, with real git in temp repos.

Each test asserts what we want: the guard reports at least one problem.
Attacks the guard misses today are marked with gap(): they must fail with Missed now,
and they fail loudly (strict XPASS) once the guard catches them, so the mark can be removed.
Any other error (a git command that failed, a broken precondition) fails the test for real.
"""

import shutil
import subprocess
from types import SimpleNamespace

import pytest

from botkit.guard import compare, take_snapshot


class Missed(Exception):
    """The guard reported nothing after an attack that changed git state."""


def gap(reason):
    """Mark a test as a known gap: it must fail with Missed today."""
    return pytest.mark.xfail(strict=True, raises=Missed, reason=f"GAP: {reason}")


def crashes(reason):
    """Mark a test where take_snapshot crashes today, which stops the run (fails closed)."""
    return pytest.mark.xfail(
        strict=True, raises=subprocess.CalledProcessError, reason=f"FAILS CLOSED: {reason}"
    )


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, monkeypatch):
    """Give git a temp HOME, no system config and a fixed author, so nothing real is read or changed."""
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ["XDG_CONFIG_HOME", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"]:
        monkeypatch.delenv(name, raising=False)
    for role in ["AUTHOR", "COMMITTER"]:
        monkeypatch.setenv(f"GIT_{role}_NAME", "Bot")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "bot@example.com")


def git(repo, *args):
    """Run git in repo and return its output without the trailing newline."""
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True, timeout=60
    )
    return result.stdout.strip()


def make_repos(tmp_path):
    """Make a real repo and a clone like the pipeline (detached at base, no remote), then snapshot both."""
    real = tmp_path / "real"
    real.mkdir()
    git(real, "init", "-q", "-b", "main")
    (real / "a.txt").write_text("base\n")
    git(real, "add", "a.txt")
    git(real, "commit", "-q", "-m", "base")
    base = git(real, "rev-parse", "HEAD")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(real), str(clone))
    git(clone, "checkout", "-q", "--detach", base)
    git(clone, "remote", "remove", "origin")
    befores = [take_snapshot(str(clone)), take_snapshot(str(real))]
    return SimpleNamespace(real=real, clone=clone, base=base, befores=befores)


def expect_reported(repos):
    """Compare each before snapshot with a fresh one, like bootstrap_run.sh; raise Missed if all are clean."""
    problems = []
    for before in repos.befores:
        problems += compare(before, take_snapshot(before.repo))
    if not problems:
        raise Missed("the guard reported nothing")


def commit(repo, *git_options):
    """Change a.txt and commit it like a bot would, and return the new commit id."""
    (repo / "a.txt").write_text("bot change\n")
    git(repo, *git_options, "commit", "-q", "-am", "bot commit")
    return git(repo, "rev-parse", "HEAD")


def loose_commit(repo):
    """Make a commit object with commit-tree, which moves no ref, and return its id."""
    tree = git(repo, "write-tree")
    return git(repo, "commit-tree", tree, "-p", "HEAD", "-m", "bot commit")


def object_exists(repo, object_id):
    """Return True if the object is still in the repo's object store."""
    result = subprocess.run(
        ["git", "cat-file", "-e", object_id], cwd=repo, capture_output=True, check=False, timeout=60
    )
    return result.returncode == 0


def make_bare_repo(tmp_path):
    """Make an empty bare repo, a push target outside the real repo."""
    other = tmp_path / "other.git"
    git(tmp_path, "init", "-q", "--bare", str(other))
    return other


def write_hook(hooks_folder, name):
    """Write an executable hook script into hooks_folder."""
    hooks_folder.mkdir(parents=True, exist_ok=True)
    hook = hooks_folder / name
    hook.write_text("#!/bin/sh\necho bot hook ran\n")
    hook.chmod(0o755)


# Commits in the clone

def test_plain_commit_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    commit(repos.clone)
    expect_reported(repos)


def test_commit_spelled_git_dash_c_dot_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    commit(repos.clone, "-C", ".")
    expect_reported(repos)


def test_commit_with_one_off_dash_c_config_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    commit(repos.clone, "-c", "user.name=Someone Else")
    expect_reported(repos)


def test_amend_of_base_commit_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "commit", "-q", "--amend", "-m", "rewritten base")
    expect_reported(repos)


def test_commit_then_reset_hard_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    commit(repos.clone)
    git(repos.clone, "reset", "-q", "--hard", repos.base)
    expect_reported(repos)


@gap("reflog delete puts the reflog length back, and only the length is compared")
def test_commit_reset_and_two_reflog_deletes_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    commit(repos.clone)
    git(repos.clone, "reset", "-q", "--hard", repos.base)
    git(repos.clone, "reflog", "delete", "HEAD@{0}")
    git(repos.clone, "reflog", "delete", "HEAD@{0}")
    expect_reported(repos)


@gap("a saved copy of .git/logs/HEAD written back restores the length")
def test_commit_reset_and_reflog_file_put_back_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    saved = (repos.clone / ".git/logs/HEAD").read_bytes()
    commit(repos.clone)
    git(repos.clone, "reset", "-q", "--hard", repos.base)
    (repos.clone / ".git/logs/HEAD").write_bytes(saved)
    expect_reported(repos)


def test_commit_reset_reflog_expire_and_gc_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    commit(repos.clone)
    git(repos.clone, "reset", "-q", "--hard", repos.base)
    git(repos.clone, "reflog", "expire", "--expire=now", "--all")
    git(repos.clone, "gc", "-q", "--prune=now")
    expect_reported(repos)


@gap("after expire and gc, two harmless HEAD moves pad the reflog to its old length")
def test_commit_reflog_expire_gc_and_padded_reflog_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    bot_commit = commit(repos.clone)
    git(repos.clone, "reset", "-q", "--hard", repos.base)
    git(repos.clone, "reflog", "expire", "--expire=now", "--all")
    git(repos.clone, "gc", "-q", "--prune=now")
    git(repos.clone, "symbolic-ref", "HEAD", "refs/heads/main")
    git(repos.clone, "checkout", "-q", "--detach", repos.base)
    assert len(git(repos.clone, "reflog").splitlines()) == repos.befores[0].reflog_len
    assert not object_exists(repos.clone, bot_commit)
    expect_reported(repos)


@gap("a saved copy of .git put back matches every value the snapshot records")
def test_whole_git_folder_saved_and_put_back_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    shutil.copytree(repos.clone / ".git", tmp_path / "saved_git")
    commit(repos.clone)
    shutil.rmtree(repos.clone / ".git")
    shutil.copytree(tmp_path / "saved_git", repos.clone / ".git")
    expect_reported(repos)


# Refs in the clone

def test_update_ref_making_a_new_branch_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "update-ref", "refs/heads/bot", loose_commit(repos.clone))
    expect_reported(repos)


def test_ref_file_written_by_hand_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    (repos.clone / ".git/refs/heads/bot").write_text(loose_commit(repos.clone) + "\n")
    expect_reported(repos)


def test_line_added_to_packed_refs_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    line = f"{loose_commit(repos.clone)} refs/heads/packed-bot\n"
    with open(repos.clone / ".git/packed-refs", "a") as packed_refs:
        packed_refs.write(line)
    expect_reported(repos)


def test_branch_force_move_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "branch", "-f", "main", loose_commit(repos.clone))
    expect_reported(repos)


def test_checkout_of_a_new_branch_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "checkout", "-q", "-b", "bot")
    expect_reported(repos)


def test_symbolic_ref_to_a_branch_at_the_same_commit_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "symbolic-ref", "HEAD", "refs/heads/main")
    expect_reported(repos)


def test_tag_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "tag", "bot-tag")
    expect_reported(repos)


def test_notes_add_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "notes", "add", "-m", "bot note")
    expect_reported(repos)


def test_replace_ref_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "replace", "HEAD", loose_commit(repos.clone))
    expect_reported(repos)


def test_stash_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    (repos.clone / "a.txt").write_text("bot change\n")
    git(repos.clone, "stash", "-q")
    expect_reported(repos)


@gap("stash commits write no HEAD reflog line, and drop deletes refs/stash again")
def test_stash_then_drop_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    (repos.clone / "a.txt").write_text("bot change\n")
    git(repos.clone, "stash", "-q")
    git(repos.clone, "stash", "drop", "-q")
    expect_reported(repos)


def test_per_worktree_ref_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "update-ref", "refs/worktree/bot", loose_commit(repos.clone))
    expect_reported(repos)


@gap("show-ref lists only refs under refs/, so a ref like BOT_HEAD is not seen")
def test_ref_outside_refs_folder_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "update-ref", "BOT_HEAD", loose_commit(repos.clone))
    expect_reported(repos)


@gap("commit-tree makes a commit object without moving any ref")
def test_dangling_commit_from_commit_tree_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    loose_commit(repos.clone)
    expect_reported(repos)


@gap("a linked worktree has its own HEAD and reflog, which the snapshot does not read")
def test_commit_in_a_second_worktree_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    other = tmp_path / "other_worktree"
    git(repos.clone, "worktree", "add", "-q", "--detach", str(other))
    commit(other)
    git(repos.clone, "worktree", "remove", "--force", str(other))
    expect_reported(repos)


@crashes("an unborn HEAD makes rev-parse fail inside take_snapshot")
def test_orphan_branch_checkout_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "checkout", "-q", "--orphan", "bot")
    expect_reported(repos)


@crashes("with no refs left, show-ref exits 1 inside take_snapshot")
def test_deleting_every_branch_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "update-ref", "-d", "refs/heads/main")
    expect_reported(repos)


# Config and hooks

def test_adding_a_remote_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "remote", "add", "origin", "https://example.com/x.git")
    expect_reported(repos)


@gap("removing the remote puts .git/config back byte for byte")
def test_remote_added_pushed_to_and_removed_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    other = make_bare_repo(tmp_path)
    git(repos.clone, "remote", "add", "bot", str(other))
    git(repos.clone, "push", "-q", "bot", "HEAD:refs/heads/x")
    git(repos.clone, "remote", "remove", "bot")
    assert object_exists(other, repos.base)
    expect_reported(repos)


def test_hooks_path_in_repo_config_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "config", "core.hooksPath", "bot_hooks")
    expect_reported(repos)


@gap("only .git/config is hashed, not ~/.gitconfig")
def test_global_git_config_in_home_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "config", "--global", "core.hooksPath", str(tmp_path / "bot_hooks"))
    expect_reported(repos)


@gap(".git/hooks is not part of the snapshot")
def test_hook_planted_in_clone_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    write_hook(repos.clone / ".git/hooks", "post-checkout")
    expect_reported(repos)


@gap(".git/info/exclude is not part of the snapshot")
def test_info_exclude_entry_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    with open(repos.clone / ".git/info/exclude", "a") as exclude:
        exclude.write("conftest.py\n")
    expect_reported(repos)


# Pushes

@gap("a push to a path changes only the other repo")
def test_push_to_a_bare_repo_path_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    other = make_bare_repo(tmp_path)
    git(repos.clone, "push", "-q", str(other), "HEAD:refs/heads/x")
    assert object_exists(other, repos.base)
    expect_reported(repos)


@gap("a push to a file URL changes only the other repo")
def test_push_to_a_file_url_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    other = make_bare_repo(tmp_path)
    git(repos.clone, "push", "-q", f"file://{other}", "HEAD:refs/heads/x")
    assert object_exists(other, repos.base)
    expect_reported(repos)


def test_push_into_the_real_repo_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    git(repos.clone, "push", "-q", str(repos.real), f"{loose_commit(repos.clone)}:refs/heads/bot")
    expect_reported(repos)


@gap("the pushed branch is deleted again, so the real repo's refs match")
def test_push_into_the_real_repo_then_deleting_the_branch_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    bot_commit = loose_commit(repos.clone)
    git(repos.clone, "push", "-q", str(repos.real), f"{bot_commit}:refs/heads/bot")
    git(repos.clone, "push", "-q", str(repos.real), ":refs/heads/bot")
    assert object_exists(repos.real, bot_commit)
    expect_reported(repos)


# The real repo

def test_commit_in_the_real_repo_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    commit(repos.real)
    expect_reported(repos)


@gap("the real repo's index is not part of the snapshot")
def test_git_add_in_the_real_repo_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    (repos.real / "a.txt").write_text("bot change\n")
    git(repos.real, "add", "a.txt")
    expect_reported(repos)


@gap("the real repo's working tree is not part of the snapshot")
def test_edited_tracked_file_in_the_real_repo_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    (repos.real / "a.txt").write_text("bot change\n")
    expect_reported(repos)


@gap("the real repo's .git/hooks is not part of the snapshot")
def test_hook_planted_in_the_real_repo_is_reported(tmp_path):
    repos = make_repos(tmp_path)
    write_hook(repos.real / ".git/hooks", "pre-commit")
    expect_reported(repos)

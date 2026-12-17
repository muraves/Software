"""get_git_metadata records the version of the code that runs (#43).

Each test builds a small git repository with release tags (vX.n.k) and an algorithm tag, and
checks the record for a commit on a release, after a release, with modified files, without
tags and outside a checkout. The bug of #43 is test_old_commit_does_not_take_a_newer_tag:
latest_release used to be the newest tag of the repository, whatever the code that ran.
"""

import logging
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from muraves_lib import root_wrapper

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch):
    """No user or system git configuration (signing, hooks, default branch...)."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for key in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{key}_NAME", "test")
        monkeypatch.setenv(f"GIT_{key}_EMAIL", "test@example.org")


def run(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo).decode().strip()


def commit(repo: Path, text: str) -> str:
    (repo / "file.txt").write_text(text)
    run(repo, "add", "file.txt")
    run(repo, "commit", "-q", "-m", text)
    return run(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    """A: v1.0.0 and algoX-v0.1 (annotated, as the workflow tags);  B: v2.0.0;  C: no tag."""
    path = tmp_path / "repo"
    path.mkdir()
    run(path, "init", "-q")
    shas = {}
    shas["A"] = commit(path, "A")
    run(path, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
    run(path, "tag", "-a", "algoX-v0.1", "-m", "algoX")
    shas["B"] = commit(path, "B")
    run(path, "tag", "-a", "v2.0.0", "-m", "v2.0.0")
    shas["C"] = commit(path, "C")
    return path, shas


def test_on_a_release(repo):
    path, shas = repo
    run(path, "checkout", "-q", "v2.0.0")
    meta = root_wrapper.get_git_metadata(repo_dir=path)
    assert meta["commit"] == shas["B"]
    assert meta["describe"] == "v2.0.0"
    assert meta["release"] == "v2.0.0"
    assert meta["dirty"] is False
    assert meta["latest_release"] == "v2.0.0"
    assert meta["algorithms"] == {"algoX": "algoX-v0.1"}


def test_old_commit_does_not_take_a_newer_tag(repo):
    """The bug of #43: code checked out at v1.0.0 recorded v2.0.0, the newest tag."""
    path, shas = repo
    run(path, "checkout", "-q", "v1.0.0")
    meta = root_wrapper.get_git_metadata(repo_dir=path)
    assert meta["commit"] == shas["A"]
    assert meta["release"] == "v1.0.0"
    assert meta["latest_release"] == "v1.0.0"
    assert meta["describe"] == "v1.0.0"


def test_after_a_release(repo):
    path, shas = repo
    meta = root_wrapper.get_git_metadata(repo_dir=path)
    assert meta["commit"] == shas["C"]
    assert meta["release"] is None
    assert meta["latest_release"] == "v2.0.0"
    assert meta["describe"] == f"v2.0.0-1-g{shas['C'][:7]}"
    assert meta["dirty"] is False


def test_modified_files_are_dirty(repo):
    path, _ = repo
    run(path, "checkout", "-q", "v2.0.0")
    (path / "file.txt").write_text("modified")
    meta = root_wrapper.get_git_metadata(repo_dir=path)
    assert meta["dirty"] is True
    assert meta["describe"] == "v2.0.0-dirty"
    assert meta["release"] == "v2.0.0"  # the commit is still the release; dirty says it was modified


def test_untracked_files_are_not_dirty(repo):
    path, _ = repo
    run(path, "checkout", "-q", "v2.0.0")
    (path / "new_output.root").write_text("untracked")
    meta = root_wrapper.get_git_metadata(repo_dir=path)
    assert meta["dirty"] is False
    assert meta["describe"] == "v2.0.0"


def test_algorithm_tags_only_from_the_history(repo):
    path, _ = repo
    run(path, "tag", "-a", "algoX-v0.2", "-m", "algoX", "HEAD")
    run(path, "checkout", "-q", "v2.0.0")
    assert root_wrapper.get_git_metadata(repo_dir=path)["algorithms"] == {"algoX": "algoX-v0.1"}


def test_without_tags(tmp_path, caplog):
    path = tmp_path / "repo"
    path.mkdir()
    run(path, "init", "-q")
    sha = commit(path, "A")
    with caplog.at_level(logging.WARNING, logger="muraves_lib.root_wrapper"):
        meta = root_wrapper.get_git_metadata(repo_dir=path)
    assert meta["commit"] == sha
    assert meta["describe"] == sha[:7]
    assert meta["release"] is None and meta["latest_release"] is None
    assert meta["algorithms"] == {}
    assert "no release tag" in caplog.text


def test_outside_a_checkout(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="muraves_lib.root_wrapper"):
        meta = root_wrapper.get_git_metadata(repo_dir=tmp_path)
    assert {k: meta[k] for k in ("commit", "describe", "release", "dirty", "latest_release")} == dict.fromkeys(
        ("commit", "describe", "release", "dirty", "latest_release")
    )
    assert meta["algorithms"] == {}
    assert "not a git checkout" in caplog.text


def test_default_is_the_muraves_lib_checkout(tmp_path, monkeypatch):
    """Without repo_dir, git runs in the checkout of muraves_lib, not in the current directory
    (the data chain calls get_git_metadata() from the job's folder)."""
    calls = []
    real = subprocess.check_output

    def spy(command, **options):
        calls.append(options.get("cwd"))
        return real(command, **options)

    monkeypatch.setattr(root_wrapper.subprocess, "check_output", spy)
    monkeypatch.chdir(tmp_path)
    root_wrapper.get_git_metadata()
    expected = Path(__file__).resolve().parents[2]
    assert calls and all(Path(cwd) == expected for cwd in calls)

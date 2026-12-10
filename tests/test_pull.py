#
#   test_pull.py
#
#   `yunetas pull`, one repository at a time (git_pull.pull_repo) and the
#   command over the SDK and the registered projects. Real git repositories in
#   a temporary directory, each with a bare "remote": what a node has, with no
#   network.
#
#   It pulls by fast-forward, brings a submodule that lags forward, and
#   refuses, touching nothing, a repository with changes in tracked files, a
#   detached HEAD, a branch with no upstream, or a submodule ahead of its
#   pointer or with changes.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import json
import os
import subprocess

import pytest
from typer.testing import CliRunner

import yunetas.git_pull as gp
import yunetas.main as m

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch, tmp_path):
    """No config of the machine reaches git; file:// submodules are allowed."""
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "protocol.file.allow")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "always")
    monkeypatch.setenv("GIT_CONFIG_KEY_1", "init.defaultBranch")
    monkeypatch.setenv("GIT_CONFIG_VALUE_1", "main")


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True, text=True)
    assert r.returncode == 0, f"git {' '.join(args)}: {r.stderr}"
    return r.stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"{name}: {text}")


def make_remote(tmp_path, name, files):
    """(bare remote, a clone that pushes to it) with `files` committed."""
    remote = tmp_path / f"{name}.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    seed = tmp_path / f"{name}-seed"
    git(tmp_path, "clone", "-q", str(remote), str(seed))
    for fname, text in files.items():
        commit(seed, fname, text)
    git(seed, "push", "-q", "origin", "main")
    return remote, seed


def clone(tmp_path, remote, name):
    path = tmp_path / name
    git(tmp_path, "clone", "-q", "--recurse-submodules", str(remote), str(path))
    return path


@pytest.fixture
def repo(tmp_path):
    """(remote, seed, local): local is a clone, up to date."""
    remote, seed = make_remote(tmp_path, "repo", {"a.txt": "1"})
    local = clone(tmp_path, remote, "local")
    return remote, seed, local


#
#   One repository
#
def test_up_to_date(repo):
    _, _, local = repo
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "up_to_date", r
    assert r["before"] == r["after"]
    assert r["commits"] == 0


def test_a_new_commit_is_pulled(repo):
    _, seed, local = repo
    commit(seed, "b.txt", "2")
    git(seed, "push", "-q", "origin", "main")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "updated", r
    assert r["commits"] == 1
    assert r["changed"] == ["b.txt"]
    assert (local / "b.txt").read_text() == "2"


def test_changes_in_tracked_files_are_refused_untouched(repo):
    _, seed, local = repo
    commit(seed, "b.txt", "2")
    git(seed, "push", "-q", "origin", "main")
    (local / "a.txt").write_text("local change")
    head = git(local, "rev-parse", "HEAD")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "refused", r
    assert "changes in tracked files" in r["reason"]
    assert "a.txt" in r["reason"]
    assert git(local, "rev-parse", "HEAD") == head
    assert (local / "a.txt").read_text() == "local change"


def test_untracked_files_do_not_stop_it(repo):
    _, seed, local = repo
    commit(seed, "b.txt", "2")
    git(seed, "push", "-q", "origin", "main")
    (local / "notes.txt").write_text("mine")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "updated", r
    assert (local / "notes.txt").read_text() == "mine"


def test_a_detached_head_is_refused_and_says_the_tag(repo):
    _, _, local = repo
    git(local, "tag", "-a", "7.99.0", "-m", "t")
    git(local, "checkout", "-q", "7.99.0")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "refused", r
    assert "detached" in r["reason"]
    assert "7.99.0" in r["reason"]
    assert "git checkout main" in r["reason"]


def test_a_branch_with_no_upstream_is_refused(repo):
    _, _, local = repo
    git(local, "checkout", "-q", "-b", "feature")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "refused", r
    assert "no upstream" in r["reason"]


def test_a_directory_that_is_no_checkout_is_skipped(tmp_path):
    plain = tmp_path / "sparse-sdk"
    plain.mkdir()
    r = gp.pull_repo("x", str(plain))
    assert r["status"] == "skipped"
    assert r["reason"] == "not a git checkout"


def test_a_branch_that_diverged_fails_and_keeps_its_commit(repo):
    _, seed, local = repo
    commit(seed, "b.txt", "upstream")
    git(seed, "push", "-q", "origin", "main")
    commit(local, "c.txt", "local")
    head = git(local, "rev-parse", "HEAD")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "failed", r
    assert git(local, "rev-parse", "HEAD") == head


#
#   Submodules
#
@pytest.fixture
def with_submodule(tmp_path):
    """(super seed, sub seed, local): the super repository has the sub one at sub/."""
    sub_remote, sub_seed = make_remote(tmp_path, "sub", {"s.txt": "1"})
    super_remote, super_seed = make_remote(tmp_path, "super", {"a.txt": "1"})
    git(super_seed, "submodule", "add", "-q", str(sub_remote), "sub")
    git(super_seed, "commit", "-q", "-m", "sub")
    git(super_seed, "push", "-q", "origin", "main")
    local = clone(tmp_path, super_remote, "local")
    return super_seed, sub_seed, local


def move_submodule_upstream(super_seed, sub_seed):
    """A new commit in the sub repository, and the super repository records it."""
    commit(sub_seed, "s.txt", "2")
    git(sub_seed, "push", "-q", "origin", "main")
    git(super_seed / "sub", "pull", "-q", "origin", "main")
    git(super_seed, "add", "sub")
    git(super_seed, "commit", "-q", "-m", "sub moved")
    git(super_seed, "push", "-q", "origin", "main")


def test_a_moved_submodule_is_checked_out_too(with_submodule):
    super_seed, sub_seed, local = with_submodule
    move_submodule_upstream(super_seed, sub_seed)
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "updated", r
    assert (local / "sub" / "s.txt").read_text() == "2"
    status = git(local, "submodule", "status", "--recursive")
    assert not status.startswith(("+", "-"))


def test_a_submodule_left_behind_by_a_bare_pull_is_brought_forward(with_submodule):
    super_seed, sub_seed, local = with_submodule
    move_submodule_upstream(super_seed, sub_seed)
    git(local, "pull", "-q", "--no-recurse-submodules")
    assert git(local, "submodule", "status").startswith("+")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "up_to_date", r
    assert (local / "sub" / "s.txt").read_text() == "2"
    assert not git(local, "submodule", "status").startswith("+")


def test_a_submodule_ahead_of_its_pointer_is_refused(with_submodule):
    _, _, local = with_submodule
    git(local / "sub", "checkout", "-q", "main")
    commit(local / "sub", "t.txt", "not recorded yet")
    head = git(local / "sub", "rev-parse", "HEAD")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "refused", r
    assert "AHEAD" in r["reason"]
    assert "sub" in r["reason"]
    assert git(local / "sub", "rev-parse", "HEAD") == head


def test_changes_in_a_submodule_are_refused(with_submodule):
    _, _, local = with_submodule
    (local / "sub" / "s.txt").write_text("local change")
    r = gp.pull_repo("x", str(local))
    assert r["status"] == "refused", r
    assert "submodule sub" in r["reason"]


#
#   The command
#
@pytest.fixture
def cli(monkeypatch, tmp_path):
    """
    An SDK checkout and a registered project, each a clone of its own remote.
    Answers (sdk seed, sdk local, project seed, project local).
    """
    sdk_remote, sdk_seed = make_remote(
        tmp_path, "sdk", {"YUNETA_VERSION": "YUNETA_VERSION=7.99.0\n"}
    )
    sdk = clone(tmp_path, sdk_remote, "yunetas")
    prj_remote, prj_seed = make_remote(tmp_path, "prj", {"README.md": "1"})
    prj = clone(tmp_path, prj_remote, "myapp")
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": [{"name": "myapp", "path": str(prj)}]}))
    monkeypatch.setattr(m, "YUNETAS_BASE", str(sdk))
    monkeypatch.setattr(m, "PROJECTS_REGISTRY_PATH", str(registry))
    monkeypatch.setattr(m, "ext_libs_mismatch", lambda: None)
    monkeypatch.setattr(m, "final_messages", [])
    return sdk_seed, sdk, prj_seed, prj


def test_nothing_new(cli):
    result = runner.invoke(m.app, ["pull"])
    assert result.exit_code == 0, result.output
    assert "Nothing new to build." in result.output
    assert "Next:" not in result.output


def test_a_new_yuneta_version_asks_for_init_then_build(cli):
    sdk_seed, sdk, _, _ = cli
    commit(sdk_seed, "YUNETA_VERSION", "YUNETA_VERSION=7.99.1\n")
    git(sdk_seed, "push", "-q", "origin", "main")
    result = runner.invoke(m.app, ["pull"])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "yunetas init" in out
    assert out.index("yunetas init") < out.index("yunetas build")
    assert (sdk / "YUNETA_VERSION").read_text() == "YUNETA_VERSION=7.99.1\n"


def test_a_project_alone_asks_to_build_that_project(cli):
    _, _, prj_seed, _ = cli
    commit(prj_seed, "b.txt", "2")
    git(prj_seed, "push", "-q", "origin", "main")
    result = runner.invoke(m.app, ["pull"])
    assert result.exit_code == 0, result.output
    assert "yunetas build myapp" in result.output
    assert "yunetas init" not in result.output


def test_stale_external_libraries_come_first(cli, monkeypatch):
    monkeypatch.setattr(m, "ext_libs_mismatch", lambda: "installed 1.36, needs 1.37")
    result = runner.invoke(m.app, ["pull", "--sdk-only"])
    assert result.exit_code == 0, result.output
    assert "./extrae.sh && ./configure-libs.sh" in result.output
    assert "installed 1.36, needs 1.37" in result.output


def test_a_refused_repository_makes_it_fail_and_the_others_are_pulled(cli):
    _, sdk, prj_seed, prj = cli
    (sdk / "YUNETA_VERSION").write_text("YUNETA_VERSION=local\n")
    commit(prj_seed, "b.txt", "2")
    git(prj_seed, "push", "-q", "origin", "main")
    result = runner.invoke(m.app, ["pull"])
    assert result.exit_code == 1, result.output
    assert "REFUSED" in result.output
    assert (prj / "b.txt").read_text() == "2"


def test_names_pull_only_those_projects(cli):
    sdk_seed, sdk, _, _ = cli
    commit(sdk_seed, "YUNETA_VERSION", "YUNETA_VERSION=7.99.1\n")
    git(sdk_seed, "push", "-q", "origin", "main")
    result = runner.invoke(m.app, ["pull", "myapp"])
    assert result.exit_code == 0, result.output
    assert (sdk / "YUNETA_VERSION").read_text() == "YUNETA_VERSION=7.99.0\n"

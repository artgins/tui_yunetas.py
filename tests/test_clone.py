#
#   test_clone.py
#
#   `yunetas clone-sdk`: the repository of the SDK into the sparse SDK that
#   the package made, at the tag of the installed version or at origin/main,
#   with its submodules; outputs/, outputs_ext/ and .config stay; a failed
#   fetch leaves no .git behind. And `yunetas clone-project`: a project
#   beside the SDK, cloned and registered. Real git repositories with bare
#   remotes in a temporary directory.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import json
import os
import subprocess

import pytest
from typer.testing import CliRunner

import yunetas.git_clone as gc
import yunetas.main as m
from conftest import commit, git, make_remote

runner = CliRunner()
pytestmark = pytest.mark.usefixtures("isolated_git")

TOOL = "#!/bin/sh\necho the tool of the release\n"
VERSION_H = '#pragma once\n#define YUNETA_VERSION "7.99.0"\n'


@pytest.fixture
def sdk_remote(tmp_path):
    """
    The remote of the SDK: a tag 7.99.0 and a later commit on main; a
    submodule at kernel/js/sub; outputs/, outputs_ext/ and .config ignored.
    """
    sub_remote, _ = make_remote(tmp_path, "sub", {"s.txt": "sub"})
    remote = tmp_path / "yunetas.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    seed = tmp_path / "yunetas-seed"
    git(tmp_path, "clone", "-q", str(remote), str(seed))
    (seed / "tools").mkdir()
    (seed / "tools" / "tool.sh").write_text(TOOL)
    (seed / "YUNETA_VERSION").write_text("YUNETA_VERSION=7.99.0\n")
    (seed / ".gitignore").write_text("outputs/\noutputs_ext/\n.config\n")
    git(seed, "add", "-A")
    git(seed, "submodule", "add", "-q", str(sub_remote), "kernel/js/sub")
    git(seed, "commit", "-q", "-m", "7.99.0")
    git(seed, "tag", "-a", "7.99.0", "-m", "7.99.0")
    commit(seed, "NEWS", "after the tag")
    git(seed, "push", "-q", "origin", "main", "--tags")
    return remote


@pytest.fixture
def sparse(tmp_path):
    """The sparse SDK that the package leaves: outputs/, outputs_ext/, tools/, .config."""
    base = tmp_path / "development" / "yunetas"
    (base / "outputs" / "include").mkdir(parents=True)
    (base / "outputs" / "include" / "yuneta_version.h").write_text(VERSION_H)
    (base / "outputs_ext").mkdir()
    (base / "outputs_ext" / "lib.a").write_text("archive")
    (base / "tools").mkdir()
    (base / "tools" / "tool.sh").write_text(TOOL)
    (base / ".config").write_text("CONFIG_X=y\n")
    return base


#
#   clone-sdk
#
def test_the_sparse_sdk_becomes_the_tag_of_its_version(sdk_remote, sparse):
    r = gc.clone_sdk(str(sparse), str(sdk_remote), main=False)
    assert r["status"] == "cloned", r
    assert r["ref"] == "7.99.0"
    assert r["differs"] == []
    assert git(sparse, "describe", "--tags", "--exact-match", "HEAD") == "7.99.0"
    assert not (sparse / "NEWS").exists()
    assert (sparse / "kernel" / "js" / "sub" / "s.txt").read_text() == "sub"
    assert (sparse / "outputs_ext" / "lib.a").read_text() == "archive"
    assert (sparse / ".config").read_text() == "CONFIG_X=y\n"
    assert (sparse / "outputs" / "include" / "yuneta_version.h").read_text() == VERSION_H


def test_main_follows_origin_main(sdk_remote, sparse):
    r = gc.clone_sdk(str(sparse), str(sdk_remote), main=True)
    assert r["status"] == "cloned", r
    assert git(sparse, "symbolic-ref", "--short", "HEAD") == "main"
    assert git(sparse, "rev-parse", "--abbrev-ref", "main@{u}") == "origin/main"
    assert (sparse / "NEWS").read_text() == "after the tag"


def test_the_tracked_files_become_those_of_the_tag(sdk_remote, sparse):
    (sparse / "tools" / "tool.sh").write_text("#!/bin/sh\necho another\n")
    r = gc.clone_sdk(str(sparse), str(sdk_remote), main=False)
    assert r["status"] == "cloned", r
    assert r["differs"] == []
    assert (sparse / "tools" / "tool.sh").read_text() == TOOL


def test_a_file_of_the_package_that_the_tag_has_not_is_said(sdk_remote, sparse):
    (sparse / "tools" / "old-tool.sh").write_text("#!/bin/sh\n")
    r = gc.clone_sdk(str(sparse), str(sdk_remote), main=False)
    assert r["status"] == "cloned", r
    assert r["differs"] == ["?? tools/old-tool.sh"]


def test_a_checkout_is_left_alone(sdk_remote, sparse):
    assert gc.clone_sdk(str(sparse), str(sdk_remote), main=False)["status"] == "cloned"
    r = gc.clone_sdk(str(sparse), str(sdk_remote), main=False)
    assert r["status"] == "skipped"
    assert "yunetas pull" in r["reason"]


def test_a_directory_that_is_not_the_sparse_sdk_is_refused(sdk_remote, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "YUNETA_VERSION").write_text("YUNETA_VERSION=1.0.0\n")
    (other / "notes.txt").write_text("mine")
    r = gc.clone_sdk(str(other), str(sdk_remote), main=False)
    assert r["status"] == "refused", r
    assert not (other / ".git").exists()
    assert (other / "notes.txt").read_text() == "mine"


def test_no_version_and_no_main_is_refused(sdk_remote, sparse):
    (sparse / "outputs" / "include" / "yuneta_version.h").unlink()
    r = gc.clone_sdk(str(sparse), str(sdk_remote), main=False)
    assert r["status"] == "refused", r
    assert "--main" in r["reason"]
    assert not (sparse / ".git").exists()


def test_a_tag_the_remote_has_not_fails_and_leaves_no_git(sdk_remote, sparse):
    (sparse / "outputs" / "include" / "yuneta_version.h").write_text(
        '#define YUNETA_VERSION "7.99.1"\n'
    )
    r = gc.clone_sdk(str(sparse), str(sdk_remote), main=False)
    assert r["status"] == "failed", r
    assert "no tag 7.99.1" in r["reason"]
    assert not (sparse / ".git").exists()
    assert gc.sdk_dir_state(str(sparse)) == "sparse"


def test_a_fetch_that_fails_leaves_no_git(sparse, tmp_path):
    r = gc.clone_sdk(str(sparse), str(tmp_path / "no-such.git"), main=False)
    assert r["status"] == "failed", r
    assert not (sparse / ".git").exists()


def test_an_empty_directory_takes_the_sdk_too(sdk_remote, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    r = gc.clone_sdk(str(empty), str(sdk_remote), main=True)
    assert r["status"] == "cloned", r
    assert (empty / "YUNETA_VERSION").exists()


def test_a_sparse_sdk_of_another_user_is_trusted_once(sdk_remote, sparse, monkeypatch):
    # The package gives the directory to yuneta; git refuses it to a developer.
    def trusted():
        out = subprocess.run(["git", "config", "--global", "--get-all", "safe.directory"],
                             capture_output=True, text=True, cwd=str(sparse)).stdout
        return out.splitlines()

    assert gc.trust_repository(str(sparse)) == (False, None)      # the own directory
    assert trusted() == []
    other = os.geteuid() + 1
    monkeypatch.setattr(gc.os, "geteuid", lambda: other)
    r = gc.clone_sdk(str(sparse), str(sdk_remote), False)
    assert r["status"] == "cloned", r
    assert r["trusted"]
    assert trusted() == [os.path.realpath(sparse)]
    assert gc.trust_repository(str(sparse)) == (False, None)


def test_the_command_says_what_to_run_next(sdk_remote, sparse, monkeypatch):
    monkeypatch.setattr(m, "YUNETAS_BASE", str(sparse))
    result = runner.invoke(m.app, ["clone-sdk", "--url", str(sdk_remote)])
    assert result.exit_code == 0, result.output
    out = " ".join(result.output.split())
    assert "cloned" in out and "at 7.99.0" in out
    assert "./extrae.sh && ./configure-libs.sh" in out
    assert "yunetas init && yunetas build" in out
    assert "yunetas restart-agents" in out
    assert "Keep the package installed" in out
    assert "git checkout main" in out


def test_the_command_fails_when_refused(sdk_remote, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    (other / "x").write_text("x")
    monkeypatch.setattr(m, "YUNETAS_BASE", str(other))
    result = runner.invoke(m.app, ["clone-sdk", "--url", str(sdk_remote)])
    assert result.exit_code == 1
    assert "REFUSED" in result.output


#
#   clone-project
#
def test_project_names_from_urls():
    assert gc.project_name_of("https://github.com/org/myapp.git") == "myapp"
    assert gc.project_name_of("https://github.com/org/myapp/") == "myapp"
    assert gc.project_name_of("git@github.com:org/myapp.git") == "myapp"
    assert gc.project_name_of("git@host:myapp") == "myapp"


@pytest.fixture
def projects(monkeypatch, tmp_path):
    """A project remote (it has yunos/CMakeLists.txt), the SDK path, a registry."""
    remote = tmp_path / "myapp.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    seed = tmp_path / "myapp-seed"
    git(tmp_path, "clone", "-q", str(remote), str(seed))
    (seed / "yunos").mkdir()
    (seed / "yunos" / "CMakeLists.txt").write_text("project(myapp)\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "myapp")
    git(seed, "push", "-q", "origin", "main")
    base = tmp_path / "development" / "yunetas"
    base.mkdir(parents=True)
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": []}))
    monkeypatch.setattr(m, "YUNETAS_BASE", str(base))
    monkeypatch.setattr(m, "PROJECTS_REGISTRY_PATH", str(registry))
    return remote, tmp_path / "development" / "projects", registry


def registered(registry):
    return json.loads(registry.read_text())["projects"]


def test_a_project_is_cloned_beside_the_sdk_and_registered(projects):
    remote, pdir, registry = projects
    result = runner.invoke(m.app, ["clone-project", str(remote)])
    assert result.exit_code == 0, result.output
    assert (pdir / "myapp" / "yunos" / "CMakeLists.txt").exists()
    assert registered(registry) == [{"name": "myapp", "path": str(pdir / "myapp")}]
    assert "yunetas init myapp" in result.output
    assert "yunetas build myapp" in result.output


def test_a_second_run_finds_it_cloned_and_registered(projects):
    remote, _, registry = projects
    assert runner.invoke(m.app, ["clone-project", str(remote)]).exit_code == 0
    result = runner.invoke(m.app, ["clone-project", str(remote) + "/"])
    assert result.exit_code == 0, result.output
    assert "already cloned" in result.output
    assert "already registered" in result.output
    assert len(registered(registry)) == 1


def test_a_directory_of_another_repository_is_refused(projects, tmp_path):
    remote, pdir, registry = projects
    other_remote, _ = make_remote(tmp_path, "other", {"a.txt": "1"})
    git(tmp_path, "clone", "-q", str(other_remote), str(pdir / "myapp"))
    result = runner.invoke(m.app, ["clone-project", str(remote)])
    assert result.exit_code == 1
    assert "a clone of another repository" in result.output
    assert registered(registry) == []


def test_a_repository_that_is_no_project_is_not_registered(projects, tmp_path):
    _, pdir, registry = projects
    plain, _ = make_remote(tmp_path, "plain", {"a.txt": "1"})
    result = runner.invoke(m.app, ["clone-project", str(plain)])
    assert result.exit_code == 1
    assert (pdir / "plain" / "a.txt").exists()
    assert "not registered" in result.output
    assert registered(registry) == []


def test_name_and_projects_dir(projects, tmp_path):
    remote, _, registry = projects
    where = tmp_path / "elsewhere"
    result = runner.invoke(
        m.app, ["clone-project", str(remote), "--name", "app2", "--projects-dir", str(where)]
    )
    assert result.exit_code == 0, result.output
    assert registered(registry) == [{"name": "app2", "path": str(where / "app2")}]


def test_name_takes_one_url(projects):
    remote, _, _ = projects
    result = runner.invoke(m.app, ["clone-project", str(remote), str(remote), "--name", "x"])
    assert result.exit_code == 2


def test_register_project_keeps_its_errors(projects, tmp_path):
    _, _, registry = projects
    result = runner.invoke(m.app, ["register-project", str(tmp_path / "nothing")])
    assert result.exit_code == 1
    assert "does not exist" in result.output

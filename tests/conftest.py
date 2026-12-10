#
#   conftest.py
#
#   A fake ycommand for the tests of the agent tools: a shell script that
#   answers each `-c <command>` with a canned output and logs the commands it
#   was asked, so a tool runs end to end with no agent behind it.
#
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_cli_update_check(monkeypatch):
    """No test asks PyPI: the notice at the end of a command is off."""
    monkeypatch.setenv("YUNETAS_NO_VERSION_CHECK", "1")


def shell_quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


@pytest.fixture
def fake_ycommand(tmp_path):
    """
    make(answers, default) -> (path, log): `answers` maps a command to its
    output; any other command answers `default`.
    """
    def make(answers, default="[]"):
        log = tmp_path / "ycommand.log"
        lines = [
            "#!/bin/sh",
            'for a in "$@"; do cmd="$a"; done',
            'echo "$cmd" >> %s' % shell_quote(str(log)),
            'case "$cmd" in',
        ]
        for cmd, out in answers.items():
            lines.append("    %s) echo %s;;" % (shell_quote(cmd), shell_quote(out)))
        lines.append("    *) echo %s;;" % shell_quote(default))
        lines.append("esac")
        path = tmp_path / "ycommand"
        path.write_text("\n".join(lines) + "\n")
        path.chmod(0o755)
        return path, log

    return make


def run_tool(module, args, env=None):
    """Run `python -m yunetas.agent_tools.<module> <args>`; returns CompletedProcess."""
    full_env = dict(os.environ)
    full_env["PYTHONPATH"] = str(REPO)
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "yunetas.agent_tools.%s" % module] + list(args),
        capture_output=True, text=True, stdin=subprocess.DEVNULL, env=full_env, timeout=60,
    )


def asked(log):
    """The commands the fake ycommand was asked, in order."""
    if not log.exists():
        return []
    return log.read_text().splitlines()


#
#   git repositories for the tests of pull and clone: real git, no config of
#   the machine, a bare "remote" for each repository
#
@pytest.fixture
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

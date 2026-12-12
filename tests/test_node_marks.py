#
#   test_node_marks.py
#
#   `yunetas node-marks show|set|reset`: the marks of a node.
#   allow-package-over-source is a file of root, written and removed with
#   `sudo -n` (a fake here); development-machine is a key of agent22's json
#   (a temporary file here), in any case, one key with true or none.
#
import json
import os
import types

import pytest
from typer.testing import CliRunner

import yunetas.main as m

runner = CliRunner()


def out(r):
    """The output on one line: rich wraps it at the width of the terminal."""
    return " ".join(r.output.split())


@pytest.fixture
def node(tmp_path, monkeypatch):
    allow = tmp_path / "etc" / "yuneta" / "allow-package-over-source"
    agent22 = tmp_path / "yuneta_agent22.json"
    agent22.write_text(json.dumps({
        "global": {"controlcenter.__json_config_variables__": {"__output_url__": "cc:1"}},
        "environment": {"node_owner": "x"},
    }, indent=4) + "\n")
    agent22.chmod(0o640)
    monkeypatch.setattr(m, "ALLOW_PACKAGE_OVER_SOURCE", str(allow))
    monkeypatch.setattr(m, "AGENT22_JSON", str(agent22))
    monkeypatch.setitem(m.NODE_MARKS["allow-package-over-source"], "where", str(allow))
    calls = []
    real_run = m.subprocess.run

    def run(argv, **kw):
        if argv[:2] == ["sudo", "-n"]:
            calls.append(argv)
            cmd = argv[2:]
            if cmd[0] == "mkdir":
                os.makedirs(cmd[-1], exist_ok=True)
            elif cmd[0] == "tee":
                with open(cmd[1], "w") as f:
                    f.write(kw.get("input", ""))
            elif cmd[0] == "rm":
                try:
                    os.remove(cmd[-1])
                except FileNotFoundError:
                    pass
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return real_run(argv, **kw)

    monkeypatch.setattr(m.subprocess, "run", run)
    return types.SimpleNamespace(allow=allow, agent22=agent22, calls=calls)


def marks(*args):
    return runner.invoke(m.app, ["node-marks"] + list(args))


def test_show_lists_each_mark_with_its_state(node):
    r = marks("show")
    assert r.exit_code == 0, r.output
    text = out(r)
    assert "allow-package-over-source not set" in text
    assert "development-machine not set" in text
    node.allow.parent.mkdir(parents=True)
    node.allow.write_text("")
    assert "allow-package-over-source SET" in out(marks("show"))


def test_set_and_reset_allow_package_over_source(node):
    r = marks("set", "allow-package-over-source", "-y")
    assert r.exit_code == 0, r.output
    assert node.allow.exists()
    assert "rebuild everything" in node.allow.read_text()
    assert [c[2] for c in node.calls] == ["mkdir", "tee"]
    r = marks("reset", "allow-package-over-source", "-y")
    assert r.exit_code == 0, r.output
    assert not node.allow.exists()
    assert node.calls[-1] == ["sudo", "-n", "rm", "-f", str(node.allow)]


def test_set_and_reset_development_machine(node):
    r = marks("set", "development-machine", "-y")
    assert r.exit_code == 0, r.output
    config = json.loads(node.agent22.read_text())
    assert config["global"]["Agent22.development_machine"] is True
    assert config["global"]["controlcenter.__json_config_variables__"] == {"__output_url__": "cc:1"}
    assert config["environment"] == {"node_owner": "x"}
    assert oct(node.agent22.stat().st_mode & 0o777) == "0o640"
    assert "restart-agents" in out(r)
    assert m.is_development_machine() is True
    r = marks("reset", "development-machine", "-y")
    assert r.exit_code == 0, r.output
    assert "Agent22.development_machine" not in json.loads(node.agent22.read_text())["global"]
    assert not m.is_development_machine()


def test_the_key_in_another_case_is_one_key(node):
    config = json.loads(node.agent22.read_text())
    config["global"]["agent22.Development_Machine"] = "yes"
    node.agent22.write_text(json.dumps(config))
    assert "development-machine SET" in out(marks("show"))
    r = marks("reset", "development-machine", "-y")
    assert r.exit_code == 0, r.output
    keys = [k.lower() for k in json.loads(node.agent22.read_text())["global"]]
    assert "agent22.development_machine" not in keys


def test_a_mark_already_set_changes_nothing(node):
    marks("set", "development-machine", "-y")
    before = node.agent22.read_text()
    r = marks("set", "development-machine", "-y")
    assert r.exit_code == 0
    assert "already set" in out(r)
    assert node.agent22.read_text() == before


def test_dry_run_changes_nothing(node):
    r = marks("set", "allow-package-over-source", "--dry-run")
    assert r.exit_code == 0, r.output
    assert "nothing was changed" in out(r)
    assert not node.allow.exists()
    assert node.calls == []


def test_no_answer_changes_nothing(node):
    r = runner.invoke(m.app, ["node-marks", "set", "development-machine"], input="n\n")
    assert r.exit_code == 1
    assert "Agent22.development_machine" not in node.agent22.read_text()


def test_an_unknown_mark_is_refused(node):
    r = marks("set", "fast-mode", "-y")
    assert r.exit_code == 2
    assert "is no mark" in out(r)


def test_a_sudo_that_refuses_is_said(node, monkeypatch):
    monkeypatch.setattr(m.subprocess, "run", lambda argv, **kw: types.SimpleNamespace(
        returncode=1, stdout="", stderr="sudo: a password is required"))
    r = marks("set", "allow-package-over-source", "-y")
    assert r.exit_code == 1
    assert "a password is required" in out(r)
    assert "As root: touch" in out(r)

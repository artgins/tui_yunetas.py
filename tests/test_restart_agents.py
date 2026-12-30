#
#   test_restart_agents.py
#
#   `yunetas restart-agents`: both agents, whatever the reason, the main agent
#   first, the spare only once the main one answers, never the spare when the
#   main one fails; an agent that does not run is started, and a spare that
#   does not run is started first; an agent in its systemd unit through
#   `sudo -n systemctl restart`, one run by hand with --stop and its own
#   command line; another user's agents only in their units and with sudo.
#   No agent is touched: the state and every action are fakes. The last test
#   makes a process of its own.
#
import os
import subprocess
import sys
import types

import pytest
from typer.testing import CliRunner

import yunetas.main as m

runner = CliRunner()
ME = os.geteuid()


def state(name, role, stale=True, running=True, in_unit=False, uid=ME, readable=True):
    procs = []
    if running:
        cmdline = [f"/yuneta/agent/{name}", f"--config-file=/yuneta/agent/{name}.json", "--start"]
        procs = [
            {"pid": 100, "ppid": 1, "uid": uid, "exe": "x", "stale": stale, "cmdline": cmdline},
            {"pid": 101, "ppid": 100, "uid": uid, "exe": "x", "stale": stale, "cmdline": cmdline},
        ]
    return {
        "name": name, "role": role, "procs": procs, "running": running,
        "readable": readable, "stale": running and stale, "uid": uid,
        "watcher": procs[0] if procs else None, "in_unit": in_unit,
        "cmdline": procs[0]["cmdline"] if procs else None,
    }


@pytest.fixture
def fake(monkeypatch):
    log = []
    states = {}
    answers = {"main": True}
    restart_ok = {}
    start_ok = {}

    sudo = {"ready": False, "asked": 0}

    def agent_state(name, role, as_owner=False):
        s = dict(states[name])
        if as_owner:
            s["readable"] = True
        return s

    def sudo_ready():
        sudo["asked"] += 1
        return sudo["ready"]

    monkeypatch.setattr(m, "agent_state", agent_state)
    monkeypatch.setattr(m, "sudo_ready", sudo_ready)
    monkeypatch.setattr(m, "agent_disk_version", lambda name: "7.99.0")
    monkeypatch.setattr(m, "backup_running_agent", lambda s: log.append(("backup", s["name"])) or "/bak")

    def restart_agent(s, dry_run):
        log.append(("restart", s["name"], "unit" if s["in_unit"] else "hand", dry_run))
        return restart_ok.get(s["name"], True)

    def agent_answers():
        log.append(("answers",))
        return answers["main"]

    def start_agent(s, dry_run):
        log.append(("start", s["name"], "unit" if s["has_unit"] else "hand", dry_run))
        return start_ok.get(s["name"], True)

    monkeypatch.setattr(m, "restart_agent", restart_agent)
    monkeypatch.setattr(m, "start_agent", start_agent)
    monkeypatch.setattr(m, "agent_answers", agent_answers)
    monkeypatch.setattr(m, "unit_exists", lambda name: False)
    monkeypatch.setattr(m, "agent_binary_uid", lambda name: ME)
    # After a failed restart the command looks again: by default no agent runs.
    monkeypatch.setattr(m, "agent_processes", lambda name, as_owner=False: [])
    return types.SimpleNamespace(log=log, states=states, answers=answers, sudo=sudo,
                                 restart_ok=restart_ok, start_ok=start_ok)


def run(*args):
    return runner.invoke(m.app, ["restart-agents", "-y"] + list(args))


def both(fake, main=None, spare=None):
    fake.states["yuneta_agent"] = state("yuneta_agent", "main", **(main or {}))
    fake.states["yuneta_agent22"] = state("yuneta_agent22", "spare", **(spare or {}))


def test_main_first_then_the_spare(fake):
    both(fake)
    r = run()
    assert r.exit_code == 0, r.output
    assert fake.log == [
        ("backup", "yuneta_agent"),
        ("restart", "yuneta_agent", "hand", False),
        ("answers",),
        ("backup", "yuneta_agent22"),
        ("restart", "yuneta_agent22", "hand", False),
    ]


def test_agents_on_the_binary_on_disk_are_restarted_too(fake):
    # A changed configuration is the usual reason. The binary that runs is
    # the one on disk, so there is nothing to keep.
    both(fake, main={"stale": False, "in_unit": True}, spare={"stale": False, "in_unit": True})
    r = run()
    assert r.exit_code == 0, r.output
    assert "Nothing to do" not in r.output
    assert fake.log == [
        ("restart", "yuneta_agent", "unit", False),
        ("answers",),
        ("restart", "yuneta_agent22", "unit", False),
    ]


def test_a_failed_main_leaves_the_spare_alone(fake):
    both(fake)
    fake.restart_ok["yuneta_agent"] = False
    r = run()
    assert r.exit_code == 1
    assert ("restart", "yuneta_agent22", "hand", False) not in fake.log
    assert "it is the way into this node" in r.output


def test_a_silent_main_leaves_the_spare_alone(fake):
    both(fake, main={"stale": False})
    fake.answers["main"] = False
    r = run()
    assert r.exit_code == 1
    assert fake.log == [("restart", "yuneta_agent", "hand", False), ("answers",)]
    assert "it is the way into this node" in r.output


def test_a_main_that_does_not_run_is_started_then_the_spare_restarted(fake):
    both(fake, main={"running": False}, spare={"stale": False})
    r = run()
    assert r.exit_code == 0, r.output
    assert fake.log == [
        ("start", "yuneta_agent", "hand", False),
        ("answers",),
        ("restart", "yuneta_agent22", "hand", False),
    ]


def test_a_spare_that_does_not_run_is_started_first(fake, monkeypatch):
    both(fake, spare={"running": False})
    monkeypatch.setattr(m, "unit_exists", lambda name: True)
    r = run()
    assert r.exit_code == 0, r.output
    # Started once, before the main agent goes down; not restarted after it.
    assert fake.log == [
        ("start", "yuneta_agent22", "unit", False),
        ("backup", "yuneta_agent"),
        ("restart", "yuneta_agent", "hand", False),
        ("answers",),
    ]


def test_neither_runs_both_are_started(fake):
    both(fake, main={"running": False}, spare={"running": False})
    r = run()
    assert r.exit_code == 0, r.output
    assert fake.log == [
        ("start", "yuneta_agent22", "hand", False),
        ("start", "yuneta_agent", "hand", False),
        ("answers",),
    ]


def test_a_spare_that_does_not_start_leaves_the_main_alone(fake):
    both(fake, spare={"running": False})
    fake.start_ok["yuneta_agent22"] = False
    r = run()
    assert r.exit_code == 1
    assert "--without-spare" in r.output
    assert fake.log == [("start", "yuneta_agent22", "hand", False)]


def test_without_spare_restarts_the_main_alone(fake):
    both(fake, spare={"running": False})
    fake.start_ok["yuneta_agent22"] = False
    r = run("--without-spare")
    # The main agent is restarted, but the node is still without its spare.
    assert r.exit_code == 1
    assert fake.log == [
        ("start", "yuneta_agent22", "hand", False),
        ("backup", "yuneta_agent"),
        ("restart", "yuneta_agent", "hand", False),
        ("answers",),
    ]
    assert "yuneta_agent22 did not start" in r.output


def test_a_main_that_does_not_run_is_started_although_the_spare_does_not_start(fake):
    # No agent runs: starting the main agent cannot leave the node worse.
    both(fake, main={"running": False}, spare={"running": False})
    fake.start_ok["yuneta_agent22"] = False
    r = run()
    assert r.exit_code == 1
    assert fake.log == [
        ("start", "yuneta_agent22", "hand", False),
        ("start", "yuneta_agent", "hand", False),
        ("answers",),
    ]


def test_a_failed_main_without_spare_never_calls_the_spare_a_way_in(fake):
    both(fake, spare={"running": False})
    fake.start_ok["yuneta_agent22"] = False
    fake.restart_ok["yuneta_agent"] = False
    r = run("--without-spare")
    assert r.exit_code == 1
    assert "the way into this node" not in r.output
    assert "NO agent" in r.output


def test_a_failed_main_that_still_runs_is_not_called_gone(fake, monkeypatch):
    # systemctl failed, or the agent outlived --stop: the main agent still serves.
    both(fake, spare={"running": False})
    fake.start_ok["yuneta_agent22"] = False
    fake.restart_ok["yuneta_agent"] = False
    monkeypatch.setattr(m, "agent_processes",
                        lambda name, as_owner=False: [{"pid": 100}] if name == "yuneta_agent" else [])
    r = run("--without-spare")
    assert r.exit_code == 1
    assert "NO agent" not in r.output
    assert "yuneta_agent still runs" in r.output


def test_a_failed_main_that_came_up_new_is_not_called_the_old_one(fake, monkeypatch):
    # The old pids are gone and a NEW agent runs but never answered or settled:
    # the old binary does not serve, and nothing answers on the node.
    both(fake, spare={"running": False})
    fake.start_ok["yuneta_agent22"] = False
    fake.restart_ok["yuneta_agent"] = False
    monkeypatch.setattr(m, "agent_processes",
                        lambda name, as_owner=False: [{"pid": 300}] if name == "yuneta_agent" else [])
    r = run("--without-spare")
    assert r.exit_code == 1
    assert "binary it ran before" not in r.output
    assert "does not answer" in r.output


def test_a_cmdline_that_is_not_utf8_is_read_and_kept(tmp_path):
    # It is the command line an agent run by hand is started again with.
    f = tmp_path / "cmdline"
    raw = b"/yuneta/agent/yuneta_agent\0--config-file=\xff.json\0--start\0"
    f.write_bytes(raw)
    argv = m.read_cmdline(str(f))
    assert argv[0] == "/yuneta/agent/yuneta_agent"
    assert b"\0".join(os.fsencode(a) for a in argv) + b"\0" == raw


def test_another_users_agents_are_refused(fake):
    both(fake, main={"uid": ME + 1, "readable": False})
    r = run()
    assert r.exit_code == 1
    assert "Run this command as" in r.output
    assert fake.log == []


def of_yuneta(**kw):
    return dict({"uid": ME + 1, "readable": False, "in_unit": True}, **kw)


def test_another_users_agents_in_their_units_are_restarted_with_sudo(fake):
    # A developer builds with their own user; the package runs the agents as yuneta.
    both(fake, main=of_yuneta(), spare=of_yuneta())
    fake.sudo["ready"] = True
    r = run()
    assert r.exit_code == 0, r.output
    assert fake.sudo["asked"] == 1
    assert "STALE" in r.output and "cannot tell" not in r.output
    assert fake.log == [
        ("backup", "yuneta_agent"),
        ("restart", "yuneta_agent", "unit", False),
        ("answers",),
        ("backup", "yuneta_agent22"),
        ("restart", "yuneta_agent22", "unit", False),
    ]


def test_another_users_agents_in_their_units_need_sudo(fake):
    both(fake, main=of_yuneta(), spare=of_yuneta())
    r = run()
    assert r.exit_code == 1
    assert "can use sudo" in " ".join(r.output.split())
    assert fake.log == []


def test_one_agent_of_another_user_by_hand_refuses_both(fake):
    both(fake, main=of_yuneta(), spare=of_yuneta(in_unit=False))
    fake.sudo["ready"] = True
    r = run()
    assert r.exit_code == 1
    assert "Run this command as" in r.output
    assert fake.log == []


def test_root_does_not_restart_the_agents_of_yuneta(fake, monkeypatch):
    # The copy of the old binary would belong to root in a directory of yuneta.
    both(fake, main=of_yuneta(readable=True), spare=of_yuneta(readable=True))
    monkeypatch.setattr(m.os, "geteuid", lambda: 0)
    r = run()
    assert r.exit_code == 1
    assert "Run this command as" in r.output
    assert fake.sudo["asked"] == 0
    assert fake.log == []


def sudo_that(monkeypatch, refuses, ready=True):
    """`refuses`: what each run of the command writes in stderr, "" when it goes well."""
    seen = {"runs": 0, "asked": 0}

    def fake_run(cmd, **kw):
        err = refuses[seen["runs"]]
        seen["runs"] += 1
        return types.SimpleNamespace(returncode=1 if err else 0, stdout="", stderr=err)

    def sudo_ready():
        seen["asked"] += 1
        return ready

    monkeypatch.setattr(m.subprocess, "run", fake_run)
    monkeypatch.setattr(m, "sudo_ready", sudo_ready)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old_pids: True)
    return seen


BOTH_WAYS = [
    lambda: m.restart_agent(state("yuneta_agent", "main", in_unit=True), False),
    lambda: m.start_agent({"name": "yuneta_agent22", "has_unit": True}, False),
]


@pytest.mark.parametrize("act", BOTH_WAYS)
def test_no_password_when_sudo_allows_the_unit(monkeypatch, act):
    # A site that limits the sudo of yuneta to its units: yuneta has no password.
    seen = sudo_that(monkeypatch, [""])
    assert act()
    assert seen == {"runs": 1, "asked": 0}


@pytest.mark.parametrize("act", BOTH_WAYS)
@pytest.mark.parametrize("words", [
    "sudo: a password is required\n",
    "sudo: interactive authentication is required\n",      # sudo-rs
    "sudo: unable to resolve host node-a: Name or service not known\nsudo: a password is required\n",
])
def test_the_password_is_asked_when_sudo_wants_it(monkeypatch, act, words):
    seen = sudo_that(monkeypatch, [words, ""])
    assert act()
    assert seen == {"runs": 2, "asked": 1}


@pytest.mark.parametrize("act", BOTH_WAYS)
def test_no_password_no_second_run(monkeypatch, capsys, act):
    seen = sudo_that(monkeypatch, ["sudo: a password is required\n"], ready=False)
    assert not act()
    assert seen == {"runs": 1, "asked": 1}
    assert "a password is required" in capsys.readouterr().out


@pytest.mark.parametrize("act", BOTH_WAYS)
@pytest.mark.parametrize("words", [
    "Job for yuneta_agent.service failed\n",
    "sudo: unable to resolve host node-a: Name or service not known\nJob for yuneta_agent.service failed\n",
    "Sorry, user yuneta is not allowed to execute '/usr/bin/systemctl' as root on node-a.\n",
    "sudo: I'm sorry yuneta. I'm afraid I can't do that\n",     # sudo-rs
])
def test_any_other_failure_asks_for_no_password(monkeypatch, act, words):
    seen = sudo_that(monkeypatch, [words])
    assert not act()
    assert seen == {"runs": 1, "asked": 0}


def test_own_agents_in_their_units_are_not_asked_about_before(fake):
    both(fake, main={"in_unit": True}, spare={"in_unit": True})
    r = run()
    assert r.exit_code == 0, r.output
    assert fake.sudo["asked"] == 0


def test_a_copy_that_the_group_cannot_write_says_how(tmp_path, monkeypatch, capsys):
    backups = tmp_path / "backups"
    backups.mkdir(mode=0o555)
    monkeypatch.setattr(m, "AGENT_BACKUP_DIR", str(backups))
    monkeypatch.setattr(m, "is_development_machine", lambda: False)
    if os.geteuid() == 0:
        pytest.skip("root writes anywhere")
    assert not m.backup_running_agent({"name": "yuneta_agent", "uid": os.getuid(),
                                       "watcher": {"pid": os.getpid()}})
    assert "sudo chmod g+ws" in " ".join(capsys.readouterr().out.split())


def test_agents_run_by_hand_need_no_sudo(fake):
    both(fake)
    r = run()
    assert r.exit_code == 0, r.output
    assert fake.sudo["asked"] == 0


def test_a_started_agent_of_another_user_is_seen_to_run(monkeypatch):
    # Up to 1.8.1 its exe could not be read, so a start that went well was
    # said to be a failure, one minute later.
    seen = []

    def agent_processes(name, as_owner=False):
        seen.append(as_owner)
        return [{"pid": 7, "exe": "/yuneta/agent/x" if as_owner else None, "stale": False}]

    monkeypatch.setattr(m, "agent_processes", agent_processes)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    assert m.wait_agent_up("yuneta_agent", [])
    assert seen[0] is True


def test_the_running_binary_of_another_user_is_kept_through_sudo(tmp_path, monkeypatch):
    calls = []
    real_run = m.subprocess.run

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return real_run(["printf", "the old agent"], **kw)

    monkeypatch.setattr(m, "is_development_machine", lambda: False)
    monkeypatch.setattr(m, "AGENT_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(m.os, "access", lambda path, mode: False)
    monkeypatch.setattr(m.subprocess, "run", fake_run)
    assert m.backup_running_agent(state("yuneta_agent", "main", uid=1234))
    assert calls == [["sudo", "-n", "-u", "#1234", "cat", "/proc/100/exe"]]
    kept = tmp_path / "backups" / "yuneta_agent"
    assert kept.read_text() == "the old agent"
    assert (tmp_path / "backups").stat().st_mode & 0o7777 == 0o2775


def test_a_start_by_hand_as_root_is_refused(fake, monkeypatch):
    both(fake, main={"running": False}, spare={"running": False})
    monkeypatch.setattr(m.os, "geteuid", lambda: 0)
    r = run()
    assert r.exit_code == 1
    assert "as root" in r.output
    assert fake.log == []


def test_a_start_by_hand_as_another_user_is_refused(fake, monkeypatch):
    both(fake, spare={"running": False})
    monkeypatch.setattr(m, "agent_binary_uid", lambda name: ME + 1)
    r = run()
    assert r.exit_code == 1
    assert "Run this command as" in r.output
    assert fake.log == []


def test_a_start_in_the_unit_as_root_is_not_refused(fake, monkeypatch):
    # The unit runs it as its own user.
    both(fake, main={"running": False}, spare={"running": False})
    monkeypatch.setattr(m, "unit_exists", lambda name: True)
    monkeypatch.setattr(m.os, "geteuid", lambda: 0)
    r = run()
    assert r.exit_code == 0, r.output
    assert [e[:3] for e in fake.log if e[0] == "start"] == [
        ("start", "yuneta_agent22", "unit"),
        ("start", "yuneta_agent", "unit"),
    ]


def test_the_question_names_the_plan(fake):
    both(fake, spare={"running": False})
    r = runner.invoke(m.app, ["restart-agents"], input="n\n")
    assert r.exit_code == 1
    assert "Start yuneta_agent22, then restart yuneta_agent?" in r.output
    assert fake.log == []


def test_dry_run_runs_nothing(fake):
    both(fake)
    r = runner.invoke(m.app, ["restart-agents", "-n"])
    assert r.exit_code == 0, r.output
    assert fake.log and all(entry[0] == "restart" and entry[3] is True for entry in fake.log)
    assert "dry-run" in r.output


def test_dry_run_with_a_spare_that_does_not_run_runs_nothing(fake):
    both(fake, spare={"running": False})
    r = runner.invoke(m.app, ["restart-agents", "-n"])
    assert r.exit_code == 0, r.output
    assert [e[:2] for e in fake.log] == [("start", "yuneta_agent22"), ("restart", "yuneta_agent")]
    assert all(entry[3] is True for entry in fake.log)


#
#   The two ways restart_agent() restarts, with subprocess faked
#
def test_restart_in_the_unit_uses_systemctl(monkeypatch):
    calls = []
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k: calls.append(cmd) or
                        m.subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: True)
    assert m.restart_agent(state("yuneta_agent", "main", in_unit=True), False)
    assert calls == [["sudo", "-n", "systemctl", "restart", "yuneta_agent"]]


def test_restart_by_hand_stops_then_starts_its_own_command_line(monkeypatch):
    calls = []
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k: calls.append(cmd) or
                        m.subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(m, "wait_agent_gone", lambda name, old: True)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: True)
    assert m.restart_agent(state("yuneta_agent22", "spare"), False)
    assert calls == [
        ["/yuneta/agent/yuneta_agent22", "--config-file=/yuneta/agent/yuneta_agent22.json", "--stop"],
        ["/yuneta/agent/yuneta_agent22", "--config-file=/yuneta/agent/yuneta_agent22.json", "--start"],
    ]


def test_restart_by_hand_does_not_start_while_the_old_one_runs(monkeypatch):
    calls = []
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k: calls.append(cmd) or
                        m.subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(m, "wait_agent_gone", lambda name, old: False)
    assert not m.restart_agent(state("yuneta_agent22", "spare"), False)
    assert len(calls) == 1 and calls[0][-1] == "--stop"


def test_a_restart_in_the_unit_that_does_not_end_is_said(monkeypatch, capsys):
    def slow(cmd, **k):
        raise m.subprocess.TimeoutExpired(cmd, k["timeout"])
    monkeypatch.setattr(m.subprocess, "run", slow)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: pytest.fail("no wait"))
    assert not m.restart_agent(state("yuneta_agent", "main", in_unit=True), False)
    out = " ".join(capsys.readouterr().out.split())
    assert "timed out" in out
    assert "sudo systemctl restart yuneta_agent" in out


def test_a_restart_without_sudo_is_said(monkeypatch, capsys):
    def missing(cmd, **k):
        raise FileNotFoundError(2, "No such file or directory", cmd[0])
    monkeypatch.setattr(m.subprocess, "run", missing)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: pytest.fail("no wait"))
    assert not m.restart_agent(state("yuneta_agent", "main", in_unit=True), False)
    assert "No such file or directory" in capsys.readouterr().out


def test_a_restart_by_hand_whose_stop_cannot_run_is_said(monkeypatch, capsys):
    calls = []

    def missing(cmd, **k):
        calls.append(cmd)
        raise PermissionError(13, "Permission denied", cmd[0])
    monkeypatch.setattr(m.subprocess, "run", missing)
    monkeypatch.setattr(m, "wait_agent_gone", lambda name, old: pytest.fail("no wait"))
    assert not m.restart_agent(state("yuneta_agent22", "spare"), False)
    assert len(calls) == 1
    assert "cannot stop yuneta_agent22" in capsys.readouterr().out


def test_a_stop_that_does_not_end_is_followed_by_the_start_when_the_agent_is_gone(monkeypatch):
    calls = []

    def run_stop_hangs(cmd, **k):
        calls.append(cmd[-1])
        if cmd[-1] == "--stop":
            raise m.subprocess.TimeoutExpired(cmd, k["timeout"])
        return m.subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(m.subprocess, "run", run_stop_hangs)
    monkeypatch.setattr(m, "wait_agent_gone", lambda name, old: True)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: True)
    assert m.restart_agent(state("yuneta_agent22", "spare"), False)
    assert calls == ["--stop", "--start"]


def test_a_restart_by_hand_whose_start_cannot_run_is_said(monkeypatch, capsys):
    def run_start_fails(cmd, **k):
        if cmd[-1] == "--start":
            raise OSError(8, "Exec format error", cmd[0])
        return m.subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(m.subprocess, "run", run_start_fails)
    monkeypatch.setattr(m, "wait_agent_gone", lambda name, old: True)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: pytest.fail("no wait"))
    assert not m.restart_agent(state("yuneta_agent22", "spare"), False)
    out = " ".join(capsys.readouterr().out.split())
    assert "cannot start yuneta_agent22" in out
    assert "Start it by hand: /yuneta/agent/yuneta_agent22" in out


def test_agent_watcher_is_the_process_whose_parent_is_not_one_of_them():
    procs = state("yuneta_agent", "main")["procs"]
    assert m.agent_watcher(list(reversed(procs)))["pid"] == 100


def test_config_file_from_the_command_line():
    assert m.agent_config_file("a", ["/x", "--config-file", "/c.json", "--start"]) == "/c.json"
    assert m.agent_config_file("a", ["/x", "--config-file=/d.json"]) == "/d.json"
    assert m.agent_config_file("a", None) == "/yuneta/agent/a.json"


def test_restart_by_hand_does_not_hand_the_credentials_to_the_agent(monkeypatch):
    calls = []
    monkeypatch.setenv("YUNETA_OAUTH_PASSW", "p")
    monkeypatch.setenv("YUNETA_OAUTH_CLIENT_SECRET", "s")
    monkeypatch.setenv("YUNETA_OAUTH_JWT", "j")
    monkeypatch.setenv("KEEP_ME", "k")
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k: calls.append((cmd, k.get("env"))) or
                        m.subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(m, "wait_agent_gone", lambda name, old: True)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: True)
    assert m.restart_agent(state("yuneta_agent", "main"), False)
    assert len(calls) == 2
    for cmd, env in calls:
        assert env is not None, cmd
        assert "YUNETA_OAUTH_PASSW" not in env
        assert "YUNETA_OAUTH_CLIENT_SECRET" not in env
        assert "YUNETA_OAUTH_JWT" not in env
        assert env.get("KEEP_ME") == "k"


#
#   The two ways start_agent() starts, with subprocess faked
#
def stopped(name, has_unit):
    s = state(name, "main", running=False)
    s["has_unit"] = has_unit
    return s


def test_start_in_the_unit_uses_systemctl(monkeypatch):
    calls = []
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k: calls.append(cmd) or
                        m.subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: True)
    assert m.start_agent(stopped("yuneta_agent", True), False)
    assert calls == [["sudo", "-n", "systemctl", "start", "yuneta_agent"]]


def test_a_failed_systemctl_start_is_said(monkeypatch, capsys):
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k:
                        m.subprocess.CompletedProcess(cmd, 1, "", "sudo: a password is required"))
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: pytest.fail("no wait"))
    assert not m.start_agent(stopped("yuneta_agent22", True), False)
    out = capsys.readouterr().out
    assert "a password is required" in out
    assert "sudo systemctl start yuneta_agent22" in out


def test_start_by_hand_with_its_default_configuration_and_no_credentials(monkeypatch):
    calls = []
    monkeypatch.setenv("YUNETA_OAUTH_PASSW", "p")
    monkeypatch.setenv("KEEP_ME", "k")
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k: calls.append((cmd, k)) or
                        m.subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: True)
    assert m.start_agent(stopped("yuneta_agent22", False), False)
    assert len(calls) == 1
    cmd, k = calls[0]
    assert cmd == ["/yuneta/agent/yuneta_agent22",
                   "--config-file=/yuneta/agent/yuneta_agent22.json", "--start"]
    assert k["start_new_session"] is True
    assert "YUNETA_OAUTH_PASSW" not in k["env"]
    assert k["env"].get("KEEP_ME") == "k"


def test_a_start_by_hand_of_a_missing_binary_is_said(monkeypatch, capsys):
    def fail(cmd, **k):
        raise FileNotFoundError(2, "No such file or directory", cmd[0])
    monkeypatch.setattr(m.subprocess, "run", fail)
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: pytest.fail("no wait"))
    assert not m.start_agent(stopped("yuneta_agent22", False), False)
    assert "cannot start yuneta_agent22" in capsys.readouterr().out


def test_an_agent_that_does_not_stay_up_is_a_failed_start(monkeypatch):
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k:
                        m.subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(m, "wait_agent_up", lambda name, old: False)
    assert not m.start_agent(stopped("yuneta_agent", True), False)


def test_dry_run_start_runs_nothing(monkeypatch):
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k: pytest.fail("ran"))
    assert m.start_agent(stopped("yuneta_agent", True), True)
    assert m.start_agent(stopped("yuneta_agent", False), True)


#
#   unit_exists(): a native unit, not one made from the SysV script
#
@pytest.mark.parametrize("stdout, expected", [
    ("LoadState=loaded\nSourcePath=\n", True),
    ("LoadState=not-found\nSourcePath=\n", False),
    ("LoadState=loaded\nSourcePath=/etc/init.d/yuneta_agent\n", False),
    ("", False),
])
def test_unit_exists(monkeypatch, stdout, expected):
    monkeypatch.setattr(m.shutil, "which", lambda name: "/usr/bin/systemctl")
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **k:
                        m.subprocess.CompletedProcess(cmd, 0, stdout, ""))
    assert m.unit_exists("yuneta_agent") is expected


def test_no_systemctl_no_unit(monkeypatch):
    monkeypatch.setattr(m.shutil, "which", lambda name: None)
    assert m.unit_exists("yuneta_agent") is False


#
#   backup_running_agent(): ONE copy per agent in /yuneta/agent/backups/,
#   named as its role and replaced at each restart; none on a development
#   machine (the mark of agent22's json). The binary copied is the one of a
#   real process: this test's own.
#
@pytest.fixture
def agent_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "AGENT_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(m, "AGENT22_JSON", str(tmp_path / "yuneta_agent22.json"))
    return tmp_path


def write_agent22_json(agent_dir, global_section):
    (agent_dir / "yuneta_agent22.json").write_text(
        m.json.dumps({"global": global_section}), encoding="utf-8")


def running_state(name):
    return {"name": name, "watcher": {"pid": os.getpid()}}


def test_backup_one_copy_replaced(agent_dir):
    write_agent22_json(agent_dir, {"authz.master": False})
    assert m.backup_running_agent(running_state("yuneta_agent")) is True
    copy = agent_dir / "backups" / "yuneta_agent"
    assert copy.is_file() and os.access(copy, os.X_OK)
    copy.write_bytes(b"older")
    assert m.backup_running_agent(running_state("yuneta_agent")) is True
    assert copy.read_bytes() != b"older"
    assert sorted(p.name for p in (agent_dir / "backups").iterdir()) == ["yuneta_agent"]


@pytest.mark.parametrize("key, value", [
    ("Agent22.development_machine", True),
    ("agent22.development_machine", True),
    ("Agent22.development_machine", 1),
    ("Agent22.development_machine", "yes"),
])
def test_development_machine_keeps_no_copy(agent_dir, key, value):
    write_agent22_json(agent_dir, {key: value})
    assert m.is_development_machine() is True
    assert m.backup_running_agent(running_state("yuneta_agent22")) is True
    assert not (agent_dir / "backups").exists()


@pytest.mark.parametrize("content", [
    None,                                                   # no json
    "{not json",                                            # unreadable
    '{"global": {"Agent22.development_machine": false}}',
    '{"global": {"Agent22.development_machine": "no"}}',
    '{"global": []}',
])
def test_no_mark_keeps_the_copy(agent_dir, content):
    if content is not None:
        (agent_dir / "yuneta_agent22.json").write_text(content, encoding="utf-8")
    assert m.is_development_machine() is False
    assert m.backup_running_agent(running_state("yuneta_agent")) is True
    assert (agent_dir / "backups" / "yuneta_agent").is_file()


def test_backup_that_cannot_be_made(agent_dir):
    write_agent22_json(agent_dir, {})
    (agent_dir / "backups").write_text("a file where the directory goes")
    assert m.backup_running_agent(running_state("yuneta_agent")) is False


def test_a_process_that_ended_is_not_an_agent(tmp_path):
    # In a container with no init the old agent stays as a zombie, with its name.
    exe = tmp_path / "ended_agent"
    exe.symlink_to(os.path.realpath(sys.executable))
    child = subprocess.Popen([str(exe), "-S", "-c", "print(1, flush=True); input()"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert child.stdout.readline() == b"1\n"
        assert [p["pid"] for p in m.agent_processes("ended_agent")] == [child.pid]
        child.kill()
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        assert os.path.exists(f"/proc/{child.pid}")
        assert m.agent_processes("ended_agent") == []
    finally:
        child.kill()
        child.communicate()

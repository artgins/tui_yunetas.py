#
#   test_node_tunnel_argv.py
#
#   The ssh of the tunnel to a node (`register-node --ssh`, `--tunnel`):
#     - the target is never an option of ssh: it is checked (at
#       register-node and at use, the registry can be edited by hand) and
#       goes after `--`;
#     - the forward names 127.0.0.1 as its bind address, so GatewayPorts of
#       the operator's ssh_config cannot open it to the network.
#
#   No ssh runs here: subprocess.Popen of the CLI is replaced.
#
import pytest
from typer.testing import CliRunner

import yunetas.main as m

runner = CliRunner()

BAD_TARGETS = [
    "-oProxyCommand=touch /tmp/owned",
    "-F/tmp/evil_config",
    "-lroot",
    "yuneta@-oProxyCommand=x",
    "yuneta@node.invalid uptime",
    "node\tname",
    "node\nname",
    "node\x07",
    "@node",
    "yuneta@",
]


class FakeSsh:
    """What Popen was asked; a child that is alive and stops when told."""

    def __init__(self, argv):
        self.argv = argv

    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


@pytest.fixture
def ssh_runs(monkeypatch):
    runs = []

    def popen(argv, *args, **kwargs):
        runs.append(list(argv))
        return FakeSsh(argv)

    monkeypatch.setattr(m.subprocess, "Popen", popen)
    monkeypatch.setattr(m.NodeConnection, "_wait_for_port", lambda self, port, timeout=20.0: True)
    return runs


@pytest.fixture
def registry(tmp_path, monkeypatch):
    path = tmp_path / "nodes.json"
    monkeypatch.setattr(m, "YUNETA_USER_DIR", str(tmp_path))
    monkeypatch.setattr(m, "NODES_REGISTRY_PATH", str(path))
    return path


def test_argv_binds_loopback_and_ends_the_options(ssh_runs):
    node = {"name": "edge", "ssh": "yuneta@node.invalid", "agent_port": 1977}
    with m.NodeConnection(node) as conn:
        local_port = int(conn.url.rsplit(":", 1)[1])
        assert conn.url == "ws://127.0.0.1:%d" % local_port
    assert ssh_runs == [[
        "ssh", "-N",
        "-o", "ConnectTimeout=20",
        "-o", "ExitOnForwardFailure=yes",
        "-L", "127.0.0.1:%d:127.0.0.1:1977" % local_port,
        "--", "yuneta@node.invalid",
    ]]


def test_argv_default_agent_port(ssh_runs):
    with m.NodeConnection({"name": "edge", "ssh": "node.invalid"}):
        pass
    argv = ssh_runs[0]
    assert argv[argv.index("-L") + 1].endswith(":127.0.0.1:1991")
    assert argv[argv.index("-L") + 1].startswith("127.0.0.1:")
    assert argv[-2:] == ["--", "node.invalid"]


@pytest.mark.parametrize("target", BAD_TARGETS)
def test_a_bad_target_of_the_registry_runs_no_ssh(ssh_runs, target, capsys):
    conn = m.NodeConnection({"name": "edge", "ssh": target})
    try:
        with pytest.raises(m.typer.Exit) as e:
            conn.__enter__()
    finally:
        conn.__exit__(None, None, None)
    assert e.value.exit_code == 1
    assert ssh_runs == []
    assert "Error" in capsys.readouterr().out


@pytest.mark.parametrize("port", [0, 65536, -1, "x", "22 -oProxyCommand=id"])
def test_a_bad_agent_port_of_the_registry_runs_no_ssh(ssh_runs, port):
    conn = m.NodeConnection({"name": "edge", "ssh": "yuneta@node.invalid", "agent_port": port})
    try:
        with pytest.raises(m.typer.Exit) as e:
            conn.__enter__()
    finally:
        conn.__exit__(None, None, None)
    assert e.value.exit_code == 1
    assert ssh_runs == []


@pytest.mark.parametrize("target", BAD_TARGETS)
def test_register_node_refuses_a_bad_target(registry, target):
    r = runner.invoke(m.app, ["register-node", "edge", "--ssh=" + target])
    assert r.exit_code == 1
    assert "Error" in r.output
    assert not registry.exists()


def test_register_node_refuses_a_bad_agent_port(registry):
    r = runner.invoke(m.app, ["register-node", "edge", "--ssh", "yuneta@host", "--agent-port", "70000"])
    assert r.exit_code == 1
    assert not registry.exists()


@pytest.mark.parametrize("target", ["host", "yuneta@host", "me@10.0.0.7", "prod-alias", "u@[fe80::1%eth0]"])
def test_a_good_target_is_accepted(registry, ssh_runs, target):
    r = runner.invoke(m.app, ["register-node", "edge", "--ssh", target, "--agent-port", "1977"])
    assert r.exit_code == 0, r.output
    node = m.find_registered_node("edge")
    assert node["ssh"] == target and node["agent_port"] == 1977
    with m.NodeConnection(node):
        pass
    assert ssh_runs[0][-2:] == ["--", target]

#
#   test_node_tunnel_real_ssh.py
#
#   The tunnel to a node with a real OpenSSH at its two ends: an sshd of this
#   test, on a free port of the loopback and with keys of its own, and the ssh
#   that the CLI runs. test_node_tunnel_argv.py tests the argv with no ssh.
#
#   `ssh` of the PATH is the real one with the configuration of the test
#   (-F): nothing of ~/.ssh is read or written. That configuration says
#   `GatewayPorts yes`, and the port must stay on the loopback.
#
#   Skipped where there is no sshd, or where it does not start for this user.
#
import getpass
import os
import shutil
import socket
import subprocess
import threading
import time

import pytest

import yunetas.main as m

SSHD = shutil.which("sshd") or next(
    (p for p in ("/usr/sbin/sshd", "/usr/local/sbin/sshd") if os.path.exists(p)), None
)
SSH = shutil.which("ssh")

pytestmark = pytest.mark.skipif(
    not SSHD or not SSH or not shutil.which("ssh-keygen"), reason="no OpenSSH server here"
)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def is_open(port, address="127.0.0.1"):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((address, port)) == 0


def new_key(path):
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)], check=True)
    return path


@pytest.fixture
def agent():
    """What listens on the loopback of the node: it answers in capitals."""
    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                data = conn.recv(1000)
                if data:
                    conn.sendall(data.upper())

    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()[1]
    server.close()


@pytest.fixture
def node(tmp_path, monkeypatch, agent):
    """A node registered with --ssh, and the sshd that it has."""
    port = free_port()
    host_key = new_key(tmp_path / "host_key")
    user_key = new_key(tmp_path / "user_key")
    shutil.copy(f"{user_key}.pub", tmp_path / "authorized_keys")
    (tmp_path / "sshd_config").write_text(
        f"Port {port}\nListenAddress 127.0.0.1\nHostKey {host_key}\nPidFile none\nUsePAM no\n"
        f"AuthorizedKeysFile {tmp_path}/authorized_keys\nStrictModes no\nPasswordAuthentication no\n"
    )
    (tmp_path / "ssh_config").write_text(
        f"Host node-of-the-test\n    HostName 127.0.0.1\n    Port {port}\n    User {getpass.getuser()}\n"
        f"    IdentityFile {user_key}\n    IdentitiesOnly yes\n    IdentityAgent none\n    BatchMode yes\n"
        f"    UserKnownHostsFile {tmp_path}/known_hosts\n    StrictHostKeyChecking accept-new\n"
        f"    GatewayPorts yes\n"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").write_text(f'#!/bin/sh\nexec {SSH} -F {tmp_path}/ssh_config "$@"\n')
    (bin_dir / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")

    log = open(tmp_path / "sshd.log", "w")
    sshd = subprocess.Popen([SSHD, "-D", "-e", "-f", str(tmp_path / "sshd_config")], stderr=log)
    for _ in range(50):
        if sshd.poll() is not None or is_open(port):
            break
        time.sleep(0.1)
    if sshd.poll() is not None:
        log.close()
        pytest.skip("sshd does not start for this user: " + (tmp_path / "sshd.log").read_text()[-200:])
    yield {"name": "edge", "ssh": "node-of-the-test", "agent_port": agent}
    sshd.terminate()
    sshd.wait(timeout=5)
    log.close()


def addresses_of_this_machine():
    """The ones that are not of the loopback, of the interface that goes out."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))     # it sends nothing
        except OSError:
            return []
        address = s.getsockname()[0]
    return [] if address.startswith("127.") else [address]


def test_the_tunnel_reaches_the_agent_and_ends_with_the_command(node):
    with m.NodeConnection(node) as conn:
        ssh = conn.proc
        local_port = int(conn.url.rsplit(":", 1)[1])
        for text in (b"list-yunos", b"again"):
            with socket.create_connection(("127.0.0.1", local_port), timeout=5) as s:
                s.sendall(text)
                assert s.recv(1000) == text.upper()
        for address in addresses_of_this_machine():
            assert not is_open(local_port, address)
    assert ssh.poll() is not None
    assert not is_open(local_port)


def test_a_command_that_fails_leaves_no_tunnel(node):
    with pytest.raises(RuntimeError):
        with m.NodeConnection(node) as conn:
            ssh = conn.proc
            raise RuntimeError("the command failed")
    assert ssh.poll() is not None


def test_a_key_that_the_node_refuses_is_said(node, tmp_path, capfd):
    (tmp_path / "authorized_keys").write_text("")
    started = time.monotonic()
    with pytest.raises(m.typer.Exit) as e:
        m.NodeConnection(node).__enter__()
    assert e.value.exit_code == 1
    assert time.monotonic() - started < 10      # not the 20 seconds of a tunnel that hangs
    out, err = capfd.readouterr()
    assert "did not come up" in out
    assert "Permission denied" in err           # of ssh itself

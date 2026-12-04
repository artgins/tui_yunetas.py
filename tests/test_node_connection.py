#
#   test_node_connection.py
#
#   Where the credentials of a registered node go:
#     - never on a command line as a password or a client secret (any local
#       user reads them in `ps`): the tools inherit them in the environment;
#     - the ycommand calls of the CLI log in ONCE and carry the jwt alone,
#       because ycommand runs its own password grant whenever it is given an
#       issuer and a user id, and it knows no --client-secret.
#
import os

import pytest

import yunetas.main as m
from yunetas.agent_tools import common

NODE = {
    "name": "prod",
    "url": "wss://node.invalid:1993",
    "issuer": "https://idp.invalid/realms/r",
    "client_id": "node.invalid",
    "user_id": "me@invalid",
    "ssl_trusted_certificate": "/ca.pem",
    "ssl_server_name": "agent",
}
TLS = ["--ssl-trusted-certificate", "/ca.pem", "--ssl-server-name", "agent"]


@pytest.fixture
def env(monkeypatch):
    for name in (m.ENV_OAUTH_PASSW, m.ENV_OAUTH_CLIENT_SECRET, m.ENV_OAUTH_JWT,
            common.ENV_YCOMMAND_JWT):
        monkeypatch.delenv(name, raising=False)
    # a ycommand that knows no --jwt-env (an SDK up to 7.33.0), unless a test says otherwise
    monkeypatch.setattr(common, "ycommand_takes_jwt_env", lambda ycommand: False)
    return monkeypatch


def connection(node=NODE):
    conn = m.NodeConnection(dict(node))
    conn.url = node["url"]
    return conn


def test_tool_args_carry_no_secret(env):
    env.setenv(m.ENV_OAUTH_PASSW, "the-password")
    env.setenv(m.ENV_OAUTH_CLIENT_SECRET, "the-secret")
    args = connection().args()
    assert "the-password" not in args
    assert "the-secret" not in args
    assert "-X" not in args and "--client-secret" not in args
    assert args[:2] == ["-u", NODE["url"]]
    assert ["-x", "me@invalid"] == args[args.index("-x"):args.index("-x") + 2]


def test_tool_args_carry_no_jwt(env):
    # the tool inherits $YUNETA_OAUTH_JWT, the default of its --jwt (up to 1.1.1: `-j <jwt>`)
    env.setenv(m.ENV_OAUTH_JWT, "a.b.c")
    args = connection().args()
    assert "a.b.c" not in args and "-j" not in args


def test_ycommand_args_give_the_jwt_in_the_environment(env):
    # a ycommand that takes --jwt-env: the jwt is not an argument (`ps` shows the arguments)
    env.setenv(m.ENV_OAUTH_JWT, "a.b.c")
    env.setattr(common, "ycommand_takes_jwt_env", lambda ycommand: True)
    args = connection().ycommand_args()
    assert args == ["-u", NODE["url"], "--jwt-env", common.ENV_YCOMMAND_JWT] + TLS
    assert "a.b.c" not in args
    assert os.environ[common.ENV_YCOMMAND_JWT] == "a.b.c"


def test_ycmd_base_of_the_tools(env):
    assert common.ycmd_base("ycommand", "wss://n:1993", "a.b.c")[:5] == \
        ["ycommand", "-u", "wss://n:1993", "-j", "a.b.c"]
    env.setattr(common, "ycommand_takes_jwt_env", lambda ycommand: True)
    cmd = common.ycmd_base("ycommand", "wss://n:1993", "x.y.z")
    assert cmd[:5] == ["ycommand", "-u", "wss://n:1993", "--jwt-env", common.ENV_YCOMMAND_JWT]
    assert "x.y.z" not in cmd and os.environ[common.ENV_YCOMMAND_JWT] == "x.y.z"
    assert common.ycmd_base("ycommand", None, None)[:1] == ["ycommand"]


def test_the_jwt_of_the_ycommand_calls_reaches_no_agent_nor_tool(env):
    env.setenv(common.ENV_YCOMMAND_JWT, "a.b.c")
    assert common.ENV_YCOMMAND_JWT not in m.agent_env()
    seen = {}

    def fake_run(cmd, cwd=None, env=None):
        seen["env"] = env

        class Result:
            returncode = 0
        return Result()

    env.setattr(m.subprocess, "run", fake_run)
    assert m.run_agent_tool("sync_configs.py", []) == 0
    assert common.ENV_YCOMMAND_JWT not in seen["env"]


def test_ycommand_takes_jwt_env_reads_the_help_once(monkeypatch):
    calls = []

    class Result:
        stdout = "  -j, --jwt=JWT\n      --jwt-env=VARIABLE   Name of the environment variable\n"

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return Result()

    monkeypatch.setattr(common.subprocess, "run", fake_run)
    monkeypatch.setattr(common, "_TAKES_JWT_ENV", {})
    assert common.ycommand_takes_jwt_env("/x/ycommand") is True
    assert common.ycommand_takes_jwt_env("/x/ycommand") is True
    assert calls == [["/x/ycommand", "--help"]]
    Result.stdout = "  -j, --jwt=JWT\n"
    assert common.ycommand_takes_jwt_env("/y/ycommand") is False
    assert common.ycommand_takes_jwt_env(None) is False


def test_ycommand_args_log_in_once(env):
    env.setenv(m.ENV_OAUTH_PASSW, "the-password")
    env.setenv(m.ENV_OAUTH_CLIENT_SECRET, "the-secret")
    logins = []

    def fake_obtain_jwt(args):
        logins.append(args)
        return "x.y.z"

    env.setattr(m, "obtain_jwt", fake_obtain_jwt)
    conn = connection()
    first = conn.ycommand_args()
    second = conn.ycommand_args()
    assert first == second == ["-u", NODE["url"], "-j", "x.y.z"] + TLS
    assert len(logins) == 1
    assert logins[0].user_passw == "the-password"
    assert logins[0].client_secret == "the-secret"
    assert logins[0].issuer == NODE["issuer"]
    assert logins[0].client_id == NODE["client_id"]


def test_ycommand_args_use_a_given_jwt_without_the_identity(env):
    env.setenv(m.ENV_OAUTH_JWT, "a.b.c")
    env.setattr(m, "obtain_jwt", lambda args: pytest.fail("no login with a jwt given"))
    args = connection().ycommand_args()
    assert args == ["-u", NODE["url"], "-j", "a.b.c"] + TLS
    assert "-I" not in args and "-x" not in args


def test_ycommand_args_without_a_credential(env):
    env.setattr(m, "obtain_jwt", lambda args: pytest.fail("nothing to log in with"))
    args = connection().ycommand_args()
    assert "-j" not in args and "-X" not in args
    assert args[:2] == ["-u", NODE["url"]]


def test_ws_url_needs_no_oauth(env):
    env.setenv(m.ENV_OAUTH_PASSW, "the-password")
    env.setattr(m, "obtain_jwt", lambda args: pytest.fail("a ws:// agent needs no login"))
    conn = connection(dict(NODE, url="ws://127.0.0.1:41000"))
    assert conn.args() == ["-u", "ws://127.0.0.1:41000"]
    assert conn.ycommand_args() == ["-u", "ws://127.0.0.1:41000"]


def test_ycmd_conn_flags_follow_the_connection(env):
    env.setenv(m.ENV_OAUTH_JWT, "a.b.c")
    env.setattr(m, "AGENT_CONN", None)
    assert m.ycmd_conn_flags("ws://127.0.0.1:1991") == ["-u", "ws://127.0.0.1:1991"]
    m.set_agent_flags(connection())
    assert m.ycmd_conn_flags(None) == ["-u", NODE["url"], "-j", "a.b.c"] + TLS

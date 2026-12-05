#
#   test_obtain_jwt.py
#
#   An IdP that answers an access_token that is not a string (a number, an
#   object) must be refused with a clear error, not passed to ycommand's argv,
#   where Python raises TypeError.
#
#   The login lives in agent_tools.common since 0.23.0 (each tool had its own
#   copy); MODULES checks that every tool and the CLI use that one.
#
import types

import pytest

import yunetas.main as main
from yunetas.agent_tools import common, set_start_priorities, sync_binaries, sync_configs

MODULES = [common]


def test_one_login_for_every_tool():
    for module in (sync_configs, sync_binaries, set_start_priorities, main):
        assert module.obtain_jwt is common.obtain_jwt


def make_args():
    return types.SimpleNamespace(
        jwt=None,
        user_id="someone",
        user_passw="x",
        issuer=None,
        token_endpoint="https://idp.invalid/token",
        client_id="cli",
        client_secret=None,
    )


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("token", [12345, {"a": 1}, ["x"], "", None])
def test_obtain_jwt_refuses_a_token_that_is_not_a_string(module, token, monkeypatch, capsys):
    monkeypatch.setattr(module, "_http_json", lambda url, data=None: {"access_token": token})
    with pytest.raises(SystemExit) as e:
        module.obtain_jwt(make_args())
    assert e.value.code == 2
    assert "access_token" in capsys.readouterr().out


@pytest.mark.parametrize("module", MODULES)
def test_obtain_jwt_returns_a_string_token(module, monkeypatch):
    monkeypatch.setattr(module, "_http_json", lambda url, data=None: {"access_token": "abc.def.ghi"})
    assert module.obtain_jwt(make_args()) == "abc.def.ghi"


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("answer", [["access_token"], "access_token", 7, None])
def test_obtain_jwt_refuses_a_token_answer_that_is_not_an_object(module, answer, monkeypatch, capsys):
    monkeypatch.setattr(module, "_http_json", lambda url, data=None: answer)
    with pytest.raises(SystemExit) as e:
        module.obtain_jwt(make_args())
    assert e.value.code == 2
    assert "access_token" in capsys.readouterr().out


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("doc", [["token_endpoint"], "x", {"token_endpoint": 5}, {}])
def test_obtain_jwt_refuses_a_discovery_document_without_a_token_endpoint(module, doc, monkeypatch, capsys):
    monkeypatch.setattr(module, "_http_json", lambda url, data=None, timeout=30: doc)
    args = make_args()
    args.token_endpoint = None
    args.issuer = "https://idp.invalid/realms/x"
    with pytest.raises(SystemExit) as e:
        module.obtain_jwt(args)
    assert e.value.code == 2
    assert "OIDC discovery failed" in capsys.readouterr().out


def no_login_args(url):
    return types.SimpleNamespace(
        jwt=None, url=url, user_id=None, user_passw=None, issuer=None,
        token_endpoint=None, client_id=None, client_secret=None,
    )


def test_obtain_jwt_takes_the_environment_for_a_wss_url(monkeypatch):
    monkeypatch.setenv(common.ENV_OAUTH_JWT, "a.b.c")
    assert common.obtain_jwt(no_login_args("wss://node.invalid:1993")) == "a.b.c"


def test_obtain_jwt_ignores_the_environment_for_a_tunnel(monkeypatch):
    # a ws:// agent behind an SSH tunnel trusts its loopback: a token it does
    # not accept would refuse what the tunnel lets in (1.1.2 sent it)
    monkeypatch.setenv(common.ENV_OAUTH_JWT, "a.b.c")
    assert common.obtain_jwt(no_login_args("ws://127.0.0.1:41991")) is None

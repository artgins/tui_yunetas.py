#
#   test_obtain_jwt.py
#
#   An IdP that answers an access_token that is not a string (a number, an
#   object) must be refused with a clear error, not passed to ycommand's argv,
#   where Python raises TypeError.
#
#   The password goes only to an https url (http: this machine alone), also
#   after a redirect. A token near its end is renewed before the next call.
#
#   The login lives in agent_tools.common since 0.23.0 (each tool had its own
#   copy); MODULES checks that every tool and the CLI use that one.
#
import http.server
import json
import threading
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


#
#   https
#
@pytest.mark.parametrize("url", [
    "http://idp.example.com/token",
    "http://192.0.2.10/token",
    "http://localhost.example.com/token",
    "ftp://idp.example.com/token",
    "idp.example.com/token",
])
def test_the_password_never_goes_to_an_url_without_https(url, monkeypatch, capsys):
    def opener(*handlers):
        pytest.fail("asked")
    monkeypatch.setattr(common.urllib.request, "build_opener", opener)
    monkeypatch.setattr(common.urllib.request, "urlopen", opener)
    args = make_args()
    args.token_endpoint = url
    with pytest.raises(SystemExit) as e:
        common.obtain_jwt(args)
    assert e.value.code == 2
    assert "is not https" in capsys.readouterr().out


def test_a_discovery_that_names_an_url_without_https_is_refused(monkeypatch, capsys):
    real = common._http_json

    def answer(url, data=None, timeout=30):
        if data is None:
            return {"token_endpoint": "http://idp.example.com/token"}
        return real(url, data=data, timeout=timeout)
    monkeypatch.setattr(common, "_http_json", answer)
    args = make_args()
    args.token_endpoint = None
    args.issuer = "https://idp.example.com/realms/x"
    with pytest.raises(SystemExit):
        common.obtain_jwt(args)
    assert "http://idp.example.com/token is not https" in " ".join(capsys.readouterr().out.split())


@pytest.fixture
def local_idp():
    """An IdP on the loopback: its /moved redirects to a host with no https."""
    posted = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self, doc):
            body = json.dumps(doc).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/moved"):
                self.send_response(302)
                self.send_header("Location", "http://idp.example.com/document")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.answer({"token_endpoint": "http://127.0.0.1:%d/token" % self.server.server_port})

        def do_POST(self):
            posted.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
            self.answer({"access_token": "a.b.%d" % len(posted), "expires_in": 60})

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield types.SimpleNamespace(url="http://127.0.0.1:%d" % server.server_port, posted=posted)
    server.shutdown()
    server.server_close()


def test_http_is_taken_for_an_idp_of_this_machine(local_idp):
    args = make_args()
    args.token_endpoint = None
    args.issuer = local_idp.url + "/realms/x"
    assert common.obtain_jwt(args) == "a.b.1"
    assert "password=x" in local_idp.posted[0]


def test_a_redirect_to_an_url_without_https_is_not_followed(local_idp, capsys):
    args = make_args()
    args.token_endpoint = None
    args.issuer = local_idp.url + "/moved"
    with pytest.raises(SystemExit):
        common.obtain_jwt(args)
    assert "http://idp.example.com/document is not https" in " ".join(capsys.readouterr().out.split())


#
#   The renewal of the token
#
@pytest.fixture
def idp(monkeypatch):
    """A fake IdP and a clock: each login gives the next token, of `life` seconds."""
    state = types.SimpleNamespace(now=1000.0, life=300, logins=0, down=False)

    def answer(url, data=None, timeout=30):
        if state.down:
            raise OSError("no route")
        state.logins += 1
        doc = {"access_token": "token.%d.x" % state.logins}
        if state.life is not None:
            doc["expires_in"] = state.life
        return doc
    monkeypatch.setattr(common, "_http_json", answer)
    monkeypatch.setattr(common, "_TAKES_JWT_ENV", {"/x/ycommand": False})
    monkeypatch.setattr(common.time, "monotonic", lambda: state.now)
    return state


def test_a_token_near_its_end_is_renewed_before_the_call(idp):
    jwt = common.obtain_jwt(make_args())
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.1.x"]
    idp.now += 269
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.1.x"]
    idp.now += 1            # 30 s left
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.2.x"]
    idp.now += 200
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.2.x"]
    idp.now += 100
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.3.x"]
    assert idp.logins == 3


def test_a_short_token_is_not_renewed_at_each_call(idp):
    idp.life = 20
    jwt = common.obtain_jwt(make_args())
    idp.now += 9
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.1.x"]
    idp.now += 1
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.2.x"]


def test_a_renewal_that_fails_goes_on_with_the_old_token(idp, capsys):
    jwt = common.obtain_jwt(make_args())
    idp.now += 280
    idp.down = True
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.1.x"]
    assert "cannot renew the token" in capsys.readouterr().out
    idp.down = False
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.2.x"]


def test_a_token_that_says_no_life_or_that_was_given_is_kept(idp):
    idp.life = None
    jwt = common.obtain_jwt(make_args())
    idp.now += 100000
    assert common.jwt_args("/x/ycommand", jwt) == ["-j", "token.1.x"]
    assert common.jwt_args("/x/ycommand", "given.by.hand") == ["-j", "given.by.hand"]
    assert idp.logins == 1

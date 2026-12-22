# -*- coding: utf-8 -*-
"""
common.py — what the three agent tools (sync_binaries, sync_configs,
set_start_priorities) share: the colours, the reading of ycommand's JSON, the
version compare, the OAuth2 login and the connection flags of every ycommand
call.

Each tool carried its own copy of all of it, identical, until 0.23.0: three
copies of the login are three places for a fix to miss. Stdlib only, like the
tools.
"""

import ipaddress
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ----------------------------------------------------------------------------
#   ANSI colours (only when stdout is a tty)
# ----------------------------------------------------------------------------
_TTY = sys.stdout.isatty()


def c(code, s):
    if not _TTY:
        return s
    return "\033[%sm%s\033[0m" % (code, s)


def bold(s):
    return c("1", s)


def green(s):
    return c("32", s)


def yellow(s):
    return c("33", s)


def red(s):
    return c("31", s)


def cyan(s):
    return c("36", s)


def dim(s):
    return c("90", s)


# ----------------------------------------------------------------------------
#   ycommand output and versions
# ----------------------------------------------------------------------------
_ANSI_RE = re.compile(r"\033\[[0-9;]*m")
_ERROR_ANSWER_RE = re.compile(r"^ERROR( -?\d+)?:", re.MULTILINE)


def is_error_answer(out):
    """
    True when `out`, the stdout of a ycommand call, has an error answer:
    ycommand prints one as "ERROR <result>: <comment>" at the start of a line
    (and exits with the result). An answer that only carries the word ERROR,
    in the data or in a comment, is not a failure.
    """
    return bool(_ERROR_ANSWER_RE.search(_ANSI_RE.sub("", out or "")))


def parse_leading_json(text):
    """
    ycommand wraps the JSON payload with a leading blank line and a trailing
    coloured footer (the command name). Strip ANSI, locate the first '[' or '{'
    and decode just that value, ignoring whatever trails it.
    """
    clean = _ANSI_RE.sub("", text or "")
    start = None
    for i, ch in enumerate(clean):
        if ch in "[{":
            start = i
            break
    if start is None:
        raise json.JSONDecodeError("no JSON value found", clean, 0)
    obj, _ = json.JSONDecoder().raw_decode(clean[start:])
    return obj


def version_tuple(v):
    """
    Turn '7.4.5', '1.4.4.0' or '1.9.1-7.27.11' into a comparable tuple of
    ints. Non-numeric chunks fall back to 0 so a malformed version never
    crashes the compare.

    Split at '.' AND '-', as version_cmp() of the SDK (helpers.c) does: a
    yuno's version carries the SDK it was built with after a '-'
    (`"1.9.1" "-" YUNETA_VERSION`), and split at '.' alone "1-7" read as 1,
    the SDK's major was lost and 1.9.1-8.0.0 compared BELOW 1.9.1-7.27.11.
    """
    parts = []
    for chunk in re.split(r"[.-]", str(v)):
        m = re.match(r"\d+", chunk)
        parts.append(int(m.group(0)) if m else 0)
    return tuple(parts)


def version_has_a_comparable_shape(v):
    """
    True for a binary version whose releases compare in order, as
    yuno_version_has_a_comparable_shape() of the agent: "x.y.z" (a yuno of
    the SDK), "x.y.z-a.b.c" (a project yuno with its SDK, since 7.27.11) or
    the older "x.y.z.0" form. The agent orders the releases of a yuno,
    "<version>-<config>", as one list of numbers: with two own numbers,
    1.0-7.27.11 compared NEWER than 1.0.1-7.27.11. The older form only with
    a 0: 1.9.1.8 compares NEWER than 1.9.1-7.27.11 (8 > 7).
    """
    return bool(re.fullmatch(r"\d+\.\d+\.\d+(\.0|-\d+\.\d+\.\d+)?", str(v)))


def cmp_versions(a, b):
    #   A missing segment is a zero, as in version_cmp(): "7.11" == "7.11.0"
    ta, tb = version_tuple(a), version_tuple(b)
    n = max(len(ta), len(tb))
    ta, tb = ta + (0,) * (n - len(ta)), tb + (0,) * (n - len(tb))
    if ta < tb:
        return -1
    if ta > tb:
        return 1
    return 0


# ----------------------------------------------------------------------------
#   OAuth2 — log in ONCE, reuse the token on every ycommand call
# ----------------------------------------------------------------------------
#   ycommand reads its credentials only from argp and does NOT cache a token
#   between one-shot `-c` invocations, so passing -x/-X would re-run the
#   password grant on every call. Instead we log in once here (Keycloak
#   password grant), then thread the resulting jwt through `-j` to every
#   invocation. This is what lets these scripts drive a REMOTE wss:// agent
#   with SSH disabled.
#
#   The password goes to the token endpoint, and the discovery document says
#   which one that is: both must come and go over https. Plain http only for an
#   IdP on this machine (a test Keycloak).
def is_loopback_host(host):
    """True for localhost and for an address of the loopback (127.0.0.0/8, ::1)."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def require_private_url(url):
    """Raise RuntimeError unless `url` is https, or http to this machine."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and is_loopback_host(parts.hostname):
        return
    raise RuntimeError("%s is not https: the login does not use it (http is taken only for "
                       "localhost)" % url)


class _PrivateRedirect(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to an url that require_private_url() takes."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require_private_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _http_json(url, data=None, timeout=30):
    """
    GET (data=None) or form-urlencoded POST, returning parsed JSON. The url,
    and each redirect of it, must be https (require_private_url()).
    """
    require_private_url(url)
    body = None
    headers = {}
    if data is not None:
        body = urllib.parse.urlencode(data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers)
    opener = urllib.request.build_opener(_PrivateRedirect)
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def discover_token_endpoint(issuer, timeout=30):
    """Read token_endpoint from the issuer's OIDC discovery document."""
    doc = _http_json(issuer.rstrip("/") + "/.well-known/openid-configuration",
                     timeout=timeout)
    ep = doc.get("token_endpoint") if isinstance(doc, dict) else None
    if not isinstance(ep, str) or not ep:
        raise RuntimeError("OIDC discovery document has no token_endpoint")
    return ep


#   A token lives some minutes (5 by default in Keycloak) and one run can be
#   longer: publish-gui on a slow line, `upgrade-yunos --check-after 300`, a
#   round of sync-binaries. So the logins of this process are kept, by the
#   token that obtain_jwt() returned, and jwt_args() asks fresh_jwt() for the
#   one to use. A token that the operator gave is used as it is.
RENEW_MARGIN = 30.0     # seconds: a token with less than this left is renewed
_LOGINS = {}            # the token that obtain_jwt() returned -> its Login


class LoginError(Exception):
    """A login that failed, with the reason."""


class Login:
    """
    One OAuth2 login (password grant) of this process: its last token and
    when it ends. The life of a token is the `expires_in` of the answer,
    counted with the monotonic clock from before the request; an IdP that
    does not say it gives a token that is never renewed.
    """

    def __init__(self, args):
        self.args = args
        self.token_endpoint = args.token_endpoint
        self.jwt = None
        self.renew_at = None

    def discover(self):
        """Know the token endpoint; raise LoginError when it cannot be known."""
        if self.token_endpoint:
            return
        try:
            self.token_endpoint = discover_token_endpoint(self.args.issuer)
        except Exception as e:
            raise LoginError("OIDC discovery failed: %s" % e)

    def grant(self):
        """Get a token with the password; raise LoginError when there is none."""
        form = {
            "grant_type": "password",
            "client_id": self.args.client_id or "",
            "username": self.args.user_id,
            "password": self.args.user_passw,
        }
        if self.args.client_secret:
            form["client_secret"] = self.args.client_secret
        asked_at = time.monotonic()
        try:
            tok = _http_json(self.token_endpoint, data=form)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")
            except Exception:
                pass
            raise LoginError("OAuth2 login failed (HTTP %s): %s" % (e.code, detail or e.reason))
        except Exception as e:
            raise LoginError("OAuth2 login failed: %s" % e)
        jwt = tok.get("access_token") if isinstance(tok, dict) else None
        if not isinstance(jwt, str) or not jwt:
            raise LoginError("token endpoint returned no access_token (or not a string).")
        self.jwt = jwt
        self.renew_at = None
        life = tok.get("expires_in")
        if isinstance(life, (int, float)) and not isinstance(life, bool) and life > 0:
            self.renew_at = asked_at + life - min(RENEW_MARGIN, life / 2)

    def fresh(self):
        """The token to use now: the last one, or a new one when it is near its end."""
        if self.renew_at is not None and time.monotonic() >= self.renew_at:
            try:
                self.grant()
            except LoginError as e:
                #   Not the end of the run: a yuno can be stopped, waiting
                #   for its run-yuno. The next call asks again.
                print(yellow("WARNING: cannot renew the token, going on with the old one: %s" % e))
        return self.jwt


def fresh_jwt(jwt):
    """
    The token for a call made now, from the one that obtain_jwt() returned:
    renewed when it is near its end. A token of no login of this process
    (--jwt, $YUNETA_OAUTH_JWT) is returned as it is.
    """
    login = _LOGINS.get(jwt)
    if login is None:
        return jwt
    return login.fresh()


def obtain_jwt(args):
    """
    Return one jwt to reuse on every ycommand call, or None for a local/
    unauthenticated run:
      * --jwt given                                 -> used verbatim.
      * $YUNETA_OAUTH_JWT, with a wss:// url        -> used verbatim.
      * user-id + passw + (issuer | token-endpoint) -> password grant, once,
                                                       and again near the end
                                                       of the token (fresh_jwt()).
      * otherwise                                   -> None (local ws:// needs none).
    The variable is not taken for a ws:// url: an agent reached through an
    SSH tunnel trusts its loopback, and a token it does not accept would
    refuse what the tunnel lets in.
    """
    if args.jwt:
        return args.jwt
    if (getattr(args, "url", None) or "").startswith("wss://") and os.environ.get(ENV_OAUTH_JWT):
        return os.environ[ENV_OAUTH_JWT]
    if not (args.user_id and args.user_passw and (args.issuer or args.token_endpoint)):
        return None
    login = Login(args)
    try:
        login.discover()
        print(dim("authenticating once at %s ..." % login.token_endpoint))
        login.grant()
    except LoginError as e:
        print(red("ERROR: %s" % e))
        sys.exit(2)
    _LOGINS[login.jwt] = login
    return login.jwt


# ----------------------------------------------------------------------------
#   Connection flags of every ycommand call
# ----------------------------------------------------------------------------
#   TLS flags for a wss:// agent, set once in main() and used by every call.
#   The agent serves one long-life certificate of its own on every node, so
#   the name never matches the host dialed: --ssl-server-name says which name
#   to check the certificate against, and the chain is still validated.
TLS_FLAGS = []


#   The jwt of a ycommand call goes in the environment, not on its command
#   line: every local user reads the arguments of a process (`ps`,
#   /proc/<pid>/cmdline), and only its owner reads its environment. ycommand
#   takes it with --jwt-env <VARIABLE> (SDK after 7.33.0) and removes it from
#   its own environment at once. An older ycommand does not know the option:
#   it gets `-j <jwt>` as before.
#   The variable is one of this process and its ycommand calls only, not the
#   operator's $YUNETA_OAUTH_JWT: a token this process got with a login must
#   not become the token of a tool started later, which logs in by itself.
ENV_OAUTH_JWT = "YUNETA_OAUTH_JWT"
ENV_YCOMMAND_JWT = "YUNETA_YCOMMAND_JWT"
_TAKES_JWT_ENV = {}     # ycommand path -> bool, asked once per run


def ycommand_takes_jwt_env(ycommand):
    """True when this ycommand knows --jwt-env (read in its --help, once)."""
    if ycommand not in _TAKES_JWT_ENV:
        takes = False
        if ycommand:
            try:
                res = subprocess.run([ycommand, "--help"], capture_output=True, text=True,
                                     stdin=subprocess.DEVNULL, timeout=20)
                takes = "--jwt-env" in (res.stdout or "")
            except (OSError, subprocess.SubprocessError):
                takes = False
        _TAKES_JWT_ENV[ycommand] = takes
    return _TAKES_JWT_ENV[ycommand]


def jwt_args(ycommand, jwt):
    """
    The arguments that give `jwt` to a ycommand call of this process, [] when
    there is none. With a ycommand that takes --jwt-env the jwt is put in
    $YUNETA_YCOMMAND_JWT of THIS process, which its ycommand calls inherit,
    and the arguments only name the variable. Else `-j <jwt>`. A token of a
    login of this process is renewed first when it is near its end
    (fresh_jwt()).
    """
    if not jwt:
        return []
    jwt = fresh_jwt(jwt)
    if ycommand_takes_jwt_env(ycommand):
        os.environ[ENV_YCOMMAND_JWT] = jwt
        return ["--jwt-env", ENV_YCOMMAND_JWT]
    return ["-j", jwt]


def ycmd_base(ycommand, url, jwt):
    """Base ycommand argv: binary + optional -u url + the jwt (jwt_args()) + TLS."""
    cmd = [ycommand]
    if url:
        cmd += ["-u", url]
    cmd += jwt_args(ycommand, jwt)
    cmd += TLS_FLAGS
    return cmd


def set_tls_flags(args):
    """Record the TLS flags of the run, from the parsed arguments."""
    global TLS_FLAGS
    flags = []
    trusted = getattr(args, "ssl_trusted_certificate", None)
    if trusted:
        flags += ["--ssl-trusted-certificate", trusted]
    server_name = getattr(args, "ssl_server_name", None)
    if server_name:
        flags += ["--ssl-server-name", server_name]
    TLS_FLAGS = flags


def add_agent_arguments(ap):
    """
    The arguments every tool takes to reach an agent: url, ycommand path, the
    OAuth2 identity and the TLS of a wss:// agent. The password and the client
    secret default to the environment, which keeps them out of the process
    list (an argument is visible to every local user in `ps`).
    """
    ap.add_argument("-u", "--url", default=None,
                    help="ycommand url (default: ws://127.0.0.1:1991).")
    ap.add_argument("--ycommand", default=None,
                    help="path to ycommand (default: search PATH).")

    auth = ap.add_argument_group(
        "OAuth2 (remote wss:// agent; logs in once, and reuses the token)")
    auth.add_argument("-I", "--issuer", default=None,
                      help="OIDC issuer for discovery, e.g. "
                           "https://auth.example.com/realms/myrealm (https; http only for "
                           "localhost)")
    auth.add_argument("-T", "--token-endpoint", default=None,
                      help="explicit token endpoint (skips discovery).")
    auth.add_argument("-Z", "--client-id", default=None, help="OAuth2 client_id.")
    auth.add_argument("--client-secret", default=os.environ.get("YUNETA_OAUTH_CLIENT_SECRET"),
                      help="OAuth2 client_secret (confidential client only; "
                           "default: $YUNETA_OAUTH_CLIENT_SECRET).")
    auth.add_argument("-x", "--user-id", default=None, help="OAuth2 username.")
    auth.add_argument("-X", "--user-passw", default=os.environ.get("YUNETA_OAUTH_PASSW"),
                      help="OAuth2 password (default: $YUNETA_OAUTH_PASSW, which "
                           "keeps it out of the process list).")
    auth.add_argument("-j", "--jwt", default=None,
                      help="reuse this jwt directly (skip the login). With a wss:// "
                           "url and no --jwt, $YUNETA_OAUTH_JWT is used, which keeps "
                           "it out of the process list.")

    tls = ap.add_argument_group("TLS (wss:// agent)")
    tls.add_argument("--ssl-trusted-certificate", default=None,
                     help="PEM of the CA that signs the agent certificate.")
    tls.add_argument("--ssl-server-name", default=None,
                     help="name to check the agent certificate against "
                          "(default: the host of the url).")


def ask(prompt):
    try:
        return input(prompt).strip().lower()
    except EOFError:
        return "q"

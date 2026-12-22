#
#   cli_update_notice.py
#
#   Says when a newer `yunetas` CLI exists than the one installed. It reads
#   two places:
#
#     - the CLI of the SDK checkout (utils/python/tui_yunetas): no network,
#       and the first to move after a `yunetas pull`;
#     - the last version on PyPI, asked with a short timeout (of the whole
#       ask, the DNS too) and kept in ~/.yuneta/cli-version-check.json, so
#       PyPI is asked once a day at most. The time is written before the ask:
#       where the file cannot be written, the end of a command asks nothing,
#       or a node with no DNS waited at the end of every command.
#
#   It never upgrades anything: it says the command to run. At the end of a
#   command the notice is one line on stderr, and nothing when the check
#   cannot be made: a node with no way out to the internet must not get a
#   warning on every command. `yunetas version` says it, with the reason.
#   YUNETAS_NO_VERSION_CHECK=1 turns the automatic check off.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import json
import os
import re
import threading
import time
import urllib.request

PYPI_URL = "https://pypi.org/pypi/yunetas/json"
CACHE_NAME = "cli-version-check.json"
CHECK_EVERY_S = 24 * 3600
TIMEOUT_S = 3
ENV_OFF = "YUNETAS_NO_VERSION_CHECK"
CHECKOUT_VERSION_FILE = os.path.join("utils", "python", "tui_yunetas", "yunetas", "__version__.py")


def parse_version(text):
    """(major, minor, patch) of "x.y.z", or None for anything else."""
    if not isinstance(text, str):
        return None
    m = re.match(r"^\s*(\d+)\.(\d+)\.(\d+)\s*$", text)
    if not m:
        return None
    return tuple(int(n) for n in m.groups())


def newer(candidate, installed):
    """True when `candidate` is a version above `installed`."""
    a = parse_version(candidate)
    b = parse_version(installed)
    if a is None or b is None:
        return False
    return a > b


def checkout_cli_version(yunetas_base):
    """The version of the CLI source in the SDK checkout, or None."""
    if not yunetas_base:
        return None
    path = os.path.join(yunetas_base, CHECKOUT_VERSION_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        return None
    return m.group(1)


def fetch_pypi_version(timeout=TIMEOUT_S):
    """
    (version, None) of the last release on PyPI, or (None, why), after
    `timeout` seconds at most. The timeout of urlopen() is the one of each
    operation of the socket, and the resolver has its own (10 s and more with
    a DNS server that does not answer), so the ask runs in a thread that this
    process does not wait for at its end.
    """
    answer = []
    thread = threading.Thread(target=lambda: answer.append(ask_pypi_version(timeout)), daemon=True)
    thread.start()
    thread.join(timeout)
    if not answer:
        return None, f"no answer in {timeout} s"
    return answer[0]


def ask_pypi_version(timeout):
    """(version, None) of the last release on PyPI, or (None, why)."""
    req = urllib.request.Request(PYPI_URL, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    version = (data.get("info") or {}).get("version") if isinstance(data, dict) else None
    if not parse_version(version):
        return None, f"PyPI answered no usable version ({version!r})"
    return version, None


def read_cache(cache_path):
    """The cache as a dict, or {} when it is missing or unreadable."""
    try:
        with open(cache_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def write_cache(cache_path, data):
    """None, or why the cache could not be written."""
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        tmp = cache_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, cache_path)
    except OSError as e:
        return f"cannot write {cache_path}: {e.strerror}"
    return None


def pypi_version(cache_path, now=None, force=False, fetch=fetch_pypi_version):
    """
    (version, error, asked_at) of PyPI. From the cache when it was asked less
    than a day ago, unless `force`; a failed ask is cached too, so an offline
    node waits for the timeout once a day, not on every command. The time of
    the ask is written before it, and PyPI is not asked when it cannot be
    written, unless `force`. `error` says why the last ask failed (the version
    is then the last one known, or None).
    """
    if now is None:
        now = time.time()
    cache = read_cache(cache_path)
    asked_at = cache.get("asked_at")
    if not force and isinstance(asked_at, (int, float)) and 0 <= now - asked_at < CHECK_EVERY_S:
        return cache.get("pypi"), cache.get("error"), asked_at

    werr = write_cache(cache_path, {"asked_at": now, "pypi": cache.get("pypi"), "error": cache.get("error")})
    if werr and not force:
        return cache.get("pypi"), werr, now
    version, error = fetch()
    data = {"asked_at": now, "pypi": version or cache.get("pypi"), "error": error}
    werr = write_cache(cache_path, data)
    if werr and not error:
        error = werr
    return data["pypi"], error, now


def notice_lines(installed, checkout, pypi):
    """What to tell, as lines (none when the installed CLI is the newest known)."""
    lines = []
    if newer(pypi, installed):
        lines.append(f"yunetas {pypi} is on PyPI (installed {installed}): pipx upgrade yunetas")
    if newer(checkout, installed) and not (pypi and parse_version(pypi) and
                                           parse_version(pypi) >= parse_version(checkout)):
        lines.append(
            f"yunetas {checkout} is in the SDK checkout (installed {installed}) and not on "
            f"PyPI yet: wait for its release, or pipx install --force <the checkout's "
            f"utils/python/tui_yunetas>"
        )
    return lines


def check_enabled():
    """False when the automatic check is off (env) or a shell completion runs."""
    if os.environ.get(ENV_OFF, "").strip() not in ("", "0"):
        return False
    if "_YUNETAS_COMPLETE" in os.environ:
        return False
    return True

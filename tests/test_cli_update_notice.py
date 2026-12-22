#
#   test_cli_update_notice.py
#
#   The notice of a newer `yunetas` CLI: the version of the SDK checkout and
#   the one of PyPI (asked once a day, failures cached too), the lines it
#   says, the notice at the end of a command (stderr, nothing when PyPI does
#   not answer, off with YUNETAS_NO_VERSION_CHECK), and `yunetas version`,
#   whose stdout stays the version alone. PyPI is never asked: the fetch is
#   a fake.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import io
import json
import threading
import time

import pytest
from typer.testing import CliRunner

import yunetas.cli_update_notice as cun
import yunetas.main as m

# stderr apart from stdout: click 8.1 (the typer of Python 3.9, RHEL 9) mixes
# them unless told; click 8.2 always keeps them apart and has no such argument.
try:
    runner = CliRunner(mix_stderr=False)
except TypeError:
    runner = CliRunner()
DAY = 24 * 3600


def fetch_answering(version=None, error=None):
    calls = []

    def fetch():
        calls.append(1)
        return version, error
    return fetch, calls


def test_parse_version():
    assert cun.parse_version("1.2.0") == (1, 2, 0)
    assert cun.parse_version(" 1.10.3 ") == (1, 10, 3)
    assert cun.parse_version("1.2") is None
    assert cun.parse_version("1.2.0rc1") is None
    assert cun.parse_version(None) is None


def test_newer_compares_numbers_not_text():
    assert cun.newer("1.10.0", "1.9.9")
    assert not cun.newer("1.2.0", "1.2.0")
    assert not cun.newer("1.1.9", "1.2.0")
    assert not cun.newer("garbage", "1.2.0")


def test_checkout_version_is_read_from_the_cli_source(tmp_path):
    src = tmp_path / "utils" / "python" / "tui_yunetas" / "yunetas"
    src.mkdir(parents=True)
    (src / "__version__.py").write_text('__version__ = "1.3.0"\n')
    assert cun.checkout_cli_version(str(tmp_path)) == "1.3.0"


def test_no_checkout_version_on_a_sparse_sdk(tmp_path):
    assert cun.checkout_cli_version(str(tmp_path)) is None


def test_pypi_is_asked_and_the_answer_cached(tmp_path):
    cache = tmp_path / "cache.json"
    fetch, calls = fetch_answering("1.3.0")
    assert cun.pypi_version(str(cache), now=1000, fetch=fetch) == ("1.3.0", None, 1000)
    assert len(calls) == 1
    assert json.loads(cache.read_text())["pypi"] == "1.3.0"


def test_within_a_day_the_cache_answers(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"asked_at": 1000, "pypi": "1.3.0", "error": None}))
    fetch, calls = fetch_answering("9.9.9")
    assert cun.pypi_version(str(cache), now=1000 + DAY - 1, fetch=fetch)[0] == "1.3.0"
    assert calls == []


def test_after_a_day_pypi_is_asked_again(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"asked_at": 1000, "pypi": "1.3.0", "error": None}))
    fetch, calls = fetch_answering("1.4.0")
    assert cun.pypi_version(str(cache), now=1000 + DAY, fetch=fetch)[0] == "1.4.0"
    assert len(calls) == 1


def test_a_failed_ask_is_cached_and_keeps_the_last_known_version(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"asked_at": 0, "pypi": "1.3.0", "error": None}))
    fetch, calls = fetch_answering(error="URLError: no route")
    assert cun.pypi_version(str(cache), now=DAY * 10, fetch=fetch) == (
        "1.3.0", "URLError: no route", DAY * 10
    )
    # An offline node waits for the timeout once a day, not on every command.
    assert cun.pypi_version(str(cache), now=DAY * 10 + 60, fetch=fetch)[1] == "URLError: no route"
    assert len(calls) == 1


def test_force_asks_even_with_a_fresh_cache(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"asked_at": 1000, "pypi": "1.3.0", "error": None}))
    fetch, calls = fetch_answering("1.4.0")
    assert cun.pypi_version(str(cache), now=1001, force=True, fetch=fetch)[0] == "1.4.0"
    assert len(calls) == 1


def test_a_broken_cache_is_asked_again(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text("{not json")
    fetch, calls = fetch_answering("1.3.0")
    assert cun.pypi_version(str(cache), now=1000, fetch=fetch)[0] == "1.3.0"
    assert len(calls) == 1


def test_the_time_of_the_ask_is_written_before_it(tmp_path):
    """An ask that never comes back (a Ctrl-C while it waits) counts too."""
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"asked_at": 0, "pypi": "1.3.0", "error": None}))

    def interrupted():
        assert json.loads(cache.read_text())["asked_at"] == DAY * 10
        raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        cun.pypi_version(str(cache), now=DAY * 10, fetch=interrupted)
    fetch, calls = fetch_answering("9.9.9")
    assert cun.pypi_version(str(cache), now=DAY * 10 + 60, fetch=fetch)[0] == "1.3.0"
    assert calls == []


def test_a_cache_that_cannot_be_written_asks_nothing(tmp_path):
    """Else a node with no way out waits at the end of every command."""
    (tmp_path / "file").write_text("")
    cache = tmp_path / "file" / "cache.json"        # its directory is a file
    fetch, calls = fetch_answering("1.4.0")
    version, error, _ = cun.pypi_version(str(cache), now=1000, fetch=fetch)
    assert calls == []
    assert version is None and "cannot write" in error
    # `yunetas version` asks, and says why the answer is not kept
    version, error, _ = cun.pypi_version(str(cache), now=1000, force=True, fetch=fetch)
    assert len(calls) == 1
    assert version == "1.4.0" and "cannot write" in error


def test_the_timeout_is_the_one_of_the_whole_ask(monkeypatch):
    """A resolver that does not answer has no timeout of urlopen()."""
    release = threading.Event()

    def blocked(req, timeout=None):
        release.wait(20)
        raise OSError("too late")

    monkeypatch.setattr(cun.urllib.request, "urlopen", blocked)
    started = time.monotonic()
    try:
        assert cun.fetch_pypi_version(timeout=0.2) == (None, "no answer in 0.2 s")
        assert time.monotonic() - started < 5
    finally:
        release.set()


def test_the_answer_of_pypi(monkeypatch):
    def answer(req, timeout=None):
        return io.BytesIO(b'{"info": {"version": "1.4.0"}}')

    monkeypatch.setattr(cun.urllib.request, "urlopen", answer)
    assert cun.fetch_pypi_version() == ("1.4.0", None)

    def refused(req, timeout=None):
        raise OSError("no route")

    monkeypatch.setattr(cun.urllib.request, "urlopen", refused)
    assert cun.fetch_pypi_version() == (None, "OSError: no route")


def test_the_lines():
    assert cun.notice_lines("1.2.0", "1.2.0", "1.2.0") == []
    assert cun.notice_lines("1.2.0", None, None) == []
    pypi = cun.notice_lines("1.2.0", None, "1.2.1")
    assert pypi == ["yunetas 1.2.1 is on PyPI (installed 1.2.0): pipx upgrade yunetas"]
    # The checkout is ahead of PyPI: the release is not out yet.
    ahead = cun.notice_lines("1.2.0", "1.2.1", "1.2.0")
    assert len(ahead) == 1 and "not on PyPI yet" in ahead[0]
    # Both newer and PyPI has the checkout's: one line, the upgrade.
    assert cun.notice_lines("1.2.0", "1.2.1", "1.2.1") == pypi
    # A dev install ahead of everything says nothing.
    assert cun.notice_lines("1.3.0", "1.2.1", "1.2.1") == []


def test_the_check_is_off_with_the_env_and_in_a_completion(monkeypatch):
    monkeypatch.setenv("YUNETAS_NO_VERSION_CHECK", "1")
    assert not cun.check_enabled()
    monkeypatch.setenv("YUNETAS_NO_VERSION_CHECK", "0")
    assert cun.check_enabled()
    monkeypatch.delenv("YUNETAS_NO_VERSION_CHECK")
    assert cun.check_enabled()
    monkeypatch.setenv("_YUNETAS_COMPLETE", "bash_complete")
    assert not cun.check_enabled()


#
#   Through the commands
#
@pytest.fixture
def cli(monkeypatch, tmp_path):
    monkeypatch.setattr(m, "CLI_VERSION_CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setattr(m, "YUNETAS_BASE", str(tmp_path))
    monkeypatch.setattr(m, "__version__", "1.2.0")
    monkeypatch.setattr(m, "final_messages", [])
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": []}))
    monkeypatch.setattr(m, "PROJECTS_REGISTRY_PATH", str(registry))

    def use(version=None, error=None):
        fetch, calls = fetch_answering(version, error)
        monkeypatch.setattr(cun, "fetch_pypi_version", fetch)
        # pypi_version took the fetch as a default argument: give it the fake.
        real = cun.pypi_version
        monkeypatch.setattr(
            cun, "pypi_version",
            lambda path, now=None, force=False: real(path, now=now, force=force, fetch=fetch)
        )
        return calls
    return use


def test_version_keeps_stdout_to_the_version_alone(cli):
    cli("1.2.1")
    result = runner.invoke(m.app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "1.2.0"
    assert "PyPI: 1.2.1" in result.stderr
    assert "pipx upgrade yunetas" in result.stderr


def test_version_says_when_pypi_cannot_be_asked(cli):
    cli(error="URLError: no route")
    result = runner.invoke(m.app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "1.2.0"
    assert "could not ask (URLError: no route)" in result.stderr


def test_a_command_ends_with_the_notice_on_stderr(cli, monkeypatch):
    monkeypatch.delenv("YUNETAS_NO_VERSION_CHECK")
    cli("1.2.1")
    result = runner.invoke(m.app, ["list-projects"])
    assert result.exit_code == 0, result.output
    assert "pipx upgrade yunetas" in result.stderr
    assert "pipx upgrade yunetas" not in result.stdout


def test_no_notice_when_pypi_does_not_answer(cli, monkeypatch):
    monkeypatch.delenv("YUNETAS_NO_VERSION_CHECK")
    cli(error="URLError: no route")
    result = runner.invoke(m.app, ["list-projects"])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""


def test_no_check_at_all_when_it_is_off(cli):
    calls = cli("1.2.1")
    result = runner.invoke(m.app, ["list-projects"])
    assert result.exit_code == 0, result.output
    assert calls == []
    assert "pipx upgrade" not in result.output

#
#   test_sync_configs_batches_dir.py
#
#   `sync-configs --batches-dir <dir>` takes the configs from a directory of
#   batches/<host>/ with no registered project: an operations repository is
#   not a project, and without the option the command had nothing to sync
#   from, while sync-binaries (outputs/yunos of the SDK) needed no project.
#
import pytest
import typer
from typer.testing import CliRunner

from yunetas import main


def make_batches(root, hosts):
    for h in hosts:
        d = root / h
        d.mkdir(parents=True)
        (d / "foo.1.json").write_text('{"__version__": "1"}')


@pytest.fixture
def no_projects(monkeypatch):
    monkeypatch.setattr(main, "resolve_selection", lambda project, sdk_only: (False, []))


@pytest.fixture
def pushed(monkeypatch):
    """The config dirs handed to sync_configs.py, with the agent's realms faked."""
    calls = []

    def run_agent_tool(script, args):
        calls.append(args[-1])
        return 0

    monkeypatch.setattr(main, "run_agent_tool", run_agent_tool)
    monkeypatch.setattr(main, "local_realm_ids", lambda url: {"a.example.com", "b.example.com"})
    return calls


def test_resolve_batches_dir_takes_the_repo_root(tmp_path):
    make_batches(tmp_path / "batches", ["a.example.com"])
    assert main.resolve_batches_dir(str(tmp_path)) == str(tmp_path / "batches")
    assert main.resolve_batches_dir(str(tmp_path / "batches")) == str(tmp_path / "batches")


def test_resolve_batches_dir_takes_a_project_root(tmp_path):
    make_batches(tmp_path / "yunos" / "batches", ["a.example.com"])
    assert main.resolve_batches_dir(str(tmp_path)) == str(tmp_path / "yunos" / "batches")


def test_resolve_batches_dir_refuses_no_directory(tmp_path):
    assert main.resolve_batches_dir(str(tmp_path / "nope")) is None


def test_no_projects_and_no_batches_dir_says_how(no_projects, capsys):
    with pytest.raises(typer.Exit) as exc:
        main.config_sources(None, None)
    assert exc.value.exit_code == 1
    assert "--batches-dir" in capsys.readouterr().out


def test_batches_dir_needs_no_project(tmp_path, no_projects):
    make_batches(tmp_path / "batches", ["a.example.com"])
    sources = main.config_sources(None, [str(tmp_path)])
    assert sources == [(str(tmp_path / "batches"), str(tmp_path / "batches"))]


def test_batches_dir_is_matched_against_the_realms(tmp_path, no_projects, pushed):
    make_batches(tmp_path / "batches", ["a.example.com", "b.example.com", "other.example.com"])
    sources = main.config_sources(None, [str(tmp_path)])
    exit_code, synced = main.push_configs(sources, None, None, ["-n"])
    assert (exit_code, synced) == (0, 2)
    assert pushed == [
        str(tmp_path / "batches" / "a.example.com"),
        str(tmp_path / "batches" / "b.example.com"),
    ]


def test_sync_configs_command_with_batches_dir(tmp_path, no_projects, pushed):
    make_batches(tmp_path / "batches", ["a.example.com"])
    r = CliRunner().invoke(main.app, ["sync-configs", "--batches-dir", str(tmp_path), "-n"])
    assert r.exit_code == 0, r.output
    assert pushed == [str(tmp_path / "batches" / "a.example.com")]

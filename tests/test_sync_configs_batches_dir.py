#
#   test_sync_configs_batches_dir.py
#
#   `sync-configs --batches-dir <dir>` takes the configs from a directory of
#   batches/<host>/ with no registered project: an operations repository is
#   not a project, and without the option the command had nothing to sync
#   from, while sync-binaries (outputs/yunos of the SDK) needed no project.
#   It takes them INSTEAD of the projects, so --project with it is refused
#   (up to 1.0.7 the --project was dropped without a word), and a directory
#   named twice is synced once (up to 1.0.7, twice).
#
#   `sync` with no registered project pushes the binaries and says that it
#   pushes no configs (up to 1.7.9 it exited 1 before the binaries), on a
#   source node and on a package node.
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


@pytest.fixture(params=["source_node", "package_node"])
def no_projects(monkeypatch, request):
    monkeypatch.setattr(main, "load_registered_projects", lambda: [])
    monkeypatch.setattr(main, "sdk_has_sources", lambda: request.param == "source_node")


@pytest.fixture
def tools(monkeypatch):
    """The tools that were run, in order; `tools.rc` is what each one answers."""
    class Tools(list):
        rc = 0

    calls = Tools()

    def run_agent_tool(script, args):
        calls.append(script)
        return calls.rc

    monkeypatch.setattr(main, "run_agent_tool", run_agent_tool)
    monkeypatch.setattr(main, "local_realm_ids", lambda url: {"a.example.com"})
    return calls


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


def test_batches_dir_with_project_is_refused(tmp_path, capsys):
    make_batches(tmp_path / "batches", ["a.example.com"])
    with pytest.raises(typer.Exit) as exc:
        main.config_sources(["myproject"], [str(tmp_path)])
    assert exc.value.exit_code == 1
    out = capsys.readouterr().out
    assert "--batches-dir" in out and "--project" in out


def test_sync_configs_command_refuses_batches_dir_with_project(tmp_path, no_projects, pushed):
    make_batches(tmp_path / "batches", ["a.example.com"])
    r = CliRunner().invoke(main.app, [
        "sync-configs", "--batches-dir", str(tmp_path), "-p", "myproject", "-n"])
    assert r.exit_code == 1, r.output
    assert pushed == []


def test_a_batches_dir_named_twice_is_synced_once(tmp_path, no_projects, pushed):
    make_batches(tmp_path / "batches", ["a.example.com"])
    (tmp_path / "link").symlink_to(tmp_path / "batches")
    sources = main.config_sources(None, [
        str(tmp_path), str(tmp_path / "batches"), str(tmp_path / "link")])
    assert sources == [(str(tmp_path / "batches"), str(tmp_path / "batches"))]
    exit_code, synced = main.push_configs(sources, None, None, ["-n"])
    assert (exit_code, synced) == (0, 1)
    assert pushed == [str(tmp_path / "batches" / "a.example.com")]


def test_a_project_named_twice_is_synced_once(tmp_path, monkeypatch):
    proj = {"name": "myproject", "path": str(tmp_path)}
    monkeypatch.setattr(main, "resolve_selection", lambda project, sdk_only: (False, [proj, proj]))
    monkeypatch.setattr(main, "project_yunos_dir", lambda p: str(tmp_path / "yunos"))
    sources = main.config_sources(["myproject", "myproject"], None)
    assert sources == [("myproject", str(tmp_path / "yunos" / "batches"))]


def flat(output):
    """The output with the line breaks of rich undone."""
    return " ".join(output.split())


def test_sync_without_projects_pushes_the_binaries(no_projects, tools):
    r = CliRunner().invoke(main.app, ["sync", "-n"])
    assert r.exit_code == 0, r.output
    assert tools == ["sync_binaries.py"]
    out = flat(r.output)
    assert out.index("NOT the configs") < out.index("== sync binaries ==")
    assert "--batches-dir" in out
    assert "Configs not synced" in out
    assert "== sync configs ==" not in out


def test_sync_without_projects_fails_when_the_binaries_fail(no_projects, tools):
    tools.rc = 3
    r = CliRunner().invoke(main.app, ["sync", "-n"])
    assert r.exit_code == 3, r.output
    assert tools == ["sync_binaries.py"]


def test_sync_without_projects_and_with_batches_dir_pushes_both(tmp_path, no_projects, tools):
    make_batches(tmp_path / "batches", ["a.example.com"])
    r = CliRunner().invoke(main.app, ["sync", "--batches-dir", str(tmp_path), "-n"])
    assert r.exit_code == 0, r.output
    assert tools == ["sync_binaries.py", "sync_configs.py"]
    assert "NOT the configs" not in flat(r.output)


@pytest.mark.parametrize("args", [
    ["sync", "-p", "nope"],
    ["sync", "--host", "a.example.com"],
    ["sync", "--batches-dir", "/nonexistent/batches"],
    ["sync-configs"],
])
def test_configs_asked_for_and_not_there_is_an_error(no_projects, tools, args):
    r = CliRunner().invoke(main.app, args + ["-n"])
    assert r.exit_code == 1, r.output
    assert tools == []


def test_sync_with_a_project_pushes_both(tmp_path, monkeypatch, tools):
    make_batches(tmp_path / "yunos" / "batches", ["a.example.com"])
    monkeypatch.setattr(main, "load_registered_projects",
                        lambda: [{"name": "myproject", "path": str(tmp_path)}])
    r = CliRunner().invoke(main.app, ["sync", "-n"])
    assert r.exit_code == 0, r.output
    assert tools == ["sync_binaries.py", "sync_configs.py"]

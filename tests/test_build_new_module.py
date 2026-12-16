"""
`yunetas build` and a module newer than the last `yunetas init`: a directory
with a CMakeLists.txt and no build directory (a new yuno pulled in). Up to
1.7.1 it was skipped with a yellow line, and the package of a deploy center
left the yuno out (program_runner, SDK 7.34.31). Now the build configures it
as init does, and builds it. cmake and make are replaced: nothing is built.
"""
import os

import pytest
import typer

import yunetas.main as m


@pytest.fixture
def tree(monkeypatch, tmp_path):
    for name, with_build in (("old", True), ("new", False)):
        d = tmp_path / "yunos" / "c" / name
        d.mkdir(parents=True)
        (d / "CMakeLists.txt").write_text("project(x C)\n")
        if with_build:
            (d / "build").mkdir()
    monkeypatch.setattr(m, "YUNETAS_BASE", str(tmp_path))
    monkeypatch.setattr(m, "final_messages", [])

    configured = []
    runs = []

    def fake_configure(directories):
        for d in directories:
            configured.append(os.path.basename(d))
            os.makedirs(os.path.join(d, "build"), exist_ok=True)
        return []

    def fake_run(command, cwd=None, check=False, **kwargs):
        runs.append((os.path.basename(os.path.dirname(str(cwd))), list(command)))

        class R:
            returncode = 0
        return R()

    monkeypatch.setattr(m, "process_directories", fake_configure)
    monkeypatch.setattr(m.subprocess, "run", fake_run)
    return tmp_path, configured, runs


def test_build_configures_a_new_module(tree):
    tmp_path, configured, runs = tree
    m.process_build_command(["yunos/c/*"], ["make", "install"], configure_missing=True)
    assert configured == ["new"]
    assert sorted(name for name, _ in runs) == ["new", "old"]
    assert any("had no build directory" in msg for msg in m.final_messages)


def test_other_commands_still_skip_it(tree):
    tmp_path, configured, runs = tree
    m.process_build_command(["yunos/c/*"], ["make", "clean"])
    assert configured == []
    assert [name for name, _ in runs] == ["old"]


def test_a_cmake_that_fails_stops_the_build(tree, monkeypatch):
    tmp_path, configured, runs = tree
    monkeypatch.setattr(m, "process_directories", lambda directories: list(directories))
    with pytest.raises(typer.Exit):
        m.process_build_command(["yunos/c/*"], ["make", "install"], configure_missing=True)

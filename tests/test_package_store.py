#
#   test_package_store.py
#
#   The store of packages of a node, /yuneta/agent/packages: the names it
#   takes, the .sha256 beside each package, what it keeps (the package that
#   comes in and the one of the version installed), and the commands
#   `yunetas list-stored-packages` and `yunetas install-stored-package`.
#   The store is a temporary directory; dpkg, rpm and sudo are fakes.
#
import hashlib
import os
import types

import pytest
from typer.testing import CliRunner

import yunetas.main as m

runner = CliRunner()

P18 = "yuneta-agent-7.34.18-1-amd64.deb"
P19 = "yuneta-agent-7.34.19-1-amd64.deb"
P20 = "yuneta-agent-7.34.20-1-amd64.deb"


def out(r):
    """The output on one line: rich wraps it at the width of the terminal."""
    return " ".join(r.output.split())


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store, an install data dir, a fake program; versions read from the bytes."""
    store_dir = tmp_path / "packages"
    data_dir = tmp_path / "install-package"
    program = tmp_path / "install-package-program"
    program.write_text("#!/bin/sh\nexit 0\n")
    program.chmod(0o755)
    installed = {"deb": ""}
    monkeypatch.setattr(m, "STORE_DIR", str(store_dir))
    monkeypatch.setattr(m, "INSTALL_DATA_DIR", str(data_dir))
    monkeypatch.setattr(m, "INSTALL_PROGRAM", str(program))
    monkeypatch.setattr(m, "ALLOW_PACKAGE_OVER_SOURCE", str(tmp_path / "allow"))
    monkeypatch.setattr(m, "node_builds_from_source", lambda: False)
    monkeypatch.setattr(m, "installed_package_version", lambda fmt: installed.get(fmt, ""))
    monkeypatch.setattr(
        m, "package_file_version",
        lambda fmt, path: open(path).read().split("\n")[0].replace("Version: ", "")
    )
    return types.SimpleNamespace(dir=store_dir, data=data_dir, tmp=tmp_path,
                                 installed=installed, program=program)


def make_package(directory, name, version):
    path = directory / name
    path.write_text(f"Version: {version}\n" + "x" * 100)
    return path


def put(store, name, version):
    """A package in the store, with its .sha256, as the store keeps it."""
    store.dir.mkdir(exist_ok=True)
    path = make_package(store.dir, name, version)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    (store.dir / (name + ".sha256")).write_text(f"{sha}  {name}\n")
    return sha


#
#   The names and the .sha256
#
@pytest.mark.parametrize("name, fmt", [
    (P18, "deb"),
    ("yuneta-agent-7.34.18-1.el9.x86_64.rpm", "rpm"),
    ("yuneta-agent-7.34.18-1-amd64-debian-13.deb", "deb"),
    ("yuneta-agent-7.34.18~rc1+x_y-1.deb", "deb"),
])
def test_names_of_the_store(name, fmt):
    assert m.stored_package_format(name) == fmt


@pytest.mark.parametrize("name", [
    "", "yuneta-agent-.deb", "other-7.34.18-1-amd64.deb", "../" + P18, "a/" + P18,
    "yuneta-agent-7.34.18-1-amd64.tar", "yuneta-agent-7 34.deb", ".yuneta-agent-1.deb",
    "yuneta-agent-" + "x" * 240 + ".deb", "yuneta-agent-1.deb\n",
])
def test_names_refused(name):
    assert m.stored_package_format(name) is None


def test_the_sha256_line_must_name_the_package(store):
    sha = put(store, P18, "7.34.18-1")
    assert m.read_stored_sha256(P18) == sha
    (store.dir / (P18 + ".sha256")).write_text(f"{sha.upper()} *{P18}\n")
    assert m.read_stored_sha256(P18) == sha
    (store.dir / (P18 + ".sha256")).write_text(f"{sha}  {P19}\n")
    assert m.read_stored_sha256(P18) is None
    (store.dir / (P18 + ".sha256")).write_text(f"{sha[:-1]}  {P18}\n")
    assert m.read_stored_sha256(P18) is None
    os.remove(store.dir / (P18 + ".sha256"))
    os.symlink(store.tmp / "elsewhere", store.dir / (P18 + ".sha256"))
    (store.tmp / "elsewhere").write_text(f"{sha}  {P18}\n")
    assert m.read_stored_sha256(P18) is None


#
#   What the store keeps
#
def test_the_store_keeps_the_new_one_and_the_one_installed(store):
    put(store, P18, "7.34.18-1")
    put(store, P19, "7.34.19-1")
    put(store, P20, "7.34.20-1")
    store.installed["deb"] = "7.34.18-1"
    removed, ok = m.prune_package_store(P20)
    assert ok
    assert removed == [P19]
    assert sorted(os.listdir(store.dir)) == [P18, P18 + ".sha256", P20, P20 + ".sha256"]


def test_with_nothing_installed_the_store_keeps_the_new_one(store):
    put(store, P18, "7.34.18-1")
    put(store, P20, "7.34.20-1")
    removed, ok = m.prune_package_store(P20)
    assert ok and removed == [P18]


def test_a_link_and_other_files_are_left_alone(store):
    put(store, P20, "7.34.20-1")
    os.symlink(store.tmp / "target", store.dir / P19)
    (store.dir / "notes.txt").write_text("mine")
    removed, ok = m.prune_package_store(P20)
    assert ok and removed == []
    assert os.path.islink(store.dir / P19)
    assert (store.dir / "notes.txt").exists()


def test_put_in_the_store_copies_writes_the_sha256_and_prunes(store):
    put(store, P18, "7.34.18-1")
    src = make_package(store.tmp, P20, "7.34.20-1")
    sha = m.put_package_in_store(str(src), P20)
    assert sha == hashlib.sha256(src.read_bytes()).hexdigest()
    assert (store.dir / P20).read_bytes() == src.read_bytes()
    assert (store.dir / (P20 + ".sha256")).read_text() == f"{sha}  {P20}\n"
    assert sorted(os.listdir(store.dir)) == [P20, P20 + ".sha256"]
    assert src.exists()


def test_list_newest_first_with_the_one_installed(store):
    put(store, P18, "7.34.18-1")
    put(store, P20, "7.34.20-1")
    os.utime(store.dir / P18, (1000, 1000))
    os.utime(store.dir / P20, (2000, 2000))
    (store.dir / P19).write_text("Version: 7.34.19-1\n")     # no .sha256: not listed
    store.installed["deb"] = "7.34.18-1"
    packages, others = m.list_stored_packages()
    assert [(p["file"], p["version"], p["installed"]) for p in packages] == \
        [(P20, "7.34.20-1", False), (P18, "7.34.18-1", True)]
    assert others == 1
    r = runner.invoke(m.app, ["list-stored-packages"])
    assert r.exit_code == 0, r.output
    assert P20 in r.output and P18 in r.output and "installed" in r.output
    assert "1 other yuneta-agent file(s) not listed" in out(r)


#
#   install-stored-package
#
@pytest.fixture
def sudo(monkeypatch):
    """The `sudo -n <program> start` of the command: what it was asked, and its answer."""
    calls = []
    answer = {"rc": 0, "out": "started yuneta-install-package-20261212220000 x\n"}
    real_run = m.subprocess.run

    def run(argv, **kw):
        if argv[:2] == ["sudo", "-n"]:
            calls.append(argv)
            return types.SimpleNamespace(returncode=answer["rc"], stdout=answer["out"], stderr="")
        return real_run(argv, **kw)

    monkeypatch.setattr(m.subprocess, "run", run)
    return types.SimpleNamespace(calls=calls, answer=answer)


def test_install_a_package_of_the_store(store, sudo):
    sha = put(store, P20, "7.34.20-1")
    store.data.mkdir()
    (store.data / "url").write_text("https://old/x.deb")
    r = runner.invoke(m.app, ["install-stored-package", P20, "-y"])
    assert r.exit_code == 0, r.output
    assert sudo.calls == [["sudo", "-n", str(store.program), "start"]]
    assert sorted(os.listdir(store.data)) == ["file", "sha256"]
    assert (store.data / "file").read_text() == P20
    assert (store.data / "sha256").read_text() == sha
    assert "yuneta-install-package-20261212220000" in out(r)


def test_install_a_path_puts_it_in_the_store_first(store, sudo):
    put(store, P18, "7.34.18-1")
    src = make_package(store.tmp, P20, "7.34.20-1")
    r = runner.invoke(m.app, ["install-stored-package", str(src), "-y"])
    assert r.exit_code == 0, r.output
    assert sorted(os.listdir(store.dir)) == [P20, P20 + ".sha256"]
    assert (store.data / "file").read_text() == P20


def test_a_path_and_a_no_leave_the_store_as_it_was(store, sudo):
    put(store, P18, "7.34.18-1")
    put(store, P19, "7.34.19-1")
    before = sorted(os.listdir(store.dir))
    src = make_package(store.tmp, P20, "7.34.20-1")
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    r = runner.invoke(m.app, ["install-stored-package", str(src)], input="n\n")
    assert r.exit_code == 1
    assert "nothing was installed" in out(r)
    assert "7.34.20-1" in out(r) and sha in out(r)      # shown before the question
    assert sorted(os.listdir(store.dir)) == before      # neither copied nor pruned
    assert not store.data.exists()
    assert sudo.calls == []


def test_a_path_with_a_bad_name_is_refused_before_the_question(store, sudo):
    put(store, P18, "7.34.18-1")
    src = make_package(store.tmp, "other-1.0.deb", "1.0")
    r = runner.invoke(m.app, ["install-stored-package", str(src)], input="y\n")
    assert r.exit_code == 1
    assert "is not the name of a package of the store" in out(r)
    assert "Install it as root" not in out(r)
    assert sudo.calls == []


def test_dry_run_of_a_path_shows_the_package_and_copies_nothing(store, sudo):
    put(store, P18, "7.34.18-1")
    src = make_package(store.tmp, P20, "7.34.20-1")
    r = runner.invoke(m.app, ["install-stored-package", str(src), "-n"])
    assert r.exit_code == 0, r.output
    assert "7.34.20-1" in out(r)
    assert sorted(os.listdir(store.dir)) == [P18, P18 + ".sha256"]


def test_a_name_not_in_the_store_is_refused(store, sudo):
    put(store, P18, "7.34.18-1")
    r = runner.invoke(m.app, ["install-stored-package", P20, "-y"])
    assert r.exit_code == 1
    assert "is not a package of the store" in out(r)
    assert sudo.calls == []


def test_refused_on_a_node_that_builds_from_source(store, sudo, monkeypatch):
    put(store, P20, "7.34.20-1")
    monkeypatch.setattr(m, "node_builds_from_source", lambda: True)
    r = runner.invoke(m.app, ["install-stored-package", P20, "-y"])
    assert r.exit_code == 1
    assert "builds from source" in out(r)
    assert sudo.calls == []
    (store.tmp / "allow").write_text("the reason")
    r = runner.invoke(m.app, ["install-stored-package", P20, "-y"])
    assert r.exit_code == 0, r.output
    assert len(sudo.calls) == 1


def test_a_program_that_does_not_start_it_fails(store, sudo):
    put(store, P20, "7.34.20-1")
    sudo.answer.update(rc=2, out="refused: another install-package runs\n")
    r = runner.invoke(m.app, ["install-stored-package", P20, "-y"])
    assert r.exit_code == 1
    assert "another install-package runs" in out(r)


def test_dry_run_installs_nothing(store, sudo):
    put(store, P20, "7.34.20-1")
    r = runner.invoke(m.app, ["install-stored-package", P20, "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "nothing was installed" in out(r)
    assert sudo.calls == []
    assert not store.data.exists()


def test_without_the_program_it_is_refused(store, sudo):
    put(store, P20, "7.34.20-1")
    os.remove(store.program)
    r = runner.invoke(m.app, ["install-stored-package", P20, "-y"])
    assert r.exit_code == 1
    assert "7.31.29 or before" in out(r)


def test_without_the_program_a_source_node_is_told_the_script(store, sudo, monkeypatch):
    put(store, P20, "7.34.20-1")
    os.remove(store.program)
    monkeypatch.setattr(m, "node_builds_from_source", lambda: True)
    (store.tmp / "allow").write_text("the reason")
    r = runner.invoke(m.app, ["install-stored-package", P20, "-y"])
    assert r.exit_code == 1
    assert "packages/install-yuneta-root-programs.sh" in out(r)
    assert "7.31.29" not in out(r)
    assert sudo.calls == []

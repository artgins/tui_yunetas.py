#
#   test_package.py
#
#   `yunetas package`: the target of the machine and the names of its
#   packages; the gates (the tag of YUNETA_VERSION, a clean tree, the release
#   configuration) checked before any build; one package per version-release;
#   the package named with its target, with its .sha256; the staging tree
#   removed and the old packages of the target pruned. The tree is a git
#   repository in a temporary directory; the build of the SDK and the
#   builder of packages/ are fakes.
#
import hashlib
import os
import subprocess

import pytest
from typer.testing import CliRunner

import yunetas.main as m

runner = CliRunner()

VERSION = "7.40.1"
RELEASE_CONFIG = "CONFIG_A=y\n# CONFIG_B is not set\nCONFIG_S=\"x\"\n"
TARGET = {
    "family": "debian", "format": "deb", "script": "AMD64.sh", "arch": "amd64",
    "machine": "x86_64", "target": "debian-12",
}
PLAIN = f"yuneta-agent-{VERSION}-1-amd64.deb"
NODE = f"yuneta-agent-{VERSION}-1-amd64-debian-12.deb"

FAKE_BUILDER = """#!/bin/sh
echo builder >> {log}
if [ -f {fail} ]; then
    exit 3
fi
mkdir -p dist build/deb/amd64/yuneta-agent-{version}-1-amd64
echo payload > build/deb/amd64/yuneta-agent-{version}-1-amd64/file
echo package-bytes > dist/yuneta-agent-{version}-1-amd64.deb
"""


def git(base, *args):
    subprocess.run(
        ["git", "-C", str(base), "-c", "user.name=test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"] + list(args),
        check=True, capture_output=True,
    )


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A source tree at the tag of its YUNETA_VERSION, clean, with the release configuration."""
    base = tmp_path / "yunetas"
    log = tmp_path / "calls.log"
    fail = tmp_path / "builder-fails"
    (base / "kernel" / "c" / "linux-ext-libs").mkdir(parents=True)
    (base / "kernel" / "c" / "linux-ext-libs" / "configure-libs.sh").write_text('VERSION="1.5"\n')
    (base / "kernel" / "c" / "linux-ext-libs" / "VERSION_INSTALLED.txt").write_text("1.5\n")
    (base / "YUNETA_VERSION").write_text(f"YUNETA_VERSION={VERSION}\n")
    (base / "RELEASE").write_text("1\n")
    (base / ".config").write_text(RELEASE_CONFIG)
    (base / ".gitignore").write_text(".config\nVERSION_INSTALLED.txt\npackages/deb/dist/\npackages/deb/build/\n")
    pkg = base / "packages" / "deb"
    pkg.mkdir(parents=True)
    builder = pkg / "AMD64.sh"
    builder.write_text(FAKE_BUILDER.format(log=log, fail=fail, version=VERSION))
    builder.chmod(0o755)
    git(base, "init", "-q")
    git(base, "add", "-A")
    git(base, "commit", "-q", "-m", "tree")
    git(base, "tag", VERSION)

    calls = []
    real_build = m.build_sdk_from_scratch

    def build_sdk_from_scratch(jobs):
        calls.append("build")
        with open(log, "a") as f:
            f.write("build\n")

    monkeypatch.setattr(m, "YUNETAS_BASE", str(base))
    monkeypatch.setattr(m, "package_target", lambda: dict(TARGET))
    monkeypatch.setattr(m, "release_config_text", lambda: RELEASE_CONFIG)
    monkeypatch.setattr(m, "build_sdk_from_scratch", build_sdk_from_scratch)
    monkeypatch.setattr(m, "PACKAGE_TOOL", {"deb": "sh", "rpm": "sh"})
    monkeypatch.setattr(m, "PACKAGE_PAYLOAD_SYSTEM_DIRS", [])
    monkeypatch.setattr(m, "free_bytes", lambda path: 10 ** 12)
    monkeypatch.setattr(m, "report_stale_agents", lambda: None)
    monkeypatch.setattr(m, "load_registered_projects", lambda: [])
    monkeypatch.setattr(m, "final_messages", [])
    store = tmp_path / "store"
    monkeypatch.setattr(m, "STORE_DIR", str(store))
    monkeypatch.setattr(m, "is_development_machine", lambda: False)
    monkeypatch.setattr(m, "installed_package_version", lambda fmt: "")
    monkeypatch.setattr(m, "package_file_version", lambda fmt, path: "")
    return {"base": base, "dist": pkg / "dist", "log": log, "fail": fail, "calls": calls,
            "store": store, "real_build": real_build}


def calls(tree):
    if not tree["log"].exists():
        return []
    return tree["log"].read_text().split()


def run(*args):
    return runner.invoke(m.app, ["package"] + list(args))


def out(r):
    """The output on one line: rich wraps it at the width of the terminal."""
    return " ".join(r.output.split())


#
#   The target and the names
#
def test_target_of_debian_12_on_x86_64():
    t = m.package_target({"ID": "debian", "VERSION_ID": "12"}, "x86_64")
    assert t == TARGET


def test_target_of_ubuntu_on_riscv64():
    t = m.package_target({"ID": "ubuntu", "ID_LIKE": "debian", "VERSION_ID": "24.04"}, "riscv64")
    assert (t["format"], t["script"], t["arch"], t["target"]) == ("deb", "RISCV64.sh", "riscv64", "ubuntu-24.04")


def test_target_of_rocky_is_an_rpm():
    t = m.package_target({"ID": "rocky", "ID_LIKE": "rhel centos fedora", "VERSION_ID": "9.6"}, "x86_64")
    assert (t["format"], t["script"], t["arch"], t["target"]) == ("rpm", "x86_64.sh", "x86_64", "rocky-9.6")


@pytest.mark.parametrize("os_release, machine", [
    ({"ID": "arch"}, "x86_64"),                                 # no builder for the family
    ({"ID": "debian", "VERSION_ID": "13"}, "aarch64"),          # no .deb builder for the arch
    ({"ID": "debian"}, "x86_64"),                               # sid: no VERSION_ID
    ({"ID": "debian", "VERSION_ID": "13 x"}, "x86_64"),         # a VERSION_ID that cannot be a name
])
def test_no_target(os_release, machine):
    assert isinstance(m.package_target(os_release, machine), str)


def test_os_release_values_are_unquoted(tmp_path, monkeypatch):
    path = tmp_path / "os-release"
    path.write_text('PRETTY_NAME="Rocky Linux 9.6"\nID="rocky"\nID_LIKE="rhel centos fedora"\nVERSION_ID=9.6\n')
    monkeypatch.setattr(m, "OS_RELEASE_FILES", [str(tmp_path / "missing"), str(path)])
    osr = m.read_os_release()
    assert (osr["ID"], osr["ID_LIKE"], osr["VERSION_ID"]) == ("rocky", "rhel centos fedora", "9.6")


def test_node_names_carry_the_target():
    rpm = {"format": "rpm", "arch": "x86_64", "target": "rocky-9.6"}
    assert m.node_package_name(PLAIN, TARGET) == NODE
    assert m.node_package_name("yuneta-agent-7.40.1-1.el9.x86_64.rpm", rpm) == \
        "yuneta-agent-7.40.1-1.el9.x86_64-rocky-9.6.rpm"


def test_plain_and_node_names_never_match_each_other():
    import fnmatch
    rpm = {"format": "rpm", "arch": "x86_64", "target": "rocky-9.6"}
    plain, node = m.package_patterns(TARGET, VERSION, "1")
    assert [fnmatch.fnmatchcase(PLAIN, p) for p in plain] == [True]
    assert not any(fnmatch.fnmatchcase(NODE, p) for p in plain)
    assert [fnmatch.fnmatchcase(NODE, p) for p in node] == [True]
    assert not any(fnmatch.fnmatchcase(PLAIN, p) for p in node)
    plain, node = m.package_patterns(rpm, VERSION, "1")
    assert any(fnmatch.fnmatchcase("yuneta-agent-7.40.1-1.el9.x86_64.rpm", p) for p in plain)
    assert not any(fnmatch.fnmatchcase("yuneta-agent-7.40.1-10.el9.x86_64.rpm", p) for p in plain)
    assert any(fnmatch.fnmatchcase("yuneta-agent-7.40.1-1.el9.x86_64-rocky-9.6.rpm", p) for p in node)
    assert not any(fnmatch.fnmatchcase("yuneta-agent-7.40.1-1.el9.x86_64-rocky-9.6.rpm", p) for p in plain)


def test_config_differences():
    release = "CONFIG_A=y\n# CONFIG_B is not set\nCONFIG_S=\"x\"\n"
    assert m.config_differences(release, release) == []
    assert m.config_differences("CONFIG_A=y\nCONFIG_S=\"x\"\n", release) == []     # absent is n
    assert m.config_differences("CONFIG_A=y\nCONFIG_B=y\nCONFIG_S=\"y\"\n", release) == [
        ("CONFIG_B", "y", "n"), ("CONFIG_S", '"y"', '"x"'),
    ]


#
#   The gates
#
def test_dry_run_builds_nothing(tree):
    r = run("-n")
    assert r.exit_code == 0, r.output
    assert "dry-run" in out(r)
    assert calls(tree) == []


def test_refused_when_head_is_not_the_tag(tree):
    (tree["base"] / "new").write_text("x")
    git(tree["base"], "add", "new")
    git(tree["base"], "commit", "-q", "-m", "after the tag")
    r = run("-y")
    assert r.exit_code == 1
    assert f"HEAD is not the tag {VERSION}" in out(r)
    assert calls(tree) == []


def test_refused_when_the_tree_is_not_clean(tree):
    (tree["base"] / "RELEASE").write_text("2\n")
    (tree["base"] / "untracked").write_text("x")
    r = run("-y")
    assert r.exit_code == 1
    assert "the tree is not clean" in out(r)
    assert "RELEASE" in out(r) and "untracked" in out(r)
    assert calls(tree) == []


def test_refused_with_another_configuration(tree):
    (tree["base"] / ".config").write_text(RELEASE_CONFIG + "CONFIG_DEBUG_TRACK_MEMORY=y\n")
    r = run("-y")
    assert r.exit_code == 1
    assert "CONFIG_DEBUG_TRACK_MEMORY: y here, n in the release" in out(r)
    assert calls(tree) == []


def test_the_advice_keeps_the_copy_out_of_the_tree(tree):
    """Up to 1.0.9 the advice was `cp .config .config.mine`: the copy made the
    tree not clean, and the next run refused for that."""
    (tree["base"] / ".config").write_text(RELEASE_CONFIG + "CONFIG_DEBUG_TRACK_MEMORY=y\n")
    r = run("-y")
    text = " ".join(out(r).split())
    assert "cp .config ~/yunetas.config.mine && yunetas menuconfig --defaults" in text
    assert "cp .config .config.mine" not in text


def test_refused_with_old_external_libraries(tree):
    (tree["base"] / "kernel" / "c" / "linux-ext-libs" / "VERSION_INSTALLED.txt").write_text("1.4\n")
    r = run("-y")
    assert r.exit_code == 1
    assert "linux-ext-libs is out of date" in out(r)
    assert calls(tree) == []


def test_refused_without_disk(tree, monkeypatch):
    monkeypatch.setattr(m, "free_bytes", lambda path: 0)
    (tree["base"] / "outputs").mkdir()
    (tree["base"] / "outputs" / "lib.a").write_bytes(b"x" * 1000)
    r = run("-y")
    assert r.exit_code == 1
    assert "a package needs about" in out(r)
    assert calls(tree) == []


def test_refused_without_sources(tree):
    subprocess.run(["rm", "-rf", str(tree["base"] / ".git")], check=True)
    r = run("-y")
    assert r.exit_code == 1
    assert "holds no sources" in out(r)


def test_no_answer_builds_nothing(tree):
    r = runner.invoke(m.app, ["package"], input="n\n")
    assert r.exit_code == 1
    assert calls(tree) == []


#
#   The package
#
def test_package_named_with_its_target_and_its_sha256(tree):
    r = run("-y")
    assert r.exit_code == 0, r.output
    assert calls(tree) == ["build", "builder"]
    dist = tree["dist"]
    assert not (dist / PLAIN).exists()
    data = (dist / NODE).read_bytes()
    assert data == b"package-bytes\n"
    assert (dist / (NODE + ".sha256")).read_text() == f"{hashlib.sha256(data).hexdigest()}  {NODE}\n"
    assert not (tree["base"] / "packages" / "deb" / "build" / "deb" / "amd64" /
                f"yuneta-agent-{VERSION}-1-amd64").exists()
    # and a copy in the store of packages of the node, with the same .sha256
    store = tree["store"]
    assert (store / NODE).read_bytes() == data
    assert (store / (NODE + ".sha256")).read_text() == f"{hashlib.sha256(data).hexdigest()}  {NODE}\n"
    assert sorted(os.listdir(store)) == [NODE, NODE + ".sha256"]


def test_its_build_keeps_the_config_as_init_does(tree, monkeypatch, capsys):
    """After `yunetas package`, build and test go on telling a changed .config."""
    base = tree["base"]
    copy = base / m.sdk_config.INIT_COPY
    copy.parent.mkdir(parents=True)
    copy.write_text("CONFIG_A=n\n")
    steps = []

    def configure(directories):
        steps.append("cmake")
        copy.unlink()           # the build directory is made again
        return []

    monkeypatch.setattr(m, "setup_yuneta_environment", lambda full: None)
    monkeypatch.setattr(m, "process_directories", configure)
    monkeypatch.setattr(m, "process_build_command", lambda *a, **k: steps.append("make"))
    tree["real_build"](4)
    assert steps == ["cmake", "make"]
    assert copy.read_text() == RELEASE_CONFIG
    assert m.config_changed_since_init() == []
    (base / ".config").write_text("CONFIG_A=n\n")
    assert m.config_changed_since_init() != []


def test_the_store_keeps_the_new_package_alone(tree):
    """No version is installed (the fake says none): the store removes the old packages."""
    store = tree["store"]
    store.mkdir()
    old = "yuneta-agent-7.39.8-1-amd64-debian-12.deb"
    (store / old).write_text("old")
    (store / (old + ".sha256")).write_text("x")
    r = run("-y")
    assert r.exit_code == 0, r.output
    assert sorted(os.listdir(store)) == [NODE, NODE + ".sha256"]


def test_no_copy_in_the_store_on_a_development_machine(tree, monkeypatch):
    monkeypatch.setattr(m, "is_development_machine", lambda: True)
    r = run("-y")
    assert r.exit_code == 0, r.output
    assert "development machine" in out(r)
    assert not tree["store"].exists()
    assert (tree["dist"] / NODE).exists()


def test_a_store_that_cannot_be_written_fails(tree):
    tree["store"].write_text("a file where the store goes")
    r = run("-y")
    assert r.exit_code == 1
    assert "cannot put" in out(r)
    assert (tree["dist"] / NODE).exists()


def test_one_package_per_version_release(tree):
    assert run("-y").exit_code == 0
    first = (tree["dist"] / NODE).stat().st_mtime_ns
    r = run("-y")
    assert r.exit_code == 0, r.output
    assert "Nothing to do" in out(r)
    assert calls(tree) == ["build", "builder"]
    assert (tree["dist"] / NODE).stat().st_mtime_ns == first


def test_refused_over_a_package_with_the_builders_name(tree):
    tree["dist"].mkdir()
    (tree["dist"] / PLAIN).write_text("made by hand")
    r = run("-y")
    assert r.exit_code == 1
    assert "did not make" in out(r)
    assert (tree["dist"] / PLAIN).read_text() == "made by hand"
    assert calls(tree) == []


def test_failed_builder_leaves_no_package(tree):
    tree["fail"].write_text("")
    r = run("-y")
    assert r.exit_code == 4
    assert "the builder failed" in out(r)
    assert not (tree["dist"] / NODE).exists()


def test_an_sdk_that_does_not_build_has_an_exit_code_of_its_own(tree, monkeypatch):
    def fails(jobs):
        raise m.typer.Exit(code=1)

    monkeypatch.setattr(m, "build_sdk_from_scratch", fails)
    r = run("-y")
    assert r.exit_code == 3
    assert "the SDK did not build" in out(r)
    assert calls(tree) == []


def test_old_packages_of_the_target_are_pruned(tree):
    dist = tree["dist"]
    dist.mkdir()
    old = [f"yuneta-agent-7.39.{n}-1-amd64-debian-12.deb" for n in (8, 9)]
    others = [
        "yuneta-agent-7.39.0-1-amd64-debian-13.deb",    # another target
        "yuneta-agent-7.39.0-1-amd64.deb",              # the builder's own name
    ]
    for age, name in enumerate(old + others):
        (dist / name).write_text(name)
        (dist / (name + ".sha256")).write_text(name)
        os.utime(dist / name, (1000 + age, 1000 + age))
    r = run("-y", "--keep", "2")
    assert r.exit_code == 0, r.output
    left = sorted(os.listdir(dist))
    assert NODE in left and old[1] in left
    assert old[0] not in left and old[0] + ".sha256" not in left
    for name in others:
        assert name in left and name + ".sha256" in left

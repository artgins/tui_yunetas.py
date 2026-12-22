#
#   Tests of `yunetas publish-gui`, `rollback-gui`, `delete-gui` and
#   `list-guis`
#
#   The bundle is made for real, in a temporary directory. The agent is not
#   reached: run_ycommand() is replaced by a fake that records each command
#   and, for an upload-gui, reads the part that $$(<file>) names while the
#   file still exists, as ycommand does.
#
#       python -m pytest tests
#
import hashlib
import io
import json
import os
import re
import tarfile

import pytest
from typer.testing import CliRunner

from yunetas import main
from yunetas import spa_bundle


#
#   The rules of the agent
#
@pytest.mark.parametrize("fqdn", [
    "app.example.com",
    "a",
    "x-1.example.com",
    "a" * 200,
])
def test_fqdn_taken(fqdn):
    assert spa_bundle.fqdn_problem(fqdn) is None


@pytest.mark.parametrize("fqdn", [
    "",
    "a" * 201,
    ".app.example.com",
    "-app.example.com",
    "app.example.com.",
    "app..example.com",
    "App.example.com",
    "app.example.com/x",
    "app example.com",
    "app_example.com",
    "app.exámple.com",
])
def test_fqdn_refused(fqdn):
    assert spa_bundle.fqdn_problem(fqdn)


def make_dist(root):
    dist = root / "dist"
    (dist / "assets" / "img").mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (dist / "assets" / "img" / "logo.svg").write_text("<svg/>")
    (dist / ".well-known").mkdir()
    (dist / ".well-known" / "x.txt").write_text("x")
    return dist


def test_dist_entries_sorted_and_no_link_followed(tmp_path):
    dist = make_dist(tmp_path)
    files, problems = spa_bundle.dist_entries(str(dist))
    assert problems == []
    assert files == [
        ".well-known", "assets", "index.html",
        ".well-known/x.txt",
        "assets/app.js", "assets/img",
        "assets/img/logo.svg",
    ]


def test_dist_entries_refuse_a_link_and_a_fifo(tmp_path):
    dist = make_dist(tmp_path)
    outside = tmp_path / "secret"
    outside.write_text("secret")
    (dist / "assets" / "link").symlink_to(outside)
    (dist / "dirlink").symlink_to(dist / "assets")
    os.mkfifo(dist / "fifo")
    files, problems = spa_bundle.dist_entries(str(dist))
    assert sorted(p.split(":")[0] for p in problems) == ["assets/link", "dirlink", "fifo"]
    assert "assets/link" not in files
    assert not any(f.startswith("dirlink") for f in files)


def test_dist_entries_exclude(tmp_path):
    dist = make_dist(tmp_path)
    (dist / "assets" / "app.js.map").write_text("{}")
    (dist / "index.html.map").write_text("{}")
    (dist / "assets" / "img" / "old").mkdir()
    (dist / "assets" / "img" / "old" / "a.svg").write_text("<svg/>")
    (dist / "assets" / "img" / "old" / "link").symlink_to("/etc/passwd")
    excluded = []
    files, problems = spa_bundle.dist_entries(str(dist), ["*.map", "assets/img/old"], excluded)
    assert problems == []      # the link is in what is left out
    assert sorted(excluded) == ["assets/app.js.map", "assets/img/old", "index.html.map"]
    assert not any(f.endswith(".map") or f.startswith("assets/img/old") for f in files)
    assert "assets/img/logo.svg" in files


def test_dist_entries_refuse_what_is_hidden(tmp_path):
    dist = make_dist(tmp_path)
    (dist / ".env").write_text("PASSWORD=x")
    (dist / ".git").mkdir()
    (dist / ".git" / "config").write_text("x")
    (dist / "assets" / ".cache").mkdir()
    (dist / "assets" / ".cache" / "a").write_text("x")
    (dist / ".well-known" / ".secret").write_text("x")
    (dist / "assets" / ".well-known").mkdir()           # only the one at the top is of the web
    files, problems = spa_bundle.dist_entries(str(dist))
    assert sorted(p.split(":")[0] for p in problems) == [
        ".env", ".git", ".well-known/.secret", "assets/.cache", "assets/.well-known"]
    assert ".well-known/x.txt" in files
    assert not any("secret" in f or ".git" in f or ".env" in f or ".cache" in f for f in files)

    excluded = []
    files, problems = spa_bundle.dist_entries(
        str(dist), [".env", ".git", ".cache", ".secret", "assets/.well-known"], excluded)
    assert problems == [] and len(excluded) == 5
    files, problems = spa_bundle.dist_entries(str(dist), hidden=True)
    assert problems == []
    assert ".env" in files and ".git/config" in files


def test_bundle_holds_the_files_with_no_owner(tmp_path):
    dist = make_dist(tmp_path)
    files, _ = spa_bundle.dist_entries(str(dist))
    bundle = tmp_path / "b.tar.gz"
    spa_bundle.make_bundle(str(dist), files, str(bundle))
    with tarfile.open(bundle) as tar:
        members = tar.getmembers()
        assert sorted(m.name for m in members) == sorted(files)
        assert all(m.uid == 0 and m.gid == 0 and m.uname == "" and m.gname == "" for m in members)
        assert tar.extractfile("assets/img/logo.svg").read() == b"<svg/>"


@pytest.mark.parametrize("size, part, offsets", [
    (0, 10, []),
    (1, 10, [0]),
    (10, 10, [0]),
    (11, 10, [0, 10]),
    (30, 10, [0, 10, 20]),
])
def test_part_offsets(size, part, offsets):
    assert spa_bundle.part_offsets(size, part) == offsets


def test_parts_rebuild_the_bundle(tmp_path):
    bundle = tmp_path / "b"
    data = os.urandom(25)
    bundle.write_bytes(data)
    out = b""
    for i, offset in enumerate(spa_bundle.part_offsets(len(data), 10)):
        part = tmp_path / ("p%d" % i)
        n = spa_bundle.write_part(str(bundle), offset, 10, str(part))
        assert n == len(part.read_bytes())
        out += part.read_bytes()
    assert out == data


#
#   A fake agent
#
UPLOAD_RE = re.compile(
    r"^upload-gui fqdn=(\S+) sha256=([0-9a-f]{64}) size=(\d+) offset=(\d+) content64=\$\$\((.+)\)$"
)


class FakeAgent:
    def __init__(self, fail_at=None, list_answer=None, delete_answer=None,
                 fail_answer="ERROR -1: yuneta_agent^x: upload-gui: cannot write"):
        self.asked = []
        self.parts = []
        self.dry = []
        self.fail_at = fail_at
        self.fail_answer = fail_answer
        self.left = []          # the parts on disk at each upload-gui
        self.list_answer = list_answer
        self.delete_answer = delete_answer

    def run_ycommand(self, ycommand, url, cmd_str, dry_run=False, timeout=300, echo_output=True):
        self.asked.append(cmd_str)
        self.dry.append(dry_run)
        if dry_run:
            return True, ""
        m = UPLOAD_RE.match(cmd_str)
        if m:
            fqdn, sha, size, offset, path = m.groups()
            data = open(path, "rb").read()
            self.left.append(sorted(n for n in os.listdir(os.path.dirname(path)) if n.startswith("part")))
            self.parts.append((int(offset), data))
            if len(self.parts) == self.fail_at:
                return False, self.fail_answer
            received = int(offset) + len(data)
            if received < int(size):
                return True, '{"received": %d}\nyuneta_agent^x: upload-gui %s: %d of %s bytes' % (
                    received, fqdn, received, size)
            return True, "yuneta_agent^x: upload-gui %s: in place, the old one kept (rollback-gui)" % fqdn
        if cmd_str.startswith("rollback-gui"):
            return True, "yuneta_agent^x: rollback-gui app.example.com: the previous version in place"
        if cmd_str == "list-guis":
            return True, json.dumps(self.list_answer or []) + "\nyuneta_agent^x: N SPAs"
        if cmd_str.startswith("delete-gui"):
            if self.delete_answer:
                return self.delete_answer
            return True, ('{"fqdn": "app.example.com"}\nyuneta_agent^x: delete-gui app.example.com: '
                          'removed the SPA, 2 previous versions')
        return True, ""


@pytest.fixture
def agent(monkeypatch):
    def make(**kw):
        fake = FakeAgent(**kw)
        monkeypatch.setattr(main, "run_ycommand", fake.run_ycommand)
        monkeypatch.setattr(main, "ycommand_path", lambda: "/usr/bin/true")
        return fake
    return make


def big_dist(tmp_path, nbytes):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html></html>")
    (dist / "blob.bin").write_bytes(os.urandom(nbytes))     # random: gzip cannot shrink it
    return dist


def publish(dist, *args, input=None):
    return CliRunner().invoke(main.app, ["publish-gui", str(dist), "--fqdn", "app.example.com", *args],
                              input=input)


def test_publish_in_parts(tmp_path, agent):
    fake = agent()
    dist = big_dist(tmp_path, 2 * 1024 * 1024 + 1000)
    res = publish(dist, "-y", "--part-size", "1")
    assert res.exit_code == 0, res.output
    assert [o for o, _ in fake.parts] == [0, 1024 * 1024, 2 * 1024 * 1024]
    whole = b"".join(d for _, d in fake.parts)
    m = UPLOAD_RE.match(fake.asked[0])
    assert hashlib.sha256(whole).hexdigest() == m.group(2)
    assert len(whole) == int(m.group(3))
    with tarfile.open(fileobj=io.BytesIO(whole)) as tar:
        assert sorted(tar.getnames()) == ["blob.bin", "index.html"]
    assert "in place" in res.output
    assert not os.path.exists(os.path.dirname(m.group(5)))     # the temporary directory is gone
    assert fake.left == [["part-0001"], ["part-0002"], ["part-0003"]]      # one part on disk at a time


def test_publish_stops_at_the_part_that_fails(tmp_path, agent):
    fake = agent(fail_at=2)
    dist = big_dist(tmp_path, 3 * 1024 * 1024)
    res = publish(dist, "-y", "--part-size", "1")
    assert res.exit_code == 1
    assert len(fake.asked) == 2
    assert "failed at part 2 of 4" in res.output
    assert "did not change" in res.output


def test_the_last_part_refused_leaves_the_spa_as_it_was(tmp_path, agent):
    """The errors that the agent answers are from before the exchange."""
    agent(fail_at=2, fail_answer="\033[41mERROR -1: yuneta_agent^x: upload-gui: another sha256\033[0m")
    dist = big_dist(tmp_path, 1024 * 1024 + 1000)
    res = publish(dist, "-y", "--part-size", "1")
    assert res.exit_code == 1
    assert "failed at part 2 of 2" in res.output
    assert "did not change" in res.output


def test_the_last_part_with_no_answer_can_be_in_place(tmp_path, agent):
    """A timeout, or the connection lost: the agent can have exchanged the SPA."""
    agent(fail_at=2, fail_answer="")
    dist = big_dist(tmp_path, 1024 * 1024 + 1000)
    res = publish(dist, "-y", "--part-size", "1")
    assert res.exit_code == 1
    said = " ".join(res.output.split())
    assert "can be in place already" in said
    assert "yunetas list-guis" in said
    assert "did not change" not in said


def test_publish_refuses_a_hidden_file_before_sending(tmp_path, agent):
    fake = agent()
    dist = make_dist(tmp_path)
    (dist / ".env").write_text("PASSWORD=x")
    res = publish(dist, "-y")
    assert res.exit_code == 1
    said = " ".join(res.output.split())
    assert ".env: hidden" in said and "--exclude '.env'" in said and "--hidden" in said
    assert fake.asked == []
    res = publish(dist, "-y", "--hidden")
    assert res.exit_code == 0, res.output
    with tarfile.open(fileobj=io.BytesIO(fake.parts[0][1])) as tar:
        assert ".env" in tar.getnames()


def test_publish_refuses_a_link_before_sending(tmp_path, agent):
    fake = agent()
    dist = make_dist(tmp_path)
    (dist / "x").symlink_to("/etc/passwd")
    res = publish(dist, "-y")
    assert res.exit_code == 1
    assert "symbolic link" in res.output
    assert fake.asked == []


def test_publish_refuses_a_bad_fqdn(tmp_path, agent):
    fake = agent()
    dist = make_dist(tmp_path)
    res = CliRunner().invoke(main.app, ["publish-gui", str(dist), "--fqdn", "../etc", "-y"])
    assert res.exit_code == 1
    assert fake.asked == []


def test_publish_refuses_a_directory_with_no_file(tmp_path, agent):
    fake = agent()
    (tmp_path / "dist" / "empty").mkdir(parents=True)
    res = publish(tmp_path / "dist", "-y")
    assert res.exit_code == 1
    assert "no file" in res.output
    assert fake.asked == []


def test_publish_exclude(tmp_path, agent):
    fake = agent()
    dist = make_dist(tmp_path)
    (dist / "assets" / "app.js.map").write_text("{}")
    res = publish(dist, "-y", "--exclude", "*.map", "-x", ".well-known")
    assert res.exit_code == 0, res.output
    whole = b"".join(d for _, d in fake.parts)
    with tarfile.open(fileobj=io.BytesIO(whole)) as tar:
        names = tar.getnames()
    assert "assets/app.js" in names
    assert not any(n.endswith(".map") or n.startswith(".well-known") for n in names)
    assert "2 entries left out by --exclude" in " ".join(res.output.split())


def test_publish_asks_and_a_no_sends_nothing(tmp_path, agent):
    fake = agent()
    dist = make_dist(tmp_path)
    res = publish(dist, input="n\n")
    assert res.exit_code == 1
    assert "nothing was sent" in res.output
    assert fake.asked == []


def test_publish_dry_run_asks_nothing_and_runs_nothing(tmp_path, agent):
    fake = agent()
    dist = make_dist(tmp_path)
    res = publish(dist, "-n")
    assert res.exit_code == 0, res.output
    assert len(fake.asked) == 1 and fake.dry == [True]
    assert "nothing was sent" in res.output


def test_rollback(agent):
    fake = agent()
    res = CliRunner().invoke(main.app, ["rollback-gui", "--fqdn", "app.example.com", "-y"])
    assert res.exit_code == 0, res.output
    assert fake.asked == ["rollback-gui fqdn=app.example.com"]
    assert "previous version in place" in res.output


def test_list_guis(agent):
    agent(list_answer=[
        {"fqdn": "b.example.com", "mtime": 1700000000, "previous": 2, "uploading": 0},
        {"fqdn": "a.example.com", "mtime": 1700000000, "previous": 0, "uploading": 2048},
    ])
    res = CliRunner().invoke(main.app, ["list-guis"])
    assert res.exit_code == 0, res.output
    lines = [line.strip() for line in res.output.splitlines() if "example.com" in line]
    assert lines[0].startswith("a.example.com") and "uploading 2.0 KiB" in lines[0]
    assert lines[1].startswith("b.example.com") and "previous 2" in lines[1]
    assert "served" not in res.output       # an agent before 7.34.50 does not say it


def test_list_guis_served_by(agent):
    agent(list_answer=[
        {"fqdn": "app.example.com", "mtime": 1700000000, "previous": 1, "uploading": 0,
         "served_by": [{"name": "conf.d/app.conf", "root": "/yuneta/gui/app.example.com"},
                       {"name": "conf.d/app.conf", "root": "/yuneta/gui/app.example.com/img/"}]},
        {"fqdn": "backups", "mtime": 1700000000, "previous": 0, "uploading": 0, "served_by": []},
    ])
    res = CliRunner().invoke(main.app, ["list-guis"])
    assert res.exit_code == 0, res.output
    lines = [line.strip() for line in res.output.splitlines() if line.strip()]
    assert lines[0].startswith("app.example.com") and lines[0].endswith("served by conf.d/app.conf")
    assert lines[1].startswith("backups") and lines[1].endswith("not served by the web server")


def test_delete_shows_the_spa_asks_and_deletes(agent):
    fake = agent(list_answer=[
        {"fqdn": "app.example.com", "mtime": 1700000000, "previous": 2, "uploading": 0, "served_by": []},
    ])
    res = CliRunner().invoke(main.app, ["delete-gui", "--fqdn", "app.example.com"], input="y\n")
    assert res.exit_code == 0, res.output
    assert fake.asked == ["list-guis", "delete-gui fqdn=app.example.com"]
    assert "previous 2, not served by the web server" in " ".join(res.output.split())
    assert "removed the SPA" in res.output


def test_delete_a_no_deletes_nothing(agent):
    fake = agent(list_answer=[])
    res = CliRunner().invoke(main.app, ["delete-gui", "--fqdn", "app.example.com"], input="n\n")
    assert res.exit_code == 1
    assert fake.asked == ["list-guis"]
    assert "does not show app.example.com" in res.output
    assert "nothing changed" in res.output


def test_delete_force_and_dry_run(agent):
    fake = agent(list_answer=[])
    res = CliRunner().invoke(main.app, ["delete-gui", "--fqdn", "app.example.com", "--force", "-n"])
    assert res.exit_code == 0, res.output
    assert fake.asked == ["list-guis", "delete-gui fqdn=app.example.com force=1"]
    assert fake.dry == [False, True]        # list-guis reads, the delete is not run


def test_delete_refused_while_served(agent):
    agent(list_answer=[], delete_answer=(
        False, "ERROR -1: yuneta_agent^x: delete-gui app.example.com: the web server serves it: "
               "[...]. Delete its vhost first (delete-webserver-conf), or force=1"))
    res = CliRunner().invoke(main.app, ["delete-gui", "--fqdn", "app.example.com", "-y"])
    assert res.exit_code == 1
    assert "or give --force" in res.output


def test_delete_refuses_a_bad_fqdn(agent):
    fake = agent()
    res = CliRunner().invoke(main.app, ["delete-gui", "--fqdn", "../etc", "-y"])
    assert res.exit_code == 1
    assert fake.asked == []


def test_an_old_agent_is_named(monkeypatch):
    def old_agent(ycommand, url, cmd_str, dry_run=False, timeout=300, echo_output=True):
        return False, "ERROR -1: C_AGENT^agent: command not available: 'list-guis'. Try 'help' command."
    monkeypatch.setattr(main, "run_ycommand", old_agent)
    monkeypatch.setattr(main, "ycommand_path", lambda: "/usr/bin/true")
    res = CliRunner().invoke(main.app, ["list-guis"])
    assert res.exit_code == 1
    assert "SDK 7.34.48 or newer" in res.output


def test_an_agent_without_delete_gui_is_named(monkeypatch):
    def agent_7_34_49(ycommand, url, cmd_str, dry_run=False, timeout=300, echo_output=True):
        if cmd_str == "list-guis":
            return True, "[]\nyuneta_agent^x: 0 SPAs"
        return False, "ERROR -1: C_AGENT^agent: command not available: 'delete-gui'. Try 'help' command."
    monkeypatch.setattr(main, "run_ycommand", agent_7_34_49)
    monkeypatch.setattr(main, "ycommand_path", lambda: "/usr/bin/true")
    res = CliRunner().invoke(main.app, ["delete-gui", "--fqdn", "app.example.com", "-y"])
    assert res.exit_code == 1
    assert "SDK 7.34.50 or newer" in res.output


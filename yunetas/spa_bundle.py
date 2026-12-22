# -*- coding: utf-8 -*-
"""
spa_bundle.py -- the bundle of a SPA for the command `upload-gui` of the
agent (SDK 7.34.48+): a tar.gz of the files of its dist/, the sha256 of that
file, and the parts it travels in.

The agent appends each part at its offset. When the last part arrives, it
checks the sha256 of the whole file, unpacks it with no owner and no mode of
the archive, refuses a bundle with a symbolic link, and exchanges the new
directory with the one in place in one step. What the agent would refuse is
checked here first, before anything travels: a fqdn that is not
[a-z0-9.-] of 200 bytes at most, a link or a special file in dist/, and a
bundle over 512 MiB. A hidden name is refused here only.

Stdlib only, like the agent tools.
"""

import fnmatch
import hashlib
import os
import stat
import tarfile

#   The limits of the agent: GUI_MAX_BYTES of c_agent.c, gui_fqdn_ok() of
#   webserver.c.
GUI_MAX_BYTES = 512 * 1024 * 1024
GUI_FQDN_MAX = 200
GUI_FQDN_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789.-")

#   Not the 9 of tarfile: with the dist/ of a SPA of 25 MB, 9 takes 2.3 s and
#   6 takes 0.65 s, for a bundle 1.2 % larger.
GZIP_LEVEL = 6


def fqdn_problem(fqdn):
    """
    Why the agent refuses this fqdn, or None when it takes it. The same rule
    as gui_fqdn_ok() of the agent.
    """
    if not fqdn or len(fqdn.encode("utf-8")) > GUI_FQDN_MAX:
        return "a fqdn of 1 to %d bytes" % GUI_FQDN_MAX
    if fqdn[0] in ".-" or fqdn[-1] == "." or ".." in fqdn:
        return "'%s': a dot or a dash first, a dot last, or '..'" % fqdn
    if not set(fqdn) <= GUI_FQDN_CHARS:
        return "'%s': a fqdn of [a-z0-9.-] only" % fqdn
    return None


def is_excluded(rel, excludes):
    """
    Does a pattern of `excludes` match `rel`, a path relative to dist/? A
    pattern of fnmatch matches the whole path ('assets/old') or the last
    name of it ('*.map' leaves out every source map, at any depth).
    """
    name = os.path.basename(rel)
    for pattern in excludes or ():
        if fnmatch.fnmatchcase(rel, pattern) or fnmatch.fnmatchcase(name, pattern):
            return True
    return False


#   What a site keeps in /.well-known is meant to be read (RFC 8615):
#   security.txt, assetlinks.json, the ACME challenges
WELL_KNOWN = ".well-known"


def hidden_problem(rel):
    return "%s: hidden, leave it out with --exclude '%s' or publish it with --hidden" % (
        rel, os.path.basename(rel))


def is_hidden(rel):
    """
    True when a name of `rel`, a path relative to dist/, starts with a dot.
    The directory .well-known at the top is not hidden; a hidden name in it is.
    """
    names = rel.split(os.sep)
    if names[0] == WELL_KNOWN:
        names = names[1:]
    return any(name.startswith(".") for name in names)


def dist_entries(dist, excludes=(), excluded=None, hidden=False):
    """
    (files, problems) of the directory `dist`: the paths of its regular
    files and directories relative to `dist`, sorted, and one line for each
    entry the agent refuses or tar cannot carry (a symbolic link, a socket,
    a fifo, a device). The walk does not follow links. An entry that a
    pattern of `excludes` matches (is_excluded()) is left out, a directory
    with all it holds, and its path goes to the list `excluded`. An entry
    that is_hidden() is a problem too, unless `hidden`: a .env or a .git/ is
    never of a SPA on purpose, and the web server gives it to anybody.
    """
    files = []
    problems = []
    for root, dirs, names in os.walk(dist, followlinks=False):
        kept_dirs = []
        for name in dirs:
            rel = os.path.relpath(os.path.join(root, name), dist)
            if is_excluded(rel, excludes):
                if excluded is not None:
                    excluded.append(rel)
            elif is_hidden(rel) and not hidden:
                problems.append(hidden_problem(rel))
            else:
                kept_dirs.append(name)
        dirs[:] = sorted(kept_dirs)
        for name in sorted(dirs + names):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, dist)
            if name in names and is_excluded(rel, excludes):
                if excluded is not None:
                    excluded.append(rel)
                continue
            if is_hidden(rel) and not hidden:
                problems.append(hidden_problem(rel))
                continue
            mode = os.lstat(path).st_mode
            if stat.S_ISLNK(mode):
                problems.append("%s: a symbolic link (the agent refuses a bundle with one)" % rel)
            elif stat.S_ISDIR(mode) or stat.S_ISREG(mode):
                files.append(rel)
            else:
                problems.append("%s: not a regular file nor a directory" % rel)
    return files, problems


def _no_owner(info):
    """Leave the owner out of the archive: the agent unpacks with none."""
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    return info


def make_bundle(dist, files, bundle_path):
    """
    Write `bundle_path`, a tar.gz of `files` (dist_entries()) with their
    paths relative to `dist`. A directory is added alone, its files one by
    one, so nothing outside `files` enters the archive.
    """
    with tarfile.open(bundle_path, "w:gz", compresslevel=GZIP_LEVEL) as tar:
        for rel in files:
            tar.add(os.path.join(dist, rel), arcname=rel, recursive=False, filter=_no_owner)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def size_text(n):
    """A size for a person: bytes, KiB or MiB."""
    if n < 1024:
        return "%d bytes" % n
    if n < 1024 * 1024:
        return "%.1f KiB" % (n / 1024)
    return "%.1f MiB" % (n / (1024 * 1024))


def part_offsets(size, part_size):
    """The offset of each part of a file of `size` bytes: 0, part_size, ..."""
    if size <= 0 or part_size <= 0:
        return []
    return list(range(0, size, part_size))


def write_part(bundle_path, offset, part_size, part_path):
    """Write the part of `bundle_path` that starts at `offset` to `part_path`."""
    with open(bundle_path, "rb") as src:
        src.seek(offset)
        data = src.read(part_size)
    with open(part_path, "wb") as dst:
        dst.write(data)
    return len(data)

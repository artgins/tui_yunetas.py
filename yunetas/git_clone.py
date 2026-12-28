#
#   git_clone.py
#
#   `yunetas clone-sdk` and `yunetas clone-project`: the sources of a node
#   that was installed from the .deb or the .rpm.
#
#   The package makes /yuneta/development/yunetas for its sparse SDK
#   (outputs/, outputs_ext/, tools/, .config), so `git clone` into it fails:
#   the directory exists and is not empty. clone-sdk puts the repository
#   INTO it, as the recipe "Turn a package node into a source node" of the
#   installation guide does by hand:
#
#       git init; git remote add origin <url>; git fetch --tags origin
#       git checkout -f <the tag of the installed version>   (or -B main origin/main)
#       git submodule update --init --recursive
#
#   `checkout -f` replaces the files that git tracks (tools/); with the tag of
#   the installed version they have the same content, and `git status` stays
#   empty. git does not track outputs/, outputs_ext/ and .config: they stay.
#   A fetch that fails leaves no .git behind, so the command can run again.
#
#   clone-project clones a project repository beside the SDK, in
#   /yuneta/development/projects/<name>, with its submodules. The caller
#   registers it.
#
#   Never hg. git never asks for a password (GIT_TERMINAL_PROMPT=0): the
#   credentials of a private repository are set up before (an ssh key,
#   `gh auth setup-git`).
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import os
import re
import shutil

from .git_pull import git_error, run_git

DEFAULT_SDK_URL = "https://github.com/artgins/yunetas.git"
VERSION_HEADER = os.path.join("outputs", "include", "yuneta_version.h")


def installed_sdk_version(base):
    """The YUNETA_VERSION of the version header of the package, or None."""
    try:
        with open(os.path.join(base, VERSION_HEADER), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    m = re.search(r'^#define\s+YUNETA_VERSION\s+"([^"]+)"', text, re.MULTILINE)
    if not m:
        return None
    return m.group(1)


def sdk_dir_state(base):
    """
    What `base` holds: "checkout" (a git repository), "sparse" (the SDK of a
    package: outputs/, no YUNETA_VERSION), "empty", "missing", or "other".
    """
    if not os.path.isdir(base):
        return "missing"
    if os.path.exists(os.path.join(base, ".git")):
        return "checkout"
    if not os.listdir(base):
        return "empty"
    if os.path.isdir(os.path.join(base, "outputs")) and \
            not os.path.isfile(os.path.join(base, "YUNETA_VERSION")):
        return "sparse"
    return "other"


def trust_repository(base):
    """
    Let this user run git in `base`, a directory of another user: the package
    gives it to yuneta, and a developer works there as a member of the group.
    git refuses it ("dubious ownership") unless the global configuration of
    the user names it in safe.directory. Answers (added, error).
    """
    if os.stat(base).st_uid == os.geteuid():
        return False, None
    path = os.path.realpath(base)
    _, out, _ = run_git("/", "config", "--global", "--get-all", "safe.directory")
    if any(line in ("*", path) for line in out.splitlines()):
        return False, None
    rc, _, err = run_git("/", "config", "--global", "--add", "safe.directory", path)
    if rc != 0:
        return False, git_error(rc, err, "cannot set safe.directory in the git configuration")
    return True, None


def clone_sdk(base, url, main):
    """
    Put the SDK repository into `base`. Answers a dict:

        status   "cloned" | "skipped" | "refused" | "failed",
        reason   why it was skipped, refused or failed (None otherwise),
        ref      the tag, or "main",
        differs  the lines of `git status --short` after a tag (files of the
                 package that are not those of the tag),
        trusted  True when `base` is another user's and this call added it to
                 safe.directory of the git configuration of this user.

    The output of git goes to the terminal as it comes.
    """
    result = {"status": None, "reason": None, "ref": None, "differs": [],
              "trusted": False}
    state = sdk_dir_state(base)
    if state == "checkout":
        result["status"] = "skipped"
        result["reason"] = "already a git checkout: yunetas pull updates it"
        return result
    if state == "missing":
        result["status"] = "refused"
        result["reason"] = f"{base} does not exist"
        return result
    if state == "other":
        result["status"] = "refused"
        result["reason"] = (f"{base} holds files and is not the sparse SDK of a package "
                            f"(outputs/ and no YUNETA_VERSION): nothing is changed there")
        return result

    if main:
        ref = "main"
    else:
        ref = installed_sdk_version(base)
        if ref is None:
            result["status"] = "refused"
            result["reason"] = (f"no version in {os.path.join(base, VERSION_HEADER)}: "
                                f"give --main to take origin/main")
            return result
    result["ref"] = ref

    def undo(why):
        # Nothing of the tree is checked out yet: remove the repository this
        # call made, so the next run starts from the sparse SDK again.
        shutil.rmtree(os.path.join(base, ".git"), ignore_errors=True)
        result["status"] = "failed"
        result["reason"] = why
        return result

    result["trusted"], err = trust_repository(base)
    if err:
        result["status"] = "failed"
        result["reason"] = err
        return result
    rc, _, err = run_git(base, "init", "-q")
    if rc != 0:
        return undo(git_error(rc, err, "git init failed"))
    rc, _, err = run_git(base, "remote", "add", "origin", url)
    if rc != 0:
        return undo(git_error(rc, err, "git remote add failed"))
    rc, _, _ = run_git(base, "fetch", "--tags", "origin", capture=False)
    if rc != 0:
        return undo(f"git fetch --tags origin exited {rc} (its output is above)")

    if main:
        rc, _, _ = run_git(base, "rev-parse", "-q", "--verify", "refs/remotes/origin/main")
        if rc != 0:
            return undo(f"{url} has no branch main")
        rc, _, err = run_git(base, "checkout", "-q", "-f", "-B", "main", "origin/main")
    else:
        rc, _, _ = run_git(base, "rev-parse", "-q", "--verify", f"refs/tags/{ref}")
        if rc != 0:
            return undo(f"{url} has no tag {ref}: give --main to take origin/main")
        rc, _, err = run_git(base, "checkout", "-q", "-f", ref)
    if rc != 0:
        return undo(git_error(rc, err, f"git checkout of {ref} failed"))

    rc, _, _ = run_git(base, "submodule", "update", "--init", "--recursive", capture=False)
    if rc != 0:
        result["status"] = "failed"
        result["reason"] = (f"git submodule update --init --recursive exited {rc} (its output is "
                            f"above). The tree is checked out: run it again in {base}")
        return result

    rc, out, err = run_git(base, "status", "--short")
    if rc != 0:
        result["status"] = "failed"
        result["reason"] = git_error(rc, err, "cannot read the state of the tree")
        return result
    result["differs"] = [line for line in out.splitlines() if line.strip()]
    result["status"] = "cloned"
    return result


def project_name_of(url):
    """The name of a repository from its url: .../myapp.git and host:myapp are myapp."""
    tail = url.rstrip("/").split("/")[-1]
    tail = tail.split(":")[-1]
    if tail.endswith(".git"):
        tail = tail[:-len(".git")]
    return tail


def same_repository(a, b):
    """True when two urls name the same repository (a trailing .git or / apart)."""
    def norm(u):
        u = u.strip().rstrip("/")
        if u.endswith(".git"):
            u = u[:-len(".git")]
        return u
    return norm(a) == norm(b)


def clone_project(url, dest):
    """
    Clone a project repository into `dest`, with its submodules. Answers a
    dict: status "cloned" | "present" (already a clone of that url) |
    "refused" | "failed", and reason.
    """
    result = {"status": None, "reason": None}
    if os.path.exists(dest):
        if not os.path.exists(os.path.join(dest, ".git")):
            result["status"] = "refused"
            result["reason"] = f"{dest} exists and is not a git repository"
            return result
        rc, out, _ = run_git(dest, "remote", "get-url", "origin")
        if rc != 0 or not same_repository(out.strip(), url):
            have = out.strip() if rc == 0 else "no origin"
            result["status"] = "refused"
            result["reason"] = f"{dest} is a clone of another repository ({have})"
            return result
        result["status"] = "present"
        return result

    parent = os.path.dirname(dest)
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as e:
        result["status"] = "failed"
        result["reason"] = f"cannot make {parent}: {e.strerror}"
        return result
    rc, _, _ = run_git(parent, "clone", "--recurse-submodules", url, dest, capture=False)
    if rc != 0:
        result["status"] = "failed"
        result["reason"] = f"git clone exited {rc} (its output is above)"
        return result
    result["status"] = "cloned"
    return result

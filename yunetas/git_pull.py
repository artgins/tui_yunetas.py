#
#   git_pull.py
#
#   `yunetas pull`: bring the SDK checkout and the registered projects up to
#   date with their upstream. Fast-forward only, submodules included:
#
#       git pull --ff-only --recurse-submodules
#       git submodule update --init --recursive
#
#   The second step is what a bare `git pull` leaves undone: it moves the
#   pointers of the submodules (gobj-js, gobj-ui, yunos-js, tui_yunetas) and
#   leaves their trees on the old commits.
#
#   It refuses, and touches nothing, when a pull could lose or hide work:
#
#     - a change in a tracked file, of the repository or of a submodule;
#     - a detached HEAD (a node where build-package ran is at a tag);
#     - a branch with no upstream;
#     - a submodule at another commit than the one the repository records,
#       unless it is BEHIND it (a pull without --recurse-submodules leaves it
#       so, and the update brings it forward). One AHEAD of it holds commits
#       whose pointer was not committed, and the update would move it back.
#
#   Never hg: the Mercurial mirrors are the user's.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import os
import subprocess


def git_env():
    """The environment of every git call: git never waits for a password."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def run_git(path, *args, capture=True):
    """(returncode, stdout, stderr) of `git -C <path> <args>`."""
    try:
        r = subprocess.run(
            ["git", "-C", path] + list(args),
            capture_output=capture, text=True, env=git_env()
        )
    except OSError as e:
        return 127, "", f"cannot run git: {e.strerror}"
    return r.returncode, (r.stdout or ""), (r.stderr or "")


def git_error(rc, err, what):
    """One line that says why a git call failed."""
    text = err.strip().splitlines()
    if text:
        return f"{what}: {text[-1]}"
    return f"{what}: git exited {rc}"


def repo_top(path):
    """The top of the git work tree that holds `path`, or None."""
    if not os.path.isdir(path):
        return None
    rc, out, _ = run_git(path, "rev-parse", "--show-toplevel")
    if rc != 0:
        return None
    top = out.strip()
    if not top:
        return None
    return top


def head_commit(top):
    """The commit of HEAD, or None."""
    rc, out, _ = run_git(top, "rev-parse", "HEAD")
    if rc != 0:
        return None
    return out.strip()


def submodules_of(top):
    """
    ([(path, recorded, head, dirty)], None) for every initialized submodule,
    recursively, or (None, why). `recorded` is the commit the parent
    repository records, `head` the commit checked out, `dirty` whether it has
    changes in tracked files.
    """
    script = (
        'printf "%s\\t%s\\t%s\\t%s\\n" "$displaypath" "$sha1" '
        '"$(git rev-parse HEAD)" '
        '"$(git status --porcelain --untracked-files=no | wc -l)"'
    )
    rc, out, err = run_git(top, "submodule", "foreach", "--quiet", "--recursive", script)
    if rc != 0:
        return None, git_error(rc, err, "cannot read the submodules")
    subs = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        path, recorded, head, dirty = parts
        subs.append((path, recorded.strip(), head.strip(), dirty.strip() not in ("", "0")))
    return subs, None


def is_ancestor(path, older, newer):
    """
    True when `older` is an ancestor of `newer` in the repository at `path`,
    False when it is not, None when git cannot tell (a commit it does not have).
    """
    rc, _, _ = run_git(path, "merge-base", "--is-ancestor", older, newer)
    if rc == 0:
        return True
    if rc == 1:
        return False
    return None


def refusal(top):
    """Why `top` must not be pulled now, or None."""
    rc, out, err = run_git(
        top, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all"
    )
    if rc != 0:
        return git_error(rc, err, "cannot read the state of the tree")
    changed = [line for line in out.splitlines() if line.strip()]
    if changed:
        shown = ", ".join(line[3:] for line in changed[:3])
        more = f" and {len(changed) - 3} more" if len(changed) > 3 else ""
        return f"changes in tracked files ({shown}{more}): commit or stash them first"

    rc, out, _ = run_git(top, "symbolic-ref", "-q", "--short", "HEAD")
    if rc != 0:
        rc, tag, _ = run_git(top, "describe", "--tags", "--exact-match", "HEAD")
        at = f" (at the tag {tag.strip()})" if rc == 0 and tag.strip() else ""
        return f"HEAD is detached{at}: git checkout main, then pull"
    branch = out.strip()

    rc, _, _ = run_git(top, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if rc != 0:
        return f"the branch '{branch}' has no upstream: git branch --set-upstream-to=origin/{branch}"

    subs, why = submodules_of(top)
    if subs is None:
        return why
    for path, recorded, head, dirty in subs:
        sub_path = os.path.join(top, path)
        if dirty:
            return f"changes in tracked files of the submodule {path}: commit or stash them first"
        if recorded == head:
            continue
        if is_ancestor(sub_path, recorded, head):
            return (
                f"the submodule {path} is AHEAD of the commit the repository records: "
                f"commit its pointer (git add {path}) or move it back first"
            )
        behind = is_ancestor(sub_path, head, recorded)
        if behind is False:
            return (
                f"the submodule {path} is at a commit ({head[:9]}) that is neither before nor "
                f"after the one the repository records ({recorded[:9]})"
            )
    return None


def pull_repo(name, path):
    """
    Pull one repository. Answers a dict:

        name, path, top,
        status   "updated" | "up_to_date" | "skipped" | "refused" | "failed",
        reason   why it was skipped, refused or failed (None otherwise),
        before, after   commits of HEAD,
        commits  how many commits the pull brought,
        changed  the files that changed between before and after.

    The output of the pull itself goes to the terminal as it comes.
    """
    result = {
        "name": name, "path": path, "top": None, "status": None, "reason": None,
        "before": None, "after": None, "commits": 0, "changed": [],
    }
    top = repo_top(path)
    if top is None:
        result["status"] = "skipped"
        result["reason"] = "not a git checkout"
        return result
    result["top"] = top

    why = refusal(top)
    if why:
        result["status"] = "refused"
        result["reason"] = why
        return result

    before = head_commit(top)
    result["before"] = before

    rc, _, _ = run_git(top, "pull", "--ff-only", "--recurse-submodules", capture=False)
    if rc != 0:
        result["status"] = "failed"
        result["reason"] = f"git pull --ff-only --recurse-submodules exited {rc} (its output is above)"
        return result

    rc, _, _ = run_git(top, "submodule", "update", "--init", "--recursive", capture=False)
    if rc != 0:
        result["status"] = "failed"
        result["reason"] = f"git submodule update --init --recursive exited {rc} (its output is above)"
        return result

    rc, out, err = run_git(top, "submodule", "status", "--recursive")
    if rc != 0:
        result["status"] = "failed"
        result["reason"] = git_error(rc, err, "cannot read the submodules after the pull")
        return result
    off = [line.strip() for line in out.splitlines() if line[:1] in ("+", "-", "U")]
    if off:
        result["status"] = "failed"
        result["reason"] = "submodules not at the recorded commit after the pull: " + "; ".join(off)
        return result

    after = head_commit(top)
    result["after"] = after
    if before and after and before != after:
        rc, out, _ = run_git(top, "rev-list", "--count", f"{before}..{after}")
        if rc == 0 and out.strip().isdigit():
            result["commits"] = int(out.strip())
        rc, out, _ = run_git(top, "diff", "--name-only", before, after)
        if rc == 0:
            result["changed"] = [line for line in out.splitlines() if line.strip()]
        result["status"] = "updated"
    else:
        result["status"] = "up_to_date"
    return result

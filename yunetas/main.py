import typer
from rich import print
from rich.console import Console
from rich.markup import escape
from .__version__ import __version__
from .agent_tools.common import ENV_YCOMMAND_JWT, is_error_answer, jwt_args, obtain_jwt
from . import cli_update_notice
from . import git_clone
from . import git_pull
from . import sdk_config
from . import spa_bundle
from typing import Optional, List
from pathlib import Path
import fnmatch
import glob
import hashlib
import json
import os
import pwd
import re
import shlex
import signal
import socket
import sys
import subprocess
import shutil
import tempfile
import textwrap
import time
import types
import atexit
from datetime import datetime

# 1) ENV, 2) /yuneta/development/yunetas, else fail. The same path on every
# node: a source checkout, or the sparse SDK of the .deb/.rpm.
env_base = os.environ.get("YUNETAS_BASE")

candidates = []
if env_base:
    candidates.append(env_base)
candidates += ["/yuneta/development/yunetas"]

YUNETAS_BASE = next((p for p in candidates if p and os.path.isdir(p)), None)

# Recap printed at the end of init/build/clean. Informational lines go ONLY
# here (never printed as they happen): the recap is the single place the user
# reads them, and printing both duplicated the whole setup block per command.
# The menuconfig warning is appended by setup_yuneta_environment() when the
# framework sources are present — a runtime-only node has no menuconfig to run.
final_messages = []

compiler = ""

# Warn if ENV was set but invalid. Not during a shell completion (click marks
# that invocation with _YUNETAS_COMPLETE): a line printed at import lands in
# its candidates (see below).
if env_base and (not os.path.isdir(env_base)):
    msg = f"[yellow]Warning: YUNETAS_BASE is set to '{env_base}' but it is not a directory. Falling back...[/yellow]"
    if "_YUNETAS_COMPLETE" not in os.environ:
        print(msg, file=sys.stderr)
    final_messages.append(msg)

if not YUNETAS_BASE:
    print("[red]Error: Could not determine YUNETAS_BASE. "
          "Set the YUNETAS_BASE environment variable to a valid directory, "
          "or ensure /yuneta/development/yunetas exists.[/red]", file=sys.stderr)
    sys.exit(1)

# Don't print here: this module runs on every invocation, including the
# shell-completion one, whose COMPREPLY is captured from the command's stdout —
# a line printed here (stdout or, when redirected, either stream) turns into a
# bogus completion candidate. The base is still recapped by final_messages at
# the end of init/build/clean, which is where it is actually useful.
msg = f"Using [green]YUNETAS_BASE[/green] at {YUNETAS_BASE}"
final_messages.append(msg)

# Registry of external projects (built after the SDK). This is runtime/usage
# state, NOT part of any source checkout, so it lives in the user's home
# (~/.yuneta/projects.json), independent of YUNETAS_BASE.
# Format: {"projects": [{"name": ..., "path": ...}]}
YUNETA_USER_DIR = os.path.join(os.path.expanduser("~"), ".yuneta")
PROJECTS_REGISTRY_PATH = os.path.join(YUNETA_USER_DIR, "projects.json")

# Nodes this machine deploys to (~/.yuneta/nodes.json), so a deploy is
# `--node <name>` instead of re-typing a url plus four OAuth2 flags.
#
# NO SECRET EVER GOES IN HERE. The registry holds the identity of a node
# (where it is, which issuer and client it trusts, which user we log in as)
# and nothing you would mind reading out loud. Passwords and client secrets
# come from the environment at call time; putting them in a file that exists
# to be listed and shared is how credentials leak.
NODES_REGISTRY_PATH = os.path.join(YUNETA_USER_DIR, "nodes.json")

# When PyPI was last asked for the newest CLI, and what it said (see
# cli_update_notice.py): PyPI is asked once a day at most.
CLI_VERSION_CACHE_PATH = os.path.join(YUNETA_USER_DIR, cli_update_notice.CACHE_NAME)

# Env vars consulted for the credentials the registry deliberately omits.
ENV_OAUTH_PASSW = "YUNETA_OAUTH_PASSW"
ENV_OAUTH_CLIENT_SECRET = "YUNETA_OAUTH_CLIENT_SECRET"
ENV_OAUTH_JWT = "YUNETA_OAUTH_JWT"

# Directories to process
DIRECTORIES = [
    "kernel/c/gobj-c",
    "kernel/c/ytls",
    "kernel/c/libjwt",
    "kernel/c/yev_loop",
    "kernel/c/timeranger2",
    "kernel/c/root-linux",
    "kernel/c/root-esp32",
    "modules/c/*",
    "utils/c/*",
    "yunos/c/*",
    "stress/c/*",
    "performance/c/*",
]

# The log `yunetas test` leaves per ctest run, build/<isoformat>.txt: the
# history the release rule compares timings against. `init` recreates build/,
# and must carry these across.
CTEST_LOG_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}(\.\d+)?(\.j\d+)?\.txt$")


def default_jobs():
    """The cores this process may run on (a container's affinity, not the host's)."""
    try:
        return len(os.sched_getaffinity(0)) or 1
    except (AttributeError, OSError):
        return os.cpu_count() or 1

#
#   Panels of the help: each command names the one it is listed in. typer
#   lists the panels in the order of the first command of each, and the
#   commands of a panel in the order they are defined in this file.
#
PANEL_BUILD = "Build"
PANEL_SOURCES = "Sources"
PANEL_CONFIG = "Configuration of the SDK"
PANEL_PROJECTS = "Projects"
PANEL_NODES = "Nodes"
PANEL_DEPLOY = "Deploy"
PANEL_ABOUT = "About"

# Create the app.
app = typer.Typer(help="The CLI of the yunetas SDK: build the SDK and its projects, and deploy them to the nodes.")

console = Console()


@app.command(
    rich_help_panel=PANEL_BUILD,
    short_help="Create the build directories of the SDK and of the registered projects, from .config.",
)
def init(
    projects: Optional[List[str]] = typer.Argument(
        None, help="Initialize only these registered projects (the SDK is skipped)."
    ),
    sdk_only: bool = typer.Option(
        False, "--sdk-only", help="Initialize only the yunetas SDK, skip registered projects."
    ),
):
    """
    Initialize yunetas, create build directories and get compiler and build type from .config (menuconfig).
    Registered projects (see register-project) are initialized after the SDK.
    """
    include_sdk, selected_projects = resolve_selection(projects, sdk_only)

    failed = []

    if include_sdk:
        setup_yuneta_environment(True)
        failed += process_directories(DIRECTORIES)
        failed += process_directories(["."])
    else:
        # Ensure outputs/include headers are up to date without wiping outputs
        setup_yuneta_environment(False)

    for project in selected_projects:
        print(f"[cyan]Project: {project['name']} ({project['path']})[/cyan]")
        project_failed = process_directories([project_yunos_dir(project)])
        failed += project_failed
        if not project_failed:
            final_messages.append(f"Project [cyan]{project['name']}[/cyan] initialized.")

    global compiler
    final_messages.append(f"\n[yellow]Compiler selected[/yellow]: [blue]{compiler}[/blue]\n")

    #
    #   Never claim success on top of a failed cmake. Saying "init done" and
    #   exiting 0 there is what let a glibc mismatch look like a clean run:
    #   the reason scrolls past, the recap contradicts it, and the build only
    #   breaks later with "No rule to make target 'install'".
    #
    if failed:
        final_messages.append(
            f"[red]init[/red] FAILED: cmake did not configure "
            f"{len(failed)} director{'y' if len(failed) == 1 else 'ies'}. "
            f"Read the error above; no build directory is usable until it is fixed.\n"
        )
        for dir_path in failed:
            final_messages.append(f"  [red]-[/red] {dir_path}")
        print("\n".join(final_messages))
        raise typer.Exit(code=1)

    if include_sdk:
        why = sdk_config.keep_init_copy(YUNETAS_BASE)
        if why:
            final_messages.append(
                f"[yellow]WARNING: {escape(why)}: build and test cannot tell when the "
                f".config changes after this init.[/yellow]"
            )

    final_messages.append(f"[yellow]init[/yellow] done: created build directories, got compiler and build type from .config ([blue]yunetas menuconfig[/blue])\n")
    print("\n".join(final_messages))


def config_changed_since_init():
    """
    Lines that say how the .config differs from the one the last `init` used
    (the compiler and the build type of cmake come from it), or [] when it
    does not, or when there is nothing to compare (no init since CLI 1.3.0, a
    runtime-only node).
    """
    if not sdk_has_sources():
        return []
    then = sdk_config.init_copy_text(YUNETAS_BASE)
    now = sdk_config.read_text(os.path.join(YUNETAS_BASE, ".config"))
    if then is None or now is None:
        return []
    diffs = config_differences(now, then)
    if not diffs:
        return []
    lines = [
        "[bold yellow]WARNING: the .config changed after the last init:[/bold yellow]"
    ]
    for name, here, there in diffs:
        lines.append(f"    {name}: {escape(here)} now, {escape(there)} at the init")
    lines.append(
        "[bold yellow]The build directories still have the configuration of that init. "
        "Run 'yunetas init', then build again.[/bold yellow]"
    )
    return lines


def ensure_ext_libs_installed():
    """
    Guard before building: verify the installed external libraries match the
    version declared in configure-libs.sh (its `VERSION="…"` vs the
    `VERSION_INSTALLED.txt` written by the last successful install). A mismatch
    means `kernel/c/linux-ext-libs` was bumped but not rebuilt/reinstalled, so
    the SDK (and projects) would link against a stale `outputs_ext/`.

    Skipped on runtime-only (.deb/.rpm sparse SDK) nodes, which ship prebuilt
    external libs and no `linux-ext-libs` source.
    """
    detail = ext_libs_mismatch()
    if detail is None:
        return

    ext_dir = os.path.join(YUNETAS_BASE, "kernel", "c", "linux-ext-libs")
    print(
        f"[red]Error: linux-ext-libs is out of date ({detail}).[/red]\n"
        f"[yellow]Rebuild the external libraries before building:[/yellow]\n"
        f"    cd {ext_dir} && ./extrae.sh && ./configure-libs.sh"
    )
    raise typer.Exit(code=1)


def ext_libs_mismatch():
    """
    Why the installed external libraries are not those of configure-libs.sh,
    or None when they are (or when there is nothing to compare: a runtime-only
    node, an unreadable or unparsable configure-libs.sh).
    """
    ext_dir = os.path.join(YUNETAS_BASE, "kernel", "c", "linux-ext-libs")
    configure = os.path.join(ext_dir, "configure-libs.sh")
    installed = os.path.join(ext_dir, "VERSION_INSTALLED.txt")

    if not os.path.isfile(configure):
        return None  # runtime-only node: no ext-libs source to check

    required = None
    try:
        with open(configure, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r'^VERSION="([^"]+)"', line)
                if m:
                    required = m.group(1).strip()
                    break
    except OSError:
        return None  # unreadable: don't block the build
    if not required:
        return None  # couldn't parse the declared version: don't block

    current = None
    if os.path.isfile(installed):
        try:
            with open(installed, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        current = line
                        break
        except OSError:
            current = None

    if current == required:
        return None

    if current is None:
        return "the external libraries have not been built yet"
    return f"installed [red]{current}[/red] != required [green]{required}[/green]"


@app.command(rich_help_panel=PANEL_BUILD)
def build(
    projects: Optional[List[str]] = typer.Argument(
        None, help="Build only these registered projects (the SDK is skipped)."
    ),
    sdk_only: bool = typer.Option(
        False, "--sdk-only", help="Build only the yunetas SDK, skip registered projects."
    ),
    jobs: int = typer.Option(
        default_jobs(), "--jobs", "-j", min=1,
        help="Jobs of make (default: the cores this process may run on)."
    ),
):
    """
    Build and install yunetas, then the registered projects (see register-project).
    """
    make_jobs = f"-j{jobs}"
    include_sdk, selected_projects = resolve_selection(projects, sdk_only)

    # Refuse to build against a stale outputs_ext/ (linux-ext-libs bumped but
    # not reinstalled): configure-libs.sh VERSION must match VERSION_INSTALLED.txt.
    ensure_ext_libs_installed()

    setup_yuneta_environment(False)

    if include_sdk:
        process_build_command(DIRECTORIES, ["make", make_jobs, "install"], configure_missing=True)

    for project in selected_projects:
        yunos_dir = project_yunos_dir(project)
        if not os.path.isdir(os.path.join(yunos_dir, "build")):
            print(f"[red]Error: '{yunos_dir}/build' not found. Run 'yunetas init {project['name']}' first.[/red]")
            raise typer.Exit(code=1)
        print(f"[cyan]Project: {project['name']} ({project['path']})[/cyan]")
        process_build_command([yunos_dir], ["make", make_jobs, "install"])
        final_messages.append(f"Project [cyan]{project['name']}[/cyan] built.")

    # The SDK build installs the agents straight into /yuneta/agent.
    if include_sdk:
        report_stale_agents()
        final_messages.extend(config_changed_since_init())

    #
    #   Two builds that install a yuno of the same role overwrite each other
    #   in outputs/yunos (one directory for the SDK and every project), and
    #   sync-binaries / $$() then ship whichever came last. It sent one
    #   project's gate_meter to another project's node for three hours.
    #   Said loudly, last, and not refused: a machine that builds projects
    #   sharing roles on purpose would stop building at all.
    #
    collisions = find_yuno_role_collisions(load_registered_projects())
    for role, owners in sorted(collisions.items()):
        final_messages.append(
            f"[bold red]WARNING: yuno role '{role}' is installed in outputs/yunos by "
            f"{' AND '.join(sorted(owners))}: the last build overwrote the other one's binary. "
            f"Do not ship it from outputs/yunos (sync-binaries, update-binary $$()) "
            f"without building the right project last.[/bold red]"
        )

    final_messages.append(f"\n[yellow]build[/yellow] done.\n")
    print("\n".join(final_messages))


@app.command(rich_help_panel=PANEL_BUILD)
def clean(
    projects: Optional[List[str]] = typer.Argument(
        None, help="Clean only these registered projects (the SDK is skipped)."
    ),
    sdk_only: bool = typer.Option(
        False, "--sdk-only", help="Clean only the yunetas SDK, skip registered projects."
    ),
):
    """
    Clean up build directories in yunetas and in the registered projects.
    """
    include_sdk, selected_projects = resolve_selection(projects, sdk_only)

    if include_sdk:
        process_build_command(DIRECTORIES, ["make", "clean"])

    for project in selected_projects:
        print(f"[cyan]Project: {project['name']} ({project['path']})[/cyan]")
        process_build_command([project_yunos_dir(project)], ["make", "clean"])

    final_messages.append(f"\n[yellow]clean[/yellow] done.\n")
    print("\n".join(final_messages))


PULL_STATUS_TEXT = {
    "updated": "[green]updated[/green]",
    "up_to_date": "up to date",
    "skipped": "[yellow]skipped[/yellow]",
    "refused": "[red]REFUSED[/red]",
    "failed": "[red]FAILED[/red]",
}


def pull_result_line(r):
    """One line that says what the pull did to a repository."""
    text = PULL_STATUS_TEXT.get(r["status"], r["status"])
    if r["status"] == "updated":
        n = r["commits"]
        return (f"{text}: {n} commit{'' if n == 1 else 's'}, "
                f"{r['before'][:9]}..{r['after'][:9]}")
    if r["status"] == "up_to_date":
        return f"{text} ({(r['before'] or '')[:9]})"
    return f"{text}: {escape(r['reason'] or '')}"


def pull_next_steps(results, include_sdk):
    """What to run after the pull, in order (nothing is run by the pull)."""
    steps = []
    if include_sdk and sdk_has_sources():
        detail = ext_libs_mismatch()
        if detail:
            ext_dir = os.path.join(YUNETAS_BASE, "kernel", "c", "linux-ext-libs")
            steps.append(f"cd {ext_dir} && ./extrae.sh && ./configure-libs.sh"
                         f"    # linux-ext-libs: {detail}")
    sdk = next((r for r in results if r["project"] is None), None)
    sdk_updated = sdk is not None and sdk["status"] == "updated"
    if sdk_updated and "YUNETA_VERSION" in sdk["changed"]:
        steps.append("yunetas init    # YUNETA_VERSION moved")
    projects_updated = [
        r["project"]["name"] for r in results
        if r["project"] is not None and r["status"] == "updated"
    ]
    if sdk_updated:
        steps.append("yunetas build")
    elif projects_updated:
        steps.append("yunetas build " + " ".join(projects_updated))
    return steps


@app.command(
    rich_help_panel=PANEL_SOURCES,
    short_help="Update the SDK and the registered projects from upstream. It builds nothing.",
)
def pull(
    projects: Optional[List[str]] = typer.Argument(
        None, help="Pull only these registered projects (the SDK is skipped)."
    ),
    sdk_only: bool = typer.Option(
        False, "--sdk-only", help="Pull only the yunetas SDK, skip registered projects."
    ),
):
    """
    Update the SDK checkout and the registered projects from their upstream:
    git pull --ff-only --recurse-submodules, then git submodule update --init
    --recursive. A repository with changes in tracked files, a detached HEAD,
    a branch with no upstream or a submodule ahead of its pointer is refused
    and left untouched. It builds nothing: it says what to run next.
    """
    include_sdk, selected_projects = resolve_selection(projects, sdk_only)

    targets = []
    if include_sdk:
        targets.append(("yunetas", YUNETAS_BASE, None))
    for project in selected_projects:
        targets.append((project["name"], project["path"], project))

    results = []
    pulled_tops = {}
    for label, path, project in targets:
        print(f"[cyan]{label}[/cyan] ({path})")
        top = git_pull.repo_top(path)
        if top is not None and top in pulled_tops:
            r = {
                "name": label, "path": path, "top": top, "status": "skipped",
                "reason": f"the same repository as {pulled_tops[top]}", "before": None,
                "after": None, "commits": 0, "changed": [],
            }
        else:
            r = git_pull.pull_repo(label, path)
            if top is not None:
                pulled_tops[top] = label
        r["project"] = project
        results.append(r)
        print(f"    {pull_result_line(r)}")

    final_messages.append("")
    for r in results:
        final_messages.append(f"[cyan]{r['name']}[/cyan]: {pull_result_line(r)}")

    steps = pull_next_steps(results, include_sdk)
    if steps:
        final_messages.append("\n[yellow]Next:[/yellow]")
        for step in steps:
            final_messages.append(f"    {escape(step)}")
    else:
        final_messages.append("\nNothing new to build.")

    bad = [r for r in results if r["status"] in ("refused", "failed")]
    if bad:
        final_messages.append(
            f"\n[red]pull[/red]: {len(bad)} repositor{'y' if len(bad) == 1 else 'ies'} "
            f"not pulled. Read why above.\n"
        )
        print("\n".join(final_messages))
        raise typer.Exit(code=1)

    final_messages.append(f"\n[yellow]pull[/yellow] done.\n")
    print("\n".join(final_messages))


@app.command(
    rich_help_panel=PANEL_CONFIG,
    short_help="Edit the .config of the SDK in menus. After a change, run 'yunetas init'.",
)
def menuconfig(
    defaults: bool = typer.Option(
        False, "--defaults",
        help="Write the default configuration (what alldefconfig writes, the one of "
             "the release packages) instead of opening the menus. The old .config "
             "is kept as .config.old."
    ),
):
    """
    Edit the .config of the SDK in the menus of its Kconfig, from any
    directory (kconfiglib's menuconfig, installed with this CLI). When the
    .config changes, run 'yunetas init': the compiler and the build type of
    the build directories come from it.
    """
    if not sdk_has_sources():
        print(f"[red]Error: no YUNETA_VERSION in '{YUNETAS_BASE}' (runtime-only SDK): "
              f"the .config came with the package, and there is no Kconfig to edit.[/red]")
        raise typer.Exit(code=1)

    config_path = os.path.join(YUNETAS_BASE, ".config")
    before = sdk_config.read_text(config_path)
    try:
        if defaults:
            print(sdk_config.write_default_config(YUNETAS_BASE))
        else:
            sdk_config.run_menuconfig(YUNETAS_BASE)
    except sdk_config.KconfigUnavailable as e:
        print(f"[red]Error: {escape(str(e))}[/red]")
        raise typer.Exit(code=1)
    except OSError as e:
        print(f"[red]Error: cannot write {escape(config_path)}: {escape(str(e))}[/red]")
        raise typer.Exit(code=1)
    except Exception as e:
        if defaults:
            print(f"[red]Error: the default configuration was not written "
                  f"({type(e).__name__}: {escape(str(e))}).[/red]")
        else:
            # curses.error and the like: the menus need a terminal.
            print(f"[red]Error: the menus did not open ({type(e).__name__}: {escape(str(e))}). "
                  f"They need a terminal; 'yunetas menuconfig --defaults' does not.[/red]")
        raise typer.Exit(code=1)

    after = sdk_config.read_text(config_path)
    if after == before:
        print("The .config did not change.")
        return
    if before is not None and after is not None:
        for name, here, there in config_differences(after, before):
            print(f"    {name}: {escape(here)} (was {escape(there)})")
    print("[yellow]The .config changed: run 'yunetas init', then 'yunetas build'.[/yellow]")


#--------------------------------------------------#
#   yunetas config: the .config of the SDK with no menus
#
#   For scripts and nodes: what `menuconfig` does, one option at a time,
#   through kconfiglib (the rules of the Kconfig apply). `diff` answers 0
#   when the .config is the reference, 1 when it is not, 2 when it cannot
#   tell: the build-package job of agent22 reads it.
#--------------------------------------------------#
config_app = typer.Typer(
    help="The .config of the SDK with no menus: show, set, defaults, diff.",
    no_args_is_help=True,
)
app.add_typer(config_app, name="config", rich_help_panel=PANEL_CONFIG)


def require_sdk_kconfig():
    """Refuse a runtime-only node: its .config came with the package, and it has no Kconfig."""
    if not sdk_has_sources():
        print(f"[red]Error: no YUNETA_VERSION in '{YUNETAS_BASE}' (runtime-only SDK): "
              f"the .config came with the package, and there is no Kconfig.[/red]")
        raise typer.Exit(code=2)


def release_config_or_exit():
    """The release configuration (every option at its default), or exit 2 (said)."""
    text = release_config_text()
    if text is None:
        raise typer.Exit(code=2)
    return text


def sdk_config_text_or_exit():
    """The text of the .config of the SDK, or exit 2 (said)."""
    path = os.path.join(YUNETAS_BASE, ".config")
    text = sdk_config.read_text(path)
    if text is None:
        print(f"[red]Error: cannot read {path}. Make it with 'yunetas menuconfig' "
              f"or 'yunetas config defaults'.[/red]")
        raise typer.Exit(code=2)
    return text


@config_app.command("show")
def config_show(
    all_options: bool = typer.Option(
        False, "--all", help="Every option of the .config, not only those away from their default."
    ),
):
    """
    Print the options of the .config that are not at their default (the
    release configuration), with the default beside each one.
    """
    require_sdk_kconfig()
    here_text = sdk_config_text_or_exit()
    release_text = release_config_or_exit()
    here = parse_kconfig(here_text)
    release = parse_kconfig(release_text)
    names = sorted(set(here) | set(release)) if all_options else [
        name for name, _, _ in config_differences(here_text, release_text)
    ]
    if not names:
        print("Every option is at its default (the release configuration).")
        return
    for name in names:
        value = here.get(name, "n")
        default = release.get(name, "n")
        mark = "" if value == default else f"    (default {escape(default)})"
        print(f"{name}={escape(value)}{mark}")


@config_app.command("set")
def config_set(
    assignments: List[str] = typer.Argument(
        ..., help="NAME=VALUE (CONFIG_NAME=VALUE too): y/n for an option that is on or off."
    ),
):
    """
    Set options of the .config through kconfiglib, which applies the rules of
    the Kconfig (dependencies, choices). Nothing is written when one of them
    is refused or does not take its value. The old .config is kept as .config.old.
    """
    require_sdk_kconfig()
    pairs = []
    for item in assignments:
        if "=" not in item:
            print(f"[red]Error: '{escape(item)}' is not NAME=VALUE.[/red]")
            raise typer.Exit(code=2)
        name, value = item.split("=", 1)
        pairs.append((name.strip(), value.strip()))
    try:
        changes, errors = sdk_config.set_options(YUNETAS_BASE, pairs)
    except sdk_config.KconfigUnavailable as e:
        print(f"[red]Error: {escape(str(e))}[/red]")
        raise typer.Exit(code=2)
    except OSError as e:
        print(f"[red]Error: cannot write the .config: {escape(str(e))}[/red]")
        raise typer.Exit(code=2)
    if errors:
        for line in errors:
            print(f"[red]{escape(line)}[/red]")
        print("[red]Nothing was written.[/red]")
        raise typer.Exit(code=1)
    if not changes:
        print("The .config did not change.")
        return
    for name, old, new in changes:
        print(f"    {name}: {escape(new)} (was {escape(old)})")
    print("[yellow]The .config changed: run 'yunetas init', then 'yunetas build'.[/yellow]")


@config_app.command("defaults")
def config_defaults(
    output: Optional[str] = typer.Option(
        None, "--output", "-o",
        help="Write the default configuration in this file instead of the .config of the SDK."
    ),
):
    """
    Write every option at its default (what alldefconfig writes: the
    configuration of the release packages). In the .config of the SDK, whose
    old content is kept as .config.old, or in the file of --output.
    """
    require_sdk_kconfig()
    try:
        if output:
            path = os.path.abspath(output)
            sdk_config.write_default_config_to(YUNETAS_BASE, path)
            print(f"The default configuration is in {escape(path)}")
            return
        before = sdk_config.read_text(os.path.join(YUNETAS_BASE, ".config"))
        print(sdk_config.write_default_config(YUNETAS_BASE))
    except sdk_config.KconfigUnavailable as e:
        print(f"[red]Error: {escape(str(e))}[/red]")
        raise typer.Exit(code=2)
    except OSError as e:
        print(f"[red]Error: cannot write the configuration: {escape(str(e))}[/red]")
        raise typer.Exit(code=2)
    after = sdk_config.read_text(os.path.join(YUNETAS_BASE, ".config"))
    if after == before:
        print("The .config did not change.")
        return
    if before is not None and after is not None:
        for name, here, there in config_differences(after, before):
            print(f"    {name}: {escape(here)} (was {escape(there)})")
    print("[yellow]The .config changed: run 'yunetas init', then 'yunetas build'.[/yellow]")


@config_app.command("diff")
def config_diff(
    against_init: bool = typer.Option(
        False, "--init", help="Compare with the .config of the last init, not with the release configuration."
    ),
):
    """
    Compare the .config with the release configuration (every option at its
    default), or with the one of the last init. Exit 0 when they are the
    same, 1 when they differ (each option is named), 2 when it cannot tell.
    """
    require_sdk_kconfig()
    here = sdk_config_text_or_exit()
    if against_init:
        there = sdk_config.init_copy_text(YUNETAS_BASE)
        if there is None:
            print("[red]Error: no copy of the .config of an init (kept by 'yunetas init' "
                  "since CLI 1.3.0).[/red]")
            raise typer.Exit(code=2)
        where = "at the last init"
    else:
        there = release_config_or_exit()
        where = "in the release"
    diffs = config_differences(here, there)
    if not diffs:
        print(f"The .config is the one {'of the last init' if against_init else 'of the release'}.")
        return
    for name, mine, theirs in diffs:
        print(f"{name}: {escape(mine)} here, {escape(theirs)} {where}")
    raise typer.Exit(code=1)


CLONE_STATUS_TEXT = {
    "cloned": "[green]cloned[/green]",
    "present": "already cloned",
    "skipped": "[yellow]skipped[/yellow]",
    "refused": "[red]REFUSED[/red]",
    "failed": "[red]FAILED[/red]",
}


@app.command(
    name="clone-sdk",
    rich_help_panel=PANEL_SOURCES,
    short_help="Put the SDK repository, at the installed tag, into the sparse SDK of a package.",
)
def clone_sdk(
    main_branch: bool = typer.Option(
        False, "--main",
        help="Take origin/main (a node that follows the development) instead of the tag "
             "of the installed version."
    ),
    url: str = typer.Option(
        git_clone.DEFAULT_SDK_URL, "--url", help="The repository of the SDK."
    ),
):
    """
    Put the repository of the SDK into the sparse SDK that the .deb or the
    .rpm made (git clone fails there: the directory is not empty). It takes
    the tag of the installed version, so the sources are the code that the
    node runs, or origin/main with --main. outputs/, outputs_ext/ and .config
    stay. It builds nothing and says what to run next.
    """
    print(f"[cyan]SDK[/cyan] ({YUNETAS_BASE})")
    r = git_clone.clone_sdk(YUNETAS_BASE, url, main_branch)
    if r["trusted"]:
        print(f"    {YUNETAS_BASE} belongs to another user: added to safe.directory of your "
              f"git configuration (git config --global)")
    text = CLONE_STATUS_TEXT.get(r["status"], r["status"])
    if r["status"] == "cloned":
        print(f"    {text}: {escape(url)} at {escape(r['ref'])}")
    else:
        print(f"    {text}: {escape(r['reason'] or '')}")

    if r["status"] in ("refused", "failed"):
        raise typer.Exit(code=1)
    if r["status"] != "cloned":
        return

    if r["differs"]:
        shown = r["differs"][:10]
        more = f"\n    ... and {len(r['differs']) - 10} more" if len(r["differs"]) > 10 else ""
        what = "the tag" if not main_branch else "origin/main"
        print(f"[yellow]Files of the package that {what} does not have, or that differ "
              f"(git status --short):[/yellow]")
        for line in shown:
            print(f"    {escape(line)}")
        if more:
            print(more)

    # soft_wrap: the commands are copied, never cut at the width of the terminal
    console.print(
        "\n[yellow]Next[/yellow], as this same user:\n"
        f"    cd {YUNETAS_BASE}\n"
        "    ./install-dependencies.sh    # without sudo: it calls sudo for dnf or apt\n"
        "    source yunetas-env.sh && ./set_compiler.sh\n"
        "    (cd kernel/c/linux-ext-libs && ./extrae.sh && ./configure-libs.sh)\n"
        "    yunetas init && yunetas build\n"
        "    yunetas restart-agents\n"
        "\nKeep the package installed: it holds the systemd units, /etc/yuneta and the "
        "limits. From now on this node builds from source, and the installer refuses a "
        "package over it.",
        soft_wrap=True,
    )
    if not main_branch:
        print("HEAD is at the tag: 'git checkout main' before 'yunetas pull'.")


@app.command(
    name="clone-project",
    rich_help_panel=PANEL_SOURCES,
    short_help="Clone project repositories beside the SDK and register them.",
)
def clone_project(
    urls: List[str] = typer.Argument(..., help="The repositories of the projects."),
    projects_dir: Optional[str] = typer.Option(
        None, "--projects-dir",
        help="Where they go (default: 'projects' beside the SDK, /yuneta/development/projects)."
    ),
    name: Optional[str] = typer.Option(
        None, "--name", help="The name of the directory and of the registry (one url only)."
    ),
):
    """
    Clone project repositories, with their submodules, into the projects
    directory beside the SDK, and register each one (see register-project).
    A directory that is already a clone of that url is registered as it is.
    It builds nothing and says what to run next.
    """
    if name and len(urls) != 1:
        print("[red]Error: --name takes one url.[/red]")
        raise typer.Exit(code=2)
    base_dir = os.path.abspath(
        projects_dir or os.path.join(os.path.dirname(YUNETAS_BASE.rstrip("/")), "projects")
    )

    failed = 0
    ready = []
    for url in urls:
        project_name = name or git_clone.project_name_of(url)
        dest = os.path.join(base_dir, project_name)
        print(f"[cyan]{escape(project_name)}[/cyan] ({escape(url)} -> {dest})")
        if not project_name or project_name in (".", ".."):
            print(f"    [red]REFUSED[/red]: no name in the url: give --name")
            failed += 1
            continue
        r = git_clone.clone_project(url, dest)
        text = CLONE_STATUS_TEXT.get(r["status"], r["status"])
        if r["status"] in ("refused", "failed"):
            print(f"    {text}: {escape(r['reason'] or '')}")
            failed += 1
            continue
        print(f"    {text}")
        status, why = add_registered_project(dest, project_name)
        if status == "refused":
            print(f"    [red]not registered[/red]: {escape(why)}")
            failed += 1
            continue
        print(f"    {'registered' if status == 'registered' else 'already registered'}")
        ready.append(project_name)

    if ready:
        names = " ".join(ready)
        console.print(
            f"\n[yellow]Next[/yellow] (once the SDK is built):\n"
            f"    yunetas init {names}\n"
            f"    yunetas build {names}",
            soft_wrap=True,
        )
    if failed:
        print(f"\n[red]clone-project[/red]: {failed} of {len(urls)} not cloned or not registered.")
        raise typer.Exit(code=1)


@app.command(
    name="register-project",
    rich_help_panel=PANEL_PROJECTS,
    short_help="Register a project, so init, build, clean and sync-configs also process it.",
)
def register_project(
    path: str = typer.Argument(..., help="Project root directory (must contain yunos/CMakeLists.txt)."),
    name: Optional[str] = typer.Option(
        None, "--name", help="Registry name (default: basename of the directory)."
    ),
):
    """
    Register an external project so init/build/clean/sync-configs also process it.
    The registry lives in ~/.yuneta/projects.json (machine-local).
    """
    abs_path = os.path.abspath(path)
    project_name = name or os.path.basename(abs_path.rstrip("/"))
    status, why = add_registered_project(abs_path, project_name)
    if status != "registered":
        print(f"[red]Error: {escape(why)}[/red]")
        raise typer.Exit(code=1)
    print(f"[green]Registered project '{project_name}' -> {abs_path}[/green]")


def add_registered_project(abs_path, project_name):
    """
    Register a project. Answers ("registered", None), ("already", None) when
    that name is registered with that path, or ("refused", why).
    """
    if not os.path.isdir(abs_path):
        return "refused", f"'{abs_path}' does not exist or is not a directory."

    cmake_file = os.path.join(abs_path, "yunos", "CMakeLists.txt")
    if not os.path.isfile(cmake_file):
        return "refused", f"'{cmake_file}' not found: not a buildable yuneta project."

    registered = load_registered_projects()
    for p in registered:
        if p["name"] == project_name and p["path"] == abs_path:
            return "already", None
        if p["name"] == project_name:
            return "refused", f"project '{project_name}' already registered -> {p['path']}"
        if p["path"] == abs_path:
            return "refused", f"'{abs_path}' already registered as '{p['name']}'."

    registered.append({"name": project_name, "path": abs_path})
    save_registered_projects(registered)
    return "registered", None


@app.command(name="unregister-project", rich_help_panel=PANEL_PROJECTS)
def unregister_project(
    name: str = typer.Argument(..., help="Registered project name (or its path)."),
):
    """
    Remove a project from the registry (the project tree is NOT touched).
    """
    registered = load_registered_projects()
    abs_path = os.path.abspath(name)
    remaining = [p for p in registered if p["name"] != name and p["path"] != abs_path]
    if len(remaining) == len(registered):
        known = ", ".join(sorted(p["name"] for p in registered)) or "(none)"
        print(f"[red]Error: project '{name}' is not registered. Registered: {known}[/red]")
        raise typer.Exit(code=1)

    save_registered_projects(remaining)
    print(f"[green]Unregistered project '{name}'.[/green]")


@app.command(name="list-projects", rich_help_panel=PANEL_PROJECTS)
def list_projects():
    """
    List the registered projects.
    """
    registered = load_registered_projects()
    if not registered:
        print("[yellow]No projects registered. Use 'yunetas register-project <path>'.[/yellow]")
        return

    for p in registered:
        yunos_dir = project_yunos_dir(p)
        if os.path.isfile(os.path.join(yunos_dir, "CMakeLists.txt")):
            state = "[green]ok[/green]"
        else:
            state = "[red]missing yunos/CMakeLists.txt[/red]"
        print(f"  [cyan]{p['name']:<20}[/cyan] {p['path']}  {state}")


@app.command(
    name="register-node",
    rich_help_panel=PANEL_NODES,
    short_help="Register a node, so a deploy can say --node <name> instead of a url and OAuth2 flags.",
)
def register_node(
    name: str = typer.Argument(..., help="Short name to use with --node (e.g. 'edge')."),
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="Agent url reachable from here, e.g. wss://host:1993."
    ),
    ssh: Optional[str] = typer.Option(
        None, "--ssh", help="SSH target (user@host) to tunnel to the node's local agent port."
    ),
    agent_port: int = typer.Option(
        1991, "--agent-port", help="Node-side agent port to tunnel to (default 1991)."
    ),
    issuer: Optional[str] = typer.Option(
        None, "--issuer", "-I", help="OIDC issuer, an https:// url (wss:// nodes only)."
    ),
    client_id: Optional[str] = typer.Option(
        None, "--client-id", "-Z", help="OAuth2 client_id (wss:// nodes only)."
    ),
    user_id: Optional[str] = typer.Option(
        None, "--user-id", "-x", help="OAuth2 username (wss:// nodes only)."
    ),
    ssl_trusted_certificate: Optional[str] = typer.Option(
        None, "--ssl-trusted-certificate",
        help="PEM of the CA that signs the agent certificate (wss:// nodes only)."
    ),
    ssl_server_name: Optional[str] = typer.Option(
        None, "--ssl-server-name",
        help="Name to check the agent certificate against (wss:// nodes only). "
             "The agent serves one certificate of its own on every node, so this "
             "is normally its CN, not the host dialed."
    ),
):
    """
    Register a node so deploys can say '--node <name>' instead of repeating a
    url and four OAuth2 flags. The registry lives in ~/.yuneta/nodes.json.

    Give --url for a node whose agent is reachable from here (typically
    wss:// on 1993), or --ssh for one whose agent listens only on loopback
    (ws:// on 1991, the default and safer posture): the deploy then forwards a
    local port over SSH. With both, --url wins unless the command is given
    --tunnel.

    NO PASSWORD IS STORED. This file records where a node is and which
    identity we present, never a credential. Supply the secret at call time
    via $YUNETA_OAUTH_PASSW, $YUNETA_OAUTH_CLIENT_SECRET or $YUNETA_OAUTH_JWT.
    """
    if not url and not ssh:
        print("[red]Error: give --url (reachable agent) or --ssh (tunnel), or both.[/red]")
        raise typer.Exit(code=1)
    if ssh:
        try:
            check_ssh_target(ssh)
            check_agent_port(agent_port)
        except ValueError as e:
            print(f"[red]Error: {escape(str(e))}.[/red]")
            raise typer.Exit(code=1)

    nodes = load_registered_nodes()
    if any(n.get("name") == name for n in nodes):
        print(f"[red]Error: node '{name}' is already registered.[/red]")
        raise typer.Exit(code=1)

    node = {"name": name}
    for key, value in (
        ("url", url),
        ("ssh", ssh),
        ("issuer", issuer),
        ("client_id", client_id),
        ("user_id", user_id),
        ("ssl_trusted_certificate", ssl_trusted_certificate),
        ("ssl_server_name", ssl_server_name),
    ):
        if value:
            node[key] = value
    if ssh and agent_port != 1991:
        node["agent_port"] = agent_port

    nodes.append(node)
    save_registered_nodes(nodes)
    print(f"[green]Registered node '{name}'.[/green]")
    if url and url.startswith("wss://") and not issuer:
        print("[yellow]Note: no --issuer stored; a wss:// agent will need the "
              "OAuth2 flags passed by hand.[/yellow]")


@app.command(name="unregister-node", rich_help_panel=PANEL_NODES)
def unregister_node(
    name: str = typer.Argument(..., help="Registered node name."),
):
    """
    Remove a node from the registry (the node itself is NOT touched).
    """
    nodes = load_registered_nodes()
    remaining = [n for n in nodes if n.get("name") != name]
    if len(remaining) == len(nodes):
        known = ", ".join(sorted(n.get("name", "?") for n in nodes)) or "(none)"
        print(f"[red]Error: node '{name}' is not registered. Registered: {known}[/red]")
        raise typer.Exit(code=1)

    save_registered_nodes(remaining)
    print(f"[green]Unregistered node '{name}'.[/green]")


@app.command(name="list-nodes", rich_help_panel=PANEL_NODES)
def list_nodes():
    """
    List the registered deploy targets.
    """
    nodes = load_registered_nodes()
    if not nodes:
        print("[yellow]No nodes registered. Use 'yunetas register-node <name> --url ... | --ssh ...'.[/yellow]")
        return

    for n in nodes:
        access = n.get("url") or f"ssh:{n.get('ssh')}"
        if n.get("url") and n.get("ssh"):
            access += f"  (or ssh:{n['ssh']} with --tunnel)"
        identity = ""
        if n.get("user_id") or n.get("issuer"):
            identity = f"  [dim]{n.get('user_id', '?')} @ {n.get('issuer', '?')}[/dim]"
        print(f"  [cyan]{n.get('name', '?'):<20}[/cyan] {access}{identity}")


@app.command(
    name="sync-binaries",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    rich_help_panel=PANEL_DEPLOY,
)
def sync_binaries(
    ctx: typer.Context,
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to deploy to (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
):
    """
    Compare outputs/yunos binaries with an agent and push updates.

    Targets the local agent by default; '--node <name>' resolves a registered
    node's url and OAuth2 identity (and opens its SSH tunnel when that is how
    it is reached). Runs the bundled sync_binaries tool: every other argument
    is forwarded (e.g. -n dry-run, -a all, --no-restart). Exits 1 when a push
    failed.
    """
    with resolve_node_connection(node, None, tunnel) as conn:
        set_agent_flags(conn)
        extra = conn.args() if node else []
        ret = run_agent_tool("sync_binaries.py", list(ctx.args) + extra)
    if ret == 0 and not ({"-n", "--dry-run"} & set(ctx.args)):
        print("[dim]Reminder: now sync the matching configs ('yunetas sync-configs', "
              "or 'yunetas sync' to push both) — a new binary against a stale config "
              "is the verify-by-default footgun.[/dim]")
    raise typer.Exit(code=ret)


@app.command(
    name="sync-configs",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    rich_help_panel=PANEL_DEPLOY,
    short_help="Push the yuno configurations of each project (yunos/batches/<host>/) to an agent.",
)
def sync_configs(
    ctx: typer.Context,
    host: Optional[str] = typer.Option(
        None, "--host", help="Sync only this batches/<host>/ directory (overrides realm auto-match)."
    ),
    project: Optional[List[str]] = typer.Option(
        None, "--project", "-p", help="Restrict to these registered projects (default: all)."
    ),
    batches_dir: Optional[List[str]] = typer.Option(
        None, "--batches-dir",
        help="Take the configs from this directory of batches/<host>/ instead of the "
             "registered projects (repeatable; no project needed; not with --project)."
    ),
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="ycommand url (default: ws://127.0.0.1:1991), used for realm auto-match and forwarded to the sync."
    ),
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to deploy to (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
):
    """
    Sync yuno configs of each registered project (yunos/batches/<host>/) against
    an agent (the local one by default). '--batches-dir <dir>' takes them from
    any directory of batches/<host>/ instead (an operations repository, which
    is no project): the directory itself, or its batches/ or yunos/batches/.

    Without --host, each project's batches/<host>/ directories are matched
    against the realm_ids the agent manages ('*list-realms'): every dir whose
    name is a (non-disabled) realm_id is synced automatically. Since a batches
    dir is named after its realm_id (the deploy FQDN), a node running several
    realms syncs all the relevant ones in one go. If the agent can't be
    reached, it falls back to the legacy single-hostname guess.

    Runs the bundled sync_configs tool: unknown arguments are forwarded (e.g.
    -n dry-run, -a all, -r restart, OAuth2 options). -r restarts the yunos of
    a changed config of the SAME version; a new version (BUMP) is applied by
    'upgrade-yunos'.
    """
    sources = config_sources(project, batches_dir)

    with resolve_node_connection(node, url, tunnel) as conn:
        set_agent_flags(conn)
        forwarded = list(ctx.args)
        if node:
            forwarded += conn.args()
        elif url:
            forwarded += ["-u", url]

        # The realm auto-match queries the SAME agent we are about to push to,
        # so it must go through the tunnel too, not to the local default.
        exit_code, synced = push_configs(sources, host, conn.url, forwarded)

    if synced == 0:
        print("[yellow]Nothing synced: no batches/<host>/ directory matches.[/yellow]")
        raise typer.Exit(code=1)
    raise typer.Exit(code=exit_code)


@app.command(
    name="sync",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    rich_help_panel=PANEL_DEPLOY,
)
def sync(
    ctx: typer.Context,
    host: Optional[str] = typer.Option(
        None, "--host", help="Sync configs only for this batches/<host>/ directory (overrides realm auto-match)."
    ),
    project: Optional[List[str]] = typer.Option(
        None, "--project", "-p", help="Restrict to these registered projects (default: all)."
    ),
    batches_dir: Optional[List[str]] = typer.Option(
        None, "--batches-dir",
        help="Take the configs from this directory of batches/<host>/ instead of the "
             "registered projects (repeatable; no project needed; not with --project)."
    ),
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="ycommand url (default: ws://127.0.0.1:1991)."
    ),
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to deploy to (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
):
    """
    Push binaries AND configs together against an agent (the local one by default).

    A binary bump must never ship without its matching config bump: a new
    runtime against a stale config is exactly what broke OIDC under
    verify-by-default (new fail-closed binary, old no-CA config). 'sync'
    couples the two steps so neither is forgotten.

    Runs 'sync-binaries' then 'sync-configs' (configs from the registered
    projects, or from '--batches-dir <dir>'). Shared extra args (e.g. -n
    dry-run, -a all, OAuth2 options) are forwarded to BOTH tools; use the
    individual commands for tool-specific flags (--no-restart, -r, --yunos-dir).
    After 'sync', run 'upgrade-yunos' to promote the new releases.

    With no project registered and no '--batches-dir' (a node that only has
    the package of the SDK), it says so first and syncs only the binaries.
    '--host' asks for configs, so there it is an error.
    """
    sources = config_sources(project, batches_dir, optional=not host)

    # One connection for BOTH pushes: with a tunnelled node this also means a
    # single SSH session, and — more importantly — binaries and configs cannot
    # end up aimed at different agents.
    with resolve_node_connection(node, url, tunnel) as conn:
        set_agent_flags(conn)
        forwarded = list(ctx.args)
        if node:
            forwarded += conn.args()
        elif url:
            forwarded += ["-u", url]

        # 1) Binaries first. If the push fails, do NOT proceed to configs: that
        #    would leave binaries and configs out of step — the very thing 'sync'
        #    exists to prevent.
        print("[cyan]== sync binaries ==[/cyan]")
        ret = run_agent_tool("sync_binaries.py", forwarded)
        if ret != 0:
            print("[red]sync-binaries failed; not syncing configs (would leave binaries and configs out of step).[/red]")
            raise typer.Exit(code=ret)

        if not sources:
            print("[yellow]Configs not synced: no projects registered.[/yellow]")
            raise typer.Exit(code=0)

        # 2) Then configs.
        print("[cyan]== sync configs ==[/cyan]")
        exit_code, synced = push_configs(sources, host, conn.url, forwarded)

    if synced == 0:
        print("[yellow]Binaries synced, but no matching batches/<host>/ directory to sync configs from.[/yellow]")
    raise typer.Exit(code=exit_code)


@app.command(
    name="set-start-priorities",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    rich_help_panel=PANEL_DEPLOY,
    short_help="Set the start_priority of each yuno from its role: utilities, gates, dba.",
)
def set_start_priorities(
    ctx: typer.Context,
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to act on (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
):
    """
    Assign each managed yuno's start_priority (its launch tier, 0..9) by role:
    1 utilities (logcenter, emailsender, auth_bff), 4 gates (gate_*), 7 dba
    (db_*). The agent launches yunos in ascending start_priority and stops
    them in descending order.

    Targets the local agent by default; '--node <name>' resolves a registered
    node. Runs the bundled set_start_priorities tool: every other argument is
    forwarded (e.g. -n dry-run, -a apply without asking, --rule
    'PATTERN=PRIO', --show-all). Exits 1 when a write failed.
    """
    with resolve_node_connection(node, None, tunnel) as conn:
        set_agent_flags(conn)
        extra = conn.args() if node else []
        ret = run_agent_tool("set_start_priorities.py", list(ctx.args) + extra)
    raise typer.Exit(code=ret)


#--------------------------------------------------#
#   find-new-yunos preview
#--------------------------------------------------#
# Since SDK 7.25.5 the agent keeps in the preview a row whose instance at the
# new release is already registered (a create=1 that was never promoted), with
# this prefix in front of its create-yuno command. create=1 does not run it:
# only deactivate-snap is left to do for it.
FIND_NEW_YUNOS_REGISTERED_PREFIX = "already registered, pending promotion"


def split_find_new_yunos_preview(preview):
    """
    Split the rows of a find-new-yunos preview into the create-yuno commands
    that create=1 will run, and the rows the agent marks as already
    registered, pending promotion. Returns (to_create, registered), both
    lists of strings.
    """
    to_create = []
    registered = []
    for row in preview:
        text = row if isinstance(row, str) else json.dumps(row)
        if text.startswith(FIND_NEW_YUNOS_REGISTERED_PREFIX):
            registered.append(text)
        else:
            to_create.append(text)
    return to_create, registered


def upgrade_rows_summary(created, registered):
    """The one-line summary of step 4 of upgrade-yunos."""
    return f"{created} created, {registered} already registered"


@app.command(name="upgrade-yunos", rich_help_panel=PANEL_DEPLOY)
def upgrade_yunos(
    snap_name: Optional[str] = typer.Option(
        None, "--snap-name", help="Rollback snap name (default: pre-upgrade-<YYYYMMDD>)."
    ),
    no_snap: bool = typer.Option(
        False, "--no-snap", help="Skip the rollback snapshot step entirely."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Don't prompt before creating the new yuno rows."
    ),
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="ycommand url (default: ws://127.0.0.1:1991)."
    ),
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to promote on (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Print the agent commands without running them."
    ),
    check_after: Optional[int] = typer.Option(
        None, "--check-after", min=0,
        help="Seconds to wait after the promotion, then ask the agent whether the deploy went well "
             "(check-yunos, SDK 7.34.40+). The exit code is 1 when a yuno is not ok."
    ),
    ignore_busy: bool = typer.Option(
        False, "--ignore-busy",
        help="Restart also the yunos that say that they are busy, and lose their work. "
             "Without it, an agent of SDK 7.38.0+ refuses the promotion."
    ),
):
    """
    Promote freshly installed binaries/configs to primary on an agent (the local one by default).

    Run this after 'sync-binaries' / 'sync-configs' have pushed the new
    artifacts. The flow is:

      1. find-new-yunos (preview): list the create-yuno rows that would be
         registered. With none, stop here: nothing is shot, nothing restarts.
         A row the agent marks "already registered, pending promotion" (a
         create=1 of an earlier run that was never promoted) is counted
         apart: it needs no create, only the promotion of step 5.
      2. Ask for confirmation (skip the prompt with --yes).
      3. Rollback snapshot (idempotent by name): shoot-snap only if no snap
         named like the default 'pre-upgrade-<YYYYMMDD>' (or --snap-name)
         already exists. Skipped with --no-snap.
      4. find-new-yunos create=1: register the new yuno-instance rows, and
         print "N created, M already registered". Skipped when every row
         is already registered.
      5. deactivate-snap: triggers restart_nodes() on the agent (treedb
         reload), promoting the newest release of every yuno. An agent of
         SDK 7.28.11 or later restarts only the yunos whose launch changed;
         an older one SIGKILLs and restarts every yuno of the node.
         An agent of SDK 7.38.0 or later refuses it, and restarts nothing,
         when a yuno that it would restart says that it is busy. The rows
         stay registered: run upgrade-yunos again later, or with
         --ignore-busy.
      6. With --check-after N: wait until the agent ended the restart (SDK
         7.38.0+ says it), wait N seconds, then check-yunos with since=
         the start of this run. Each yuno that is not ok is printed with its
         verdict (not running, wrong release, not playing, restarted), and
         the exit code is 1. With SDK 7.44.0+, how a yuno that is not
         running or restarted ended, and its last error, are printed too.
         The exit code is 1 too when the check could not be made (no
         answer, an error of the agent). An agent older than SDK 7.34.40
         has no check-yunos: the check is said to be not available, and the
         exit code is 0.
    """
    started_at = int(time.time())
    ycommand = ycommand_path()
    if not ycommand:
        print("[red]Error: ycommand not found in PATH.[/red]")
        raise typer.Exit(code=1)

    if node:
        # The tunnel has to outlive this block (every step below talks to the
        # agent), and the body uses `url` in a dozen places. Rather than wrap
        # ~60 lines in a with-statement, tie the teardown to process exit:
        # atexit runs on normal return and on the SystemExit that typer.Exit
        # raises, which is every way this command finishes.
        conn = resolve_node_connection(node, url, tunnel).__enter__()
        atexit.register(conn.__exit__, None, None, None)
        set_agent_flags(conn)
        url = conn.url

    # 1) find-new-yunos preview. Suppress the raw JSON echo; we render our
    #    own formatted list from the parsed preview below. It goes FIRST: with
    #    nothing new to register there is nothing to roll back to, so no snap
    #    is shot -- a snap shot for nothing tags every current record (and
    #    clones the ones another snap already tagged) for no reason.
    ok, out = run_ycommand(ycommand, url, "find-new-yunos", dry_run, echo_output=False)
    if not ok and not dry_run:
        print("[red]Error: find-new-yunos failed.[/red]")
        raise typer.Exit(code=1)
    to_create = []
    registered = []
    if not dry_run:
        try:
            preview = _parse_leading_json(out)
        except (ValueError, json.JSONDecodeError):
            preview = []
        if not isinstance(preview, list) or not preview:
            print("[green]No new yunos to activate. Nothing to do.[/green]")
            raise typer.Exit(code=0)
        to_create, registered = split_find_new_yunos_preview(preview)
        if to_create:
            print(f"[cyan]{len(to_create)} new yuno row(s) would be created:[/cyan]")
            for line in to_create:
                print(f"  {line}")
        if registered:
            print(f"[cyan]{len(registered)} yuno row(s) already registered, pending promotion:[/cyan]")
            for line in registered:
                print(f"  {line}")

        # 2) Confirm.
        if to_create:
            question = "Create these new yuno rows?"
        else:
            question = "Promote these already registered yunos?"
        if not yes and not typer.confirm(question, default=False):
            print("[yellow]Aborted: no snap shot, no rows created, no restart.[/yellow]")
            raise typer.Exit(code=1)

    # 3) Rollback snapshot, only now that there IS something to roll back.
    #    Never stack a new snap on an already-active one: if a snap is active
    #    (e.g. a prior activate-snap rollback in progress), reuse it as the
    #    rollback point instead of shooting another. Otherwise fall back to the
    #    by-name idempotency check.
    if not no_snap:
        active = active_snap_name(ycommand, url)
        if active:
            print(f"[yellow]Snap '{active}' is already active; reusing it as the rollback point "
                  f"(not shooting a new one).[/yellow]")
        else:
            name = snap_name or f"pre-upgrade-{datetime.now():%Y%m%d}"
            exists = snap_exists(ycommand, url, name)
            if exists:
                print(f"[yellow]Snap '{name}' already exists; reusing it as the rollback point.[/yellow]")
            else:
                ok, _ = run_ycommand(
                    ycommand, url,
                    f"shoot-snap name={name} description=before-upgrade-yunos",
                    dry_run,
                )
                if not ok and not dry_run:
                    print("[red]Error: shoot-snap failed; aborting before any change.[/red]")
                    raise typer.Exit(code=1)

    # 4) Create the new yuno rows.
    # Rows the agent marks as already registered are not created again
    # (create=1 skips them), so with nothing else there is nothing to run:
    # straight on to the promotion.
    if not dry_run and not to_create:
        print(f"[green]{upgrade_rows_summary(0, len(registered))}: "
              f"nothing to create, proceeding to promote.[/green]")
    else:
        _create_new_yuno_rows(ycommand, url, dry_run, to_create, registered)

    # 5) deactivate-snap -> restart_nodes() on the agent.
    promote = "deactivate-snap ignore_busy=1" if ignore_busy else "deactivate-snap"
    ok, _ = run_ycommand(ycommand, url, promote, dry_run)
    if not ok and not dry_run:
        print("[red]Error: deactivate-snap failed.[/red]")
        raise typer.Exit(code=1)

    if dry_run:
        if check_after is not None:
            print(f"[cyan]>> wait {check_after} s, then ycommand -c 'check-yunos since={started_at}'[/cyan]")
            print("   [dim](dry-run, not executed)[/dim]")
        print("[yellow]upgrade-yunos dry-run: nothing was run on the agent.[/yellow]")
        return
    print("[green]upgrade-yunos done: new releases promoted, their yunos restarted.[/green]")

    # 6) check-yunos after a wait: whether the deploy went well.
    if check_after is not None:
        wait_restart_end(ycommand, url, started_at)
        print(f"Waiting {check_after} s for the yunos to come up...")
        time.sleep(check_after)
        if check_yunos_after_upgrade(ycommand, url, started_at) is False:
            raise typer.Exit(code=1)


RESTART_WAIT_MAX = 900  # seconds: more than the agent waits for the yunos that it stopped


def wait_restart_end(ycommand, url, since):
    """
    Wait until the restart of deactivate-snap ended: `restarting` of
    check-yunos (SDK 7.38.0+) is true while a yuno that the agent stopped is
    not gone, or not launched again. With an orderly stop
    (timeout_orderly_stop of the agent) that can be longer than the wait of
    --check-after. An agent that does not say it is not waited for.
    """
    said = False
    until = time.monotonic() + RESTART_WAIT_MAX
    while True:
        out = ask_check_yunos(ycommand, url, since, quiet=said)
        try:
            data = _parse_leading_json(_ANSI_RE.sub("", out or ""))
        except (ValueError, json.JSONDecodeError):
            return  # the check that follows says it
        if not isinstance(data, dict) or not data.get("restarting"):
            return
        if time.monotonic() >= until:
            print(f"[yellow]   The restart did not end in {RESTART_WAIT_MAX} s: checked as it is.[/yellow]")
            return
        if not said:
            print("Waiting for the end of the restart...")
            said = True
        time.sleep(1)


def ask_check_yunos(ycommand, url, since, quiet=False):
    """
    The stdout of `ycommand -c '*check-yunos since=<since>'` (the data as
    json), or None when ycommand cannot run (said). quiet: the command is not
    printed.
    """
    cmd = [ycommand] + ycmd_conn_flags(url)
    cmd += ["-c", f"*check-yunos since={since}"]
    if not quiet:
        print(f"[cyan]>> ycommand -c 'check-yunos since={since}'[/cyan]")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[red]   ERROR: {e}[/red]")
        return None
    return res.stdout or ""


def say_check_not_made(since):
    print(f"[red]   The check could not be made. The new releases are promoted: ask the agent "
          f"again with 'check-yunos since={since}'.[/red]")


def how_the_yuno_ended(row):
    """
    Why a yuno of check-yunos does not run, or was launched again: how its
    last process ended and its last ERROR (SDK 7.44.0+). "" when the agent
    does not say it, and for the other verdicts: there the end is not the
    problem.
    """
    end = row.get("end")
    if not end or row.get("verdict") not in ("not running", "restarted"):
        return ""
    if end == "exited":
        text = f"exited with code {row.get('end_exit_code')}"
    elif end == "killed":
        number = row.get("end_signal")
        try:
            text = f"killed by signal {number} ({signal.Signals(number).name})"
        except ValueError:
            text = f"killed by signal {number}"
    else:
        text = str(end)     # stopped, not launched
    if row.get("verdict") == "not running" and row.get("end_relaunch"):
        text += ", its watcher launches it again"
    if row.get("end_last_error"):
        text += f". Its last error: {row['end_last_error']}"
    return text


def check_yunos_after_upgrade(ycommand, url, since):
    """
    Step 6 of upgrade-yunos: ask the agent whether the deploy went well
    (check-yunos, SDK 7.34.40+), counting the opens of each yuno after
    `since`. True when every yuno is ok. False when one is not (each such
    yuno printed, with how it ended), and when the check could not be made
    (said): a deploy that nobody checked is not a good one. None when the
    agent has no check-yunos (said).
    """
    out = ask_check_yunos(ycommand, url, since)
    if out is None:
        say_check_not_made(since)
        return False
    text = _ANSI_RE.sub("", out)
    if "command not available" in text:
        print("[yellow]   The agent has no check-yunos (it comes with SDK 7.34.40): "
              "the check is not available.[/yellow]")
        return None
    try:
        data = _parse_leading_json(text)
    except (ValueError, json.JSONDecodeError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("yunos"), list):
        print(f"[red]   ERROR: check-yunos gave no data: {escape(text.strip()[:300])}[/red]")
        say_check_not_made(since)
        return False
    for row in data["yunos"]:
        if row.get("verdict") != "ok":
            print(f"[red]   {row.get('id')} {row.get('yuno_role')}^{row.get('yuno_name')} "
                  f"({row.get('realm_id')}): {row.get('verdict')}, release "
                  f"{row.get('running_release') or '-'} (expected {row.get('expected_release')}), "
                  f"restarts {row.get('restarts')}[/red]")
            ended = how_the_yuno_ended(row)
            if ended:
                print(f"[red]      {escape(ended)}[/red]")
    counts = data.get("counts") or {}
    summary = ", ".join(f"{k} {v}" for k, v in counts.items() if v)
    if data.get("all_ok"):
        print(f"[green]   check-yunos: {data.get('checked')} yunos, all ok.[/green]")
        return True
    print(f"[red]   check-yunos: {data.get('checked')} yunos, NOT all ok: {summary}.[/red]")
    return False


def _create_new_yuno_rows(ycommand, url, dry_run, to_create, registered):
    """
    Step 4 of upgrade-yunos: find-new-yunos create=1, and its one-line
    summary. Raises typer.Exit on a failure that is not idempotent.
    """
    # Suppress the verbose created-node table; print a one-line summary instead.
    ok, out = run_ycommand(ycommand, url, "find-new-yunos create=1", dry_run, echo_output=False)
    # Resumed upgrade against an agent before SDK 7.25.5 (since then the agent
    # marks those rows itself, see split_find_new_yunos_preview): a prior run
    # already registered the new yuno rows but never promoted them
    # (deactivate-snap missing). The preview still lists them because the OLD
    # primary rows survive and a newer binary is found for each, so create=1
    # re-runs create-yuno and the agent answers "Yuno already exists" (result<0).
    # That is idempotent: the rows are already there. Don't abort — fall through to
    # deactivate-snap, the step that actually promotes them. Only a non-idempotent
    # failure aborts, so a genuine create-yuno error still fails closed.
    already = out is not None and "already exists" in out
    if not ok and not dry_run and out:
        # Surface the agent's comments (suppressed above) so a mixed or genuine
        # failure is never hidden behind the idempotent fall-through.
        print(f"[dim]{out}[/dim]")
    if not ok and not already and not dry_run:
        print("[red]Error: find-new-yunos create=1 failed; aborting before restart.[/red]")
        raise typer.Exit(code=1)
    if not dry_run:
        if already:
            print("[yellow]New yuno row(s) already registered by a prior run; "
                  "proceeding to promote.[/yellow]")
        else:
            print(f"[green]{upgrade_rows_summary(len(to_create), len(registered))}.[/green]")


#--------------------------------------------------#
#   The SPAs of a node
#
#   upload-gui, rollback-gui and list-guis of the agent (SDK 7.34.48+),
#   delete-gui (SDK 7.34.50+): a SPA is published through the agent, with
#   no rsync and no SSH, so a sealed node takes it too. The agent takes the
#   bundle in parts, checks its sha256, unpacks it beside /yuneta/gui/<fqdn>
#   and exchanges the two directories in one step, keeping the last 3
#   versions.
#--------------------------------------------------#
SPA_PART_MIB_DEFAULT = 8
SPA_PART_MIB_MAX = 64
SPA_PART_TIMEOUT = 600      # seconds, for each part


def ycommand_comment(out):
    """The last line of a ycommand answer, the comment of the agent, with no ANSI."""
    lines = [line.strip() for line in _ANSI_RE.sub("", out or "").splitlines() if line.strip()]
    if not lines:
        return ""
    return lines[-1]


def spa_agent_url(node, url, tunnel):
    """
    The url of the agent of a SPA command. With --node, the connection of
    the node is opened (its tunnel too) and recorded for every ycommand call,
    and closed when the process exits.
    """
    if not node:
        return url
    conn = resolve_node_connection(node, url, tunnel).__enter__()
    atexit.register(conn.__exit__, None, None, None)
    set_agent_flags(conn)
    return conn.url


def say_spa_command_failed(command, out, sdk="7.34.48"):
    """The answer of a SPA command that failed, and a hint when the agent is too old."""
    if out:
        print(f"[dim]{escape(out)}[/dim]")
    if "command not available" in (out or ""):
        print(f"[yellow]The agent has no {command}: it needs SDK {sdk} or newer.[/yellow]")


def spa_served_by_text(row):
    """
    Which files of the web server serve a SPA (list-guis, SDK 7.34.50+), or
    "" when the agent does not say it.
    """
    served_by = row.get("served_by")
    if not isinstance(served_by, list):
        return ""
    if not served_by:
        return "not served by the web server"
    names = []
    for user in served_by:
        name = user.get("name") if isinstance(user, dict) else None
        if name and name not in names:
            names.append(name)
    return "served by " + ", ".join(names)


def spa_state_after_failure(fqdn, node, last_part, out):
    """
    What is in place after an upload-gui that failed. The agent exchanges the
    SPA when it has the last part, so only that part can leave a doubt, and
    only with no answer of the agent: each error that it answers is from
    before the exchange.
    """
    if not last_part or is_error_answer(out):
        return "The SPA in place did not change."
    return (f"The agent did not answer the last part, so the new SPA can be in place already. "
            f"Look at the time of {fqdn} in 'yunetas list-guis{' --node ' + node if node else ''}' "
            f"before you publish it again: each publish keeps the one before.")


def spa_target_text(node, url):
    if node:
        return f"node '{node}'"
    return url or "the local agent"


@app.command(
    name="publish-gui",
    rich_help_panel=PANEL_DEPLOY,
    short_help="Publish the dist/ of a SPA to /yuneta/gui/<fqdn> of a node, through its agent.",
)
def publish_gui(
    dist: Path = typer.Argument(..., help="The directory to publish: the dist/ of the SPA, built."),
    fqdn: str = typer.Option(
        ..., "--fqdn", "-f", help="The vhost: the files go to /yuneta/gui/<fqdn> of the node."
    ),
    part_size: int = typer.Option(
        SPA_PART_MIB_DEFAULT, "--part-size", min=1, max=SPA_PART_MIB_MAX,
        help="MiB of each part of the bundle."
    ),
    exclude: Optional[List[str]] = typer.Option(
        None, "--exclude", "-x",
        help="Leave out what matches this pattern of fnmatch: the path relative to the directory, "
             "or the last name of it ('*.map'). Give it again for more patterns."
    ),
    hidden: bool = typer.Option(
        False, "--hidden",
        help="Publish the hidden files and directories too (.env, .git). Without it they are "
             "refused, but .well-known at the top is not."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before publishing."),
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="ycommand url (default: ws://127.0.0.1:1991)."
    ),
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to publish on (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Make the bundle and print the agent commands without running them."
    ),
):
    """
    Publish the dist/ of a SPA to /yuneta/gui/<fqdn> of a node, through the
    command upload-gui of its agent (SDK 7.34.48+). No rsync and no SSH.

      1. Check the fqdn (a-z, 0-9, '.' and '-', 200 bytes at most) and the
         directory: a symbolic link or a special file in it is refused
         here, as the agent would refuse it. A hidden name (.env, .git) is
         refused too, because the web server can give it to anybody: leave
         it out with --exclude, or publish it with --hidden. The directory
         .well-known at the top is published. What --exclude matches is left
         out first ('--exclude "*.map"': no source maps).
      2. Make a tar.gz of the directory in a private temporary directory,
         with its sha256. A bundle over 512 MiB is refused.
      3. Ask for confirmation (skip it with --yes).
      4. Send the bundle in parts of --part-size MiB (8 by default), one
         upload-gui each. The agent checks the sha256 when the last part
         arrives, unpacks the bundle beside the SPA and exchanges the two
         directories in one step. It keeps the old version.

    A part that fails stops the command with exit code 1, and the SPA in
    place does not change: run it again, it starts from the first part. When
    the last part gets no answer (a timeout, a connection lost), the new SPA
    can be in place already: 'yunetas list-guis' shows its time.
    'yunetas rollback-gui --fqdn <fqdn>' puts the previous version back.
    """
    ycommand = ycommand_path()
    if not ycommand:
        print("[red]Error: ycommand not found in PATH.[/red]")
        raise typer.Exit(code=1)

    problem = spa_bundle.fqdn_problem(fqdn)
    if problem:
        print(f"[red]Error: --fqdn {escape(problem)}.[/red]")
        raise typer.Exit(code=1)
    if not dist.is_dir():
        print(f"[red]Error: '{escape(str(dist))}' is not a directory.[/red]")
        raise typer.Exit(code=1)

    excluded = []
    files, problems = spa_bundle.dist_entries(str(dist), exclude or (), excluded, hidden)
    if problems:
        print(f"[red]Error: these entries of '{escape(str(dist))}' cannot be published:[/red]")
        for line in problems[:20]:
            print(f"  {escape(line)}")
        if len(problems) > 20:
            print(f"  ... and {len(problems) - 20} more")
        raise typer.Exit(code=1)
    nfiles = sum(1 for rel in files if os.path.isfile(os.path.join(dist, rel)))
    if nfiles == 0:
        print(f"[red]Error: '{escape(str(dist))}' has no file to publish.[/red]")
        raise typer.Exit(code=1)
    if "index.html" not in files:
        print(f"[yellow]Warning: '{escape(str(dist))}' has no index.html at its top.[/yellow]")

    tmp = tempfile.mkdtemp(prefix="yunetas-publish-gui-")
    try:
        bundle = os.path.join(tmp, "bundle.tar.gz")
        spa_bundle.make_bundle(str(dist), files, bundle)
        size = os.path.getsize(bundle)
        if size > spa_bundle.GUI_MAX_BYTES:
            print(f"[red]Error: the bundle is {spa_bundle.size_text(size)}: the agent takes "
                  f"{spa_bundle.size_text(spa_bundle.GUI_MAX_BYTES)} at most.[/red]")
            raise typer.Exit(code=1)
        sha256 = spa_bundle.file_sha256(bundle)
        part_bytes = part_size * 1024 * 1024
        offsets = spa_bundle.part_offsets(size, part_bytes)
        target = spa_target_text(node, url)
        left_out = ""
        if excluded:
            left_out = f" ({len(excluded)} {'entry' if len(excluded) == 1 else 'entries'} left out by --exclude)"
        print(f"[cyan]{nfiles} file(s) of '{escape(str(dist))}'{left_out}: a bundle of "
              f"{spa_bundle.size_text(size)} in {len(offsets)} part(s), sha256 {sha256}[/cyan]")

        if not dry_run and not yes:
            if not typer.confirm(f"Publish it as {fqdn} on {target}?", default=False):
                print("[yellow]Aborted: nothing was sent.[/yellow]")
                raise typer.Exit(code=1)

        url = spa_agent_url(node, url, tunnel)
        for i, offset in enumerate(offsets, start=1):
            part = os.path.join(tmp, "part-%04d" % i)
            if not dry_run:
                spa_bundle.write_part(bundle, offset, part_bytes, part)
            ok, out = run_ycommand(
                ycommand, url,
                f"upload-gui fqdn={fqdn} sha256={sha256} size={size} offset={offset} content64=$$({part})",
                dry_run, timeout=SPA_PART_TIMEOUT, echo_output=False,
            )
            if dry_run:
                continue
            os.remove(part)     # sent: the bundle and one part at most are on disk
            if not ok:
                say_spa_command_failed("upload-gui", out)
                print(f"[red]Error: upload-gui failed at part {i} of {len(offsets)}. "
                      f"{spa_state_after_failure(fqdn, node, i == len(offsets), out)}[/red]")
                raise typer.Exit(code=1)
            print(f"[green]{escape(ycommand_comment(out))}[/green]")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if dry_run:
        print("[yellow]publish-gui dry-run: nothing was sent to the agent.[/yellow]")
        return
    print(f"[dim]To put the previous version back: yunetas rollback-gui --fqdn {fqdn}"
          f"{' --node ' + node if node else ''}[/dim]")


@app.command(
    name="rollback-gui",
    rich_help_panel=PANEL_DEPLOY,
    short_help="Put back the previous version of a SPA of a node, through its agent.",
)
def rollback_gui(
    fqdn: str = typer.Option(..., "--fqdn", "-f", help="The vhost (/yuneta/gui/<fqdn> of the node)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before the rollback."),
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="ycommand url (default: ws://127.0.0.1:1991)."
    ),
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to act on (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Print the agent command without running it."
    ),
):
    """
    Put back the previous version of a SPA, with the command rollback-gui of
    the agent (SDK 7.34.48+). The agent exchanges the SPA with its newest
    previous version in one step. What was in place becomes the newest
    previous version, so a second rollback goes forward again.
    """
    ycommand = ycommand_path()
    if not ycommand:
        print("[red]Error: ycommand not found in PATH.[/red]")
        raise typer.Exit(code=1)
    problem = spa_bundle.fqdn_problem(fqdn)
    if problem:
        print(f"[red]Error: --fqdn {escape(problem)}.[/red]")
        raise typer.Exit(code=1)
    if not dry_run and not yes:
        if not typer.confirm(f"Put back the previous version of {fqdn} on {spa_target_text(node, url)}?",
                             default=False):
            print("[yellow]Aborted: nothing changed.[/yellow]")
            raise typer.Exit(code=1)
    url = spa_agent_url(node, url, tunnel)
    ok, out = run_ycommand(ycommand, url, f"rollback-gui fqdn={fqdn}", dry_run, echo_output=False)
    if dry_run:
        return
    if not ok:
        say_spa_command_failed("rollback-gui", out)
        print("[red]Error: rollback-gui failed.[/red]")
        raise typer.Exit(code=1)
    print(f"[green]{escape(ycommand_comment(out))}[/green]")


@app.command(
    name="delete-gui",
    rich_help_panel=PANEL_DEPLOY,
    short_help="Delete a SPA of a node and its previous versions, through its agent.",
)
def delete_gui(
    fqdn: str = typer.Option(..., "--fqdn", "-f", help="The vhost (/yuneta/gui/<fqdn> of the node)."),
    force: bool = typer.Option(
        False, "--force", help="Delete it although a vhost of the web server still serves it."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before deleting."),
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="ycommand url (default: ws://127.0.0.1:1991)."
    ),
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to act on (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Show the SPA and print the agent command without running it."
    ),
):
    """
    Delete a SPA of a node, with the command delete-gui of the agent (SDK
    7.34.50+): /yuneta/gui/<fqdn>, its previous versions, and an upload in
    progress. There is no way back: to have it again, publish it again.

    The agent refuses while a vhost of the web server serves the directory
    (a root or an alias in it). Delete the vhost first
    (delete-webserver-conf of the agent), or give --force. Before asking,
    the command shows the SPA as list-guis sees it.
    """
    ycommand = ycommand_path()
    if not ycommand:
        print("[red]Error: ycommand not found in PATH.[/red]")
        raise typer.Exit(code=1)
    problem = spa_bundle.fqdn_problem(fqdn)
    if problem:
        print(f"[red]Error: --fqdn {escape(problem)}.[/red]")
        raise typer.Exit(code=1)
    target = spa_target_text(node, url)
    url = spa_agent_url(node, url, tunnel)

    ok, out = run_ycommand(ycommand, url, "list-guis", echo_output=False)
    try:
        rows = _parse_leading_json(out) if ok else None
    except (ValueError, json.JSONDecodeError):
        rows = None
    if isinstance(rows, list):
        row = next((r for r in rows if isinstance(r, dict) and r.get("fqdn") == fqdn), None)
        if row:
            mtime = row.get("mtime")
            when = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if isinstance(mtime, int) else "?"
            line = f"{fqdn}: published {when}, previous {row.get('previous', 0)}"
            served = spa_served_by_text(row)
            if served:
                line += f", {served}"
            print(f"[cyan]{escape(line)}[/cyan]")
        else:
            print(f"[yellow]list-guis does not show {escape(fqdn)} in place: the agent removes what "
                  f"is left of it, if anything.[/yellow]")

    if not dry_run and not yes:
        if not typer.confirm(f"Delete the SPA {fqdn} and its previous versions on {target}? "
                             f"There is no way back.", default=False):
            print("[yellow]Aborted: nothing changed.[/yellow]")
            raise typer.Exit(code=1)
    command = f"delete-gui fqdn={fqdn}" + (" force=1" if force else "")
    ok, out = run_ycommand(ycommand, url, command, dry_run, echo_output=False)
    if dry_run:
        return
    if not ok:
        say_spa_command_failed("delete-gui", out, sdk="7.34.50")
        if "force=1" in (out or ""):
            print("[yellow]Delete the vhost first, or give --force.[/yellow]")
        print("[red]Error: delete-gui failed.[/red]")
        raise typer.Exit(code=1)
    print(f"[green]{escape(ycommand_comment(out))}[/green]")


@app.command(
    name="list-guis",
    rich_help_panel=PANEL_DEPLOY,
    short_help="The SPAs of a node: when each was published, its previous versions, its vhosts.",
)
def list_guis(
    url: Optional[str] = typer.Option(
        None, "--url", "-u", help="ycommand url (default: ws://127.0.0.1:1991)."
    ),
    node: Optional[str] = typer.Option(
        None, "--node", "-N", help="Registered node to ask (see 'yunetas list-nodes')."
    ),
    tunnel: bool = typer.Option(
        False, "--tunnel", help="Force the node's SSH tunnel even if it also has a url."
    ),
):
    """
    The SPAs of a node, with the command list-guis of the agent (SDK
    7.34.48+): each directory /yuneta/gui/<fqdn>, the time of its last
    change, the number of its previous versions, and the bytes of an upload
    in progress. With an agent of SDK 7.34.50+, also the files of the web
    server whose root serves it, or "not served by the web server": a
    directory that no vhost serves is a candidate for 'yunetas delete-gui'.
    """
    ycommand = ycommand_path()
    if not ycommand:
        print("[red]Error: ycommand not found in PATH.[/red]")
        raise typer.Exit(code=1)
    url = spa_agent_url(node, url, tunnel)
    ok, out = run_ycommand(ycommand, url, "list-guis", echo_output=False)
    try:
        rows = _parse_leading_json(out) if ok else None
    except (ValueError, json.JSONDecodeError):
        rows = None
    if not isinstance(rows, list):
        say_spa_command_failed("list-guis", out)
        print("[red]Error: list-guis failed.[/red]")
        raise typer.Exit(code=1)
    if not rows:
        print("[yellow]No SPA on the node.[/yellow]")
        return
    width = max(len(str(r.get("fqdn", ""))) for r in rows)
    for r in sorted(rows, key=lambda r: str(r.get("fqdn", ""))):
        mtime = r.get("mtime")
        when = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if isinstance(mtime, int) else "?"
        line = f"  {str(r.get('fqdn', '')):<{width}}  {when}  previous {r.get('previous', 0)}"
        uploading = r.get("uploading") or 0
        if uploading:
            line += f"  uploading {spa_bundle.size_text(uploading)}"
        served = spa_served_by_text(r)
        if served:
            line += f"  {served}"
        print(escape(line))


#--------------------------------------------------#
#   The agents of this node
#
#   Every node runs yuneta_agent plus yuneta_agent22, a deliberate
#   redundancy: the spare is the only way into a node whose main agent is
#   broken. A build from source installs both binaries straight into
#   /yuneta/agent while the old processes go on running, and nothing said
#   so: a spare ran a fixed bug for five days on four nodes.
#
#   A replaced binary is told EXACTLY by /proc/<pid>/exe ending in
#   " (deleted)": Linux refuses to write into a running binary (ETXTBSY), so
#   every replacement goes through an unlink (the test of
#   tools/agent/audit-agents.sh).
#
#   The restart is a command of its own and never automatic after a build:
#   the release suite builds on a node in a worktree of its own, and an
#   automatic restart would load that build into the node's agents.
#--------------------------------------------------#
AGENT_DIR = "/yuneta/agent"
AGENT_BACKUP_DIR = os.path.join(AGENT_DIR, "backups")
AGENT22_JSON = os.path.join(AGENT_DIR, "yuneta_agent22.json")
AGENTS = [("yuneta_agent", "main"), ("yuneta_agent22", "spare")]
AGENT_RESTART_TIMEOUT = 60      # seconds, for each wait of a restart


def read_cmdline(path):
    """
    The argv in /proc/<pid>/cmdline. Decoded as the filesystem does
    (os.fsdecode), so an argument that is not UTF-8 neither raises nor
    changes: an agent run by hand is started again with this argv.
    """
    with open(path, "rb") as f:
        return [os.fsdecode(a) for a in f.read().split(b"\0") if a]


def sudo_ready():
    """
    True when `sudo -n` works. On a terminal, sudo asks for the password
    first: it keeps the answer for the calls that follow.
    """
    try:
        res = subprocess.run(["sudo", "-n", "true"], capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=30)
        if res.returncode == 0:
            return True
        if not sys.stdin.isatty():
            return False
        print("The agents have systemd units: sudo asks for your password.")
        return subprocess.run(["sudo", "-v"]).returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[red]Error: cannot run sudo: {escape(str(e))}[/red]")
        return False


def run_with_sudo(cmd):
    """
    Run `cmd`, a `sudo -n` of systemctl. The password is asked only when sudo
    says that it needs it: a site can limit the sudo of yuneta to these
    commands, and then `sudo -n true` fails and yuneta has no password to give.
    """
    env = dict(os.environ, LC_ALL="C")      # sudo translates its errors

    def run():
        return subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              env=env, timeout=AGENT_RESTART_TIMEOUT * 2)

    res = run()
    # The words of sudo and the ones of sudo-rs
    if res.returncode != 0 and re.search(
            r"^sudo: .*(password|authentication) is required", res.stderr, re.MULTILINE) and sudo_ready():
        res = run()
    return res


def as_owner_cmd(uid, *args):
    """The command that runs `args` as the user `uid` (sudo -n)."""
    return ["sudo", "-n", "-u", f"#{uid}"] + list(args)


def read_exe_as_owner(pid, uid):
    """The exe of another user's process, read as that user, or None."""
    try:
        res = subprocess.run(as_owner_cmd(uid, "readlink", f"/proc/{pid}/exe"),
                             capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.rstrip("\n") if res.returncode == 0 and res.stdout.strip() else None


def agent_processes(name, as_owner=False):
    """
    The processes named `name` (matched by name, like `pgrep -x`), as dicts:
    pid, ppid, uid, exe (None when unreadable: another user's process),
    stale (exe ends in " (deleted)") and cmdline (argv list, or None).
    With `as_owner`, the exe of another user's process is read with sudo.
    A process that ended and waits for its parent (a zombie) is not one: in a
    container whose first process collects nobody it stays for ever.
    """
    out = []
    try:
        entries = os.listdir("/proc")
    except OSError as e:
        print(f"[red]Error: cannot list /proc: {e}[/red]")
        raise typer.Exit(code=1)
    for entry in entries:
        if not entry.isdigit():
            continue
        base = os.path.join("/proc", entry)
        try:
            with open(os.path.join(base, "comm")) as f:
                if f.read().strip() != name:
                    continue
            with open(os.path.join(base, "stat")) as f:
                # The comm field may hold spaces; state and ppid come after it.
                state, ppid = f.read().rsplit(")", 1)[1].split()[:2]
                ppid = int(ppid)
            uid = os.stat(base).st_uid
        except (OSError, ValueError, IndexError):
            continue    # gone meanwhile
        if state in ("Z", "X"):
            continue    # ended: its parent did not collect it yet
        try:
            exe = os.readlink(os.path.join(base, "exe"))
        except OSError:
            exe = read_exe_as_owner(entry, uid) if as_owner else None
        try:
            cmdline = read_cmdline(os.path.join(base, "cmdline"))
        except OSError:
            cmdline = None
        out.append({
            "pid": int(entry),
            "ppid": ppid,
            "uid": uid,
            "exe": exe,
            "stale": bool(exe) and exe.endswith(" (deleted)"),
            "cmdline": cmdline,
        })
    return out


def agent_watcher(procs):
    """The watcher of an agent: the process whose parent is not one of them."""
    pids = {p["pid"] for p in procs}
    for p in procs:
        if p["ppid"] not in pids:
            return p
    return procs[0] if procs else None


def unit_main_pid(name):
    """MainPID of the systemd unit `name`, or 0 (no unit, or not running in it)."""
    if not shutil.which("systemctl"):
        return 0
    try:
        res = subprocess.run(
            ["systemctl", "show", "-p", "MainPID", "--value", name],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30,
        )
        return int((res.stdout or "0").strip() or 0)
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0


def unit_exists(name):
    """
    True when systemd has the native unit `name` (the package's
    yuneta_agent.service, yuneta_agent22.service). A unit that systemd made
    from a SysV script (SourcePath set) does not count: that node starts its
    agents with --start.
    """
    if not shutil.which("systemctl"):
        return False
    try:
        res = subprocess.run(
            ["systemctl", "show", "-p", "LoadState", "-p", "SourcePath", name],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    props = dict(
        line.split("=", 1) for line in (res.stdout or "").splitlines() if "=" in line
    )
    return props.get("LoadState") == "loaded" and not props.get("SourcePath")


def agent_binary_uid(name):
    """The owner (uid) of the agent's binary on disk, or None when it is not there."""
    try:
        return os.stat(os.path.join(AGENT_DIR, name)).st_uid
    except OSError:
        return None


def agent_disk_version(name):
    """The version of the binary on disk ('yuneta_agent 7.27.4 <date>'), or '?'."""
    try:
        res = subprocess.run(
            [os.path.join(AGENT_DIR, name), "--version"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30,
        )
        fields = (res.stdout or "").split()
        return fields[1] if len(fields) > 1 else "?"
    except (OSError, subprocess.SubprocessError):
        return "?"


def agent_config_file(name, cmdline):
    """The --config-file of an agent's command line, or its default."""
    args = cmdline or []
    for i, a in enumerate(args):
        if a.startswith("--config-file="):
            return a.split("=", 1)[1]
        if a == "--config-file" and i + 1 < len(args):
            return args[i + 1]
    return os.path.join(AGENT_DIR, f"{name}.json")


def agent_state(name, role, as_owner=False):
    """What restart-agents needs to know about one agent."""
    procs = agent_processes(name, as_owner)
    watcher = agent_watcher(procs)
    state = {
        "name": name,
        "role": role,
        "procs": procs,
        "running": bool(procs),
        "readable": all(p["exe"] is not None for p in procs),
        "stale": any(p["stale"] for p in procs),
        "uid": watcher["uid"] if watcher else None,
        "watcher": watcher,
        "in_unit": False,
        "cmdline": watcher["cmdline"] if watcher else None,
    }
    if watcher:
        state["in_unit"] = unit_main_pid(name) == watcher["pid"]
    return state


def report_stale_agents():
    """
    After a build: say which agents of this node run a binary the build
    replaced. Read-only; the restart is 'yunetas restart-agents'.
    """
    if not os.path.isdir(AGENT_DIR):
        return
    stale = []
    unreadable = []
    for name, role in AGENTS:
        state = agent_state(name, role)
        if not state["running"]:
            continue
        if not state["readable"]:
            unreadable.append(name)
        elif state["stale"]:
            stale.append(name)
    if stale:
        final_messages.append(
            f"[bold yellow]WARNING: {' and '.join(stale)} run a binary that is no longer "
            f"on disk (replaced by a build). If this build is the one the node must run, "
            f"restart them with 'yunetas restart-agents' (the main agent first, then the "
            f"spare).[/bold yellow]"
        )
    if unreadable:
        final_messages.append(
            f"[yellow]Cannot tell whether {' and '.join(unreadable)} run the binary on disk: "
            f"they run as another user. 'yunetas restart-agents -n' says it (with sudo). If this "
            f"build is the one the node must run, restart them with 'yunetas restart-agents'."
            f"[/yellow]"
        )


def is_development_machine():
    """
    The mark of agent22's json, "Agent22.development_machine": true (the
    key in any case, as the agent reads it). A development machine keeps
    no copy of its agents. A json that cannot be read carries no mark: the
    copy is kept.
    """
    try:
        with open(AGENT22_JSON, encoding="utf-8") as f:
            config = json.load(f)
    except (OSError, ValueError):
        return False
    glob_section = config.get("global") if isinstance(config, dict) else None
    if not isinstance(glob_section, dict):
        return False
    for key, value in glob_section.items():
        if key.lower() != "agent22.development_machine":
            continue
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value != 0
        if isinstance(value, str):
            return value.strip().lower() in ("true", "yes", "on", "1")
        return False
    return False


def backup_running_agent(state):
    """
    Keep the binary the agent runs: once it is restarted, the old binary
    exists nowhere else (the build unlinked it). ONE copy per agent,
    /yuneta/agent/backups/<agent>, replaced at each restart: it keeps the
    name of its role, the only name a yuno runs under. A development
    machine keeps none. False when the copy cannot be made.
    """
    name = state["name"]
    if is_development_machine():
        print(f"[dim]   no copy of the running {name}: a development machine[/dim]")
        return True
    dest = os.path.join(AGENT_BACKUP_DIR, name)
    staged = dest + ".new"
    exe = f"/proc/{state['watcher']['pid']}/exe"
    try:
        if not os.path.isdir(AGENT_BACKUP_DIR):
            os.makedirs(AGENT_BACKUP_DIR)
            # The agents write here too, and they can run as another user
            os.chmod(AGENT_BACKUP_DIR, 0o2775)
        if os.access(exe, os.R_OK):
            shutil.copyfile(exe, staged)
        else:
            with open(staged, "wb") as f:
                res = subprocess.run(as_owner_cmd(state["uid"], "cat", exe), stdout=f,
                                     stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
            if res.returncode != 0:
                raise OSError(res.stderr.decode(errors="replace").strip()
                              or f"sudo exited {res.returncode}")
        os.chmod(staged, 0o755)
        os.replace(staged, dest)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[red]Error: cannot keep the running {name} as {dest}: {escape(str(e))}[/red]")
        if os.path.isdir(AGENT_BACKUP_DIR) and not os.access(AGENT_BACKUP_DIR, os.W_OK):
            print(f"[yellow]   Let its group write there: sudo chmod g+ws {AGENT_BACKUP_DIR}[/yellow]")
        try:
            os.unlink(staged)
        except OSError:
            pass    # the failure is said above; a staged file may not exist
        return False
    print(f"[dim]   kept the running binary as {dest}[/dim]")
    return True


def wait_agent_gone(name, old_pids):
    """Wait until none of `old_pids` runs. True when they are gone."""
    deadline = time.monotonic() + AGENT_RESTART_TIMEOUT
    while time.monotonic() < deadline:
        alive = {p["pid"] for p in agent_processes(name)} & set(old_pids)
        if not alive:
            return True
        time.sleep(0.5)
    return False


def wait_agent_up(name, old_pids):
    """
    Wait until the agent runs again, only new processes, all on the binary on
    disk, and still there 3 s later (not crashing at start). True when so.
    """
    deadline = time.monotonic() + AGENT_RESTART_TIMEOUT
    while time.monotonic() < deadline:
        procs = agent_processes(name, as_owner=True)
        pids = {p["pid"] for p in procs}
        if procs and not (pids & set(old_pids)) and \
                all(p["exe"] and not p["stale"] for p in procs):
            time.sleep(3)
            if {p["pid"] for p in agent_processes(name)} == pids:
                return True
        time.sleep(0.5)
    return False


def agent_answers():
    """True when the local main agent answers a command (default url)."""
    ycommand = ycommand_path()
    if not ycommand:
        print("[red]Error: ycommand not found in PATH: cannot check that the main agent answers.[/red]")
        return False
    deadline = time.monotonic() + AGENT_RESTART_TIMEOUT
    while time.monotonic() < deadline:
        try:
            res = subprocess.run(
                [ycommand, "-c", "*list-realms"],
                capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=15,
            )
            _parse_leading_json(res.stdout)
            if res.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        time.sleep(1)
    print("[red]Error: the main agent does not answer '*list-realms' on its local url.[/red]")
    return False


def agent_env():
    """
    The environment for an agent started by this process: ours without the
    operator's credentials. The agent is long-lived, and so is every yuno it
    launches; they would keep them in /proc/<pid>/environ and in core dumps.
    """
    env = os.environ.copy()
    for key in (ENV_OAUTH_PASSW, ENV_OAUTH_CLIENT_SECRET, ENV_OAUTH_JWT, ENV_YCOMMAND_JWT):
        env.pop(key, None)
    return env


def restart_agent(state, dry_run):
    """
    Restart one agent on the binary on disk: through its systemd unit when it
    runs in it, else with --stop and its own command line again (an agent run
    by hand must not be moved into its unit: `systemctl restart` there starts
    a second agent, which exits "already running" and leaves the old one).
    True when it runs again on the binary on disk.
    """
    name = state["name"]
    old_pids = [p["pid"] for p in state["procs"]]

    if state["in_unit"]:
        cmd = ["sudo", "-n", "systemctl", "restart", name]
        print(f"[cyan]>> {' '.join(cmd)}[/cyan]")
        if dry_run:
            return True
        why = None
        try:
            res = run_with_sudo(cmd)
            if res.returncode != 0:
                why = (res.stderr or res.stdout).strip() or f"exit code {res.returncode}"
        except (OSError, subprocess.SubprocessError) as e:
            why = str(e)
        if why:
            print(f"[red]Error: {escape(why)}[/red]")
            print(f"[yellow]Restart it by hand: sudo systemctl restart {name}[/yellow]")
            return False
    else:
        bin_path = os.path.join(AGENT_DIR, name)
        config = agent_config_file(name, state["cmdline"])
        stop = [bin_path, f"--config-file={config}", "--stop"]
        start = [bin_path] + list((state["cmdline"] or [])[1:])
        if "--start" not in start:
            start = [bin_path, f"--config-file={config}", "--start"]
        print(f"[cyan]>> {' '.join(stop)}[/cyan]")
        print(f"[cyan]>> {' '.join(start)}[/cyan]")
        if dry_run:
            return True
        env = agent_env()
        try:
            subprocess.run(stop, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env=env, timeout=AGENT_RESTART_TIMEOUT)
        except OSError as e:
            print(f"[red]Error: cannot stop {name}: {escape(str(e))}. "
                  f"It was not started again.[/red]")
            return False
        except subprocess.SubprocessError as e:
            # Its --stop did not end, but the agent can be gone: the wait says
            print(f"[yellow]{escape(str(e))}[/yellow]")
        if not wait_agent_gone(name, old_pids):
            print(f"[red]Error: {name} still runs {AGENT_RESTART_TIMEOUT} s after --stop; "
                  f"it was not started again.[/red]")
            return False
        # It daemonizes itself; a session of its own keeps it off this terminal.
        try:
            subprocess.run(start, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True,
                           env=env, timeout=AGENT_RESTART_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"[red]Error: cannot start {name}: {escape(str(e))}[/red]")
            print(f"[yellow]Start it by hand: {escape(' '.join(start))}[/yellow]")
            return False

    if not wait_agent_up(name, old_pids):
        print(f"[red]Error: {name} does not run again on the binary on disk.[/red]")
        return False
    return True


def start_agent(state, dry_run):
    """
    Start an agent that does not run: through its systemd unit when the node
    has one, else with --start and its default configuration, as this user.
    True when it runs on the binary on disk.
    """
    name = state["name"]
    if state["has_unit"]:
        cmd = ["sudo", "-n", "systemctl", "start", name]
        print(f"[cyan]>> {' '.join(cmd)}[/cyan]")
        if dry_run:
            return True
        try:
            res = run_with_sudo(cmd)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"[red]Error: {e}[/red]")
            print(f"[yellow]Start it by hand: sudo systemctl start {name}[/yellow]")
            return False
        if res.returncode != 0:
            print(f"[red]Error: {(res.stderr or res.stdout).strip()}[/red]")
            print(f"[yellow]Start it by hand: sudo systemctl start {name}[/yellow]")
            return False
    else:
        bin_path = os.path.join(AGENT_DIR, name)
        start = [bin_path, f"--config-file={agent_config_file(name, None)}", "--start"]
        print(f"[cyan]>> {' '.join(start)}[/cyan]")
        if dry_run:
            return True
        try:
            # It daemonizes itself; a session of its own keeps it off this terminal.
            subprocess.run(start, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True,
                           env=agent_env(), timeout=AGENT_RESTART_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"[red]Error: cannot start {name}: {e}[/red]")
            return False

    if not wait_agent_up(name, []):
        print(f"[red]Error: {name} does not run after its start.[/red]")
        return False
    return True


def report_failed_main(main_state, spare_name, spare_runs):
    """Say what runs on the node after the main agent failed to come up."""
    main_name = main_state["name"]
    old_pids = {p["pid"] for p in main_state["procs"]}
    now_pids = {p["pid"] for p in agent_processes(main_name)}
    if spare_runs:
        print(f"[red]{spare_name} runs, and is left as it is: it is the way into this node.[/red]")
    elif now_pids & old_pids:
        # systemctl failed, or it outlived --stop: it still serves, on the old binary.
        print(f"[red]{main_name} still runs, on the binary it ran before; "
              f"{spare_name} does not run.[/red]")
    elif now_pids:
        # The old one is gone and the new one never settled (a watcher
        # relaunching a binary that falls) or never answered in time.
        print(f"[red]{main_name} runs on the new binary but does not answer, "
              f"and {spare_name} does not run: no agent answers on this node now. "
              f"Look at its log on the node.[/red]")
    else:
        print(f"[red]{spare_name} does not run: this node has NO agent now. "
              f"Start one of them on the node.[/red]")


@app.command(
    name="restart-agents",
    rich_help_panel=PANEL_DEPLOY,
    short_help="Restart both agents of this node, one at a time. An agent that does not run is started.",
)
def restart_agents(
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Don't ask before restarting."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Show the state and the commands, run nothing."
    ),
    without_spare: bool = typer.Option(
        False, "--without-spare",
        help="Restart the main agent although the spare does not start. If the "
             "main agent then does not come up, the node has no agent at all.",
    ),
):
    """
    Restart both agents of THIS node, whatever the reason: a build replaced
    their binary, or their configuration changed. An agent that does not run
    is started. The order keeps a way into the node at each step:

    1. A spare that does not run is started first.
    2. The main agent is restarted (started, if it does not run). It must run
       the binary on disk and answer a command.
    3. Only then is the spare restarted, unless step 1 started it.

    The spare is the way into a node whose main agent does not come up, so it
    never goes down while the main agent is in doubt. When the spare does not
    start, the main agent is left as it is, unless --without-spare is given.

    An agent that runs in its systemd unit is restarted with 'sudo -n
    systemctl restart <unit>'; one run by hand, with --stop and its own
    command line. An agent that does not run is started with 'sudo -n
    systemctl start <unit>', or with --start on a node with no unit. When a
    build replaced the binary that runs, that binary is kept first as
    /yuneta/agent/backups/<agent>, one copy that the next restart replaces;
    a development machine ("Agent22.development_machine" in agent22's json)
    keeps none.

    Run it as the user of the agents, or as your own user when they run in
    their systemd units: it needs sudo, which asks for your password on a
    terminal. An agent run by hand is restarted by its own user alone.
    """
    me = os.geteuid()

    def of_another_user(s):
        return s["running"] and (not s["readable"] or s["uid"] != me)

    states = [agent_state(name, role) for name, role in AGENTS]
    if me != 0 and any(of_another_user(s) and s["in_unit"] for s in states) and sudo_ready():
        states = [agent_state(name, role, as_owner=True) for name, role in AGENTS]
    main_state, spare_state = states
    main_name = main_state["name"]
    spare_name = spare_state["name"]

    for s in states:
        s["has_unit"] = (not s["running"]) and unit_exists(s["name"])
        if not s["running"]:
            what = "[yellow]NOT RUNNING: it will be started[/yellow]"
        elif not s["readable"]:
            what = "[yellow]cannot tell (another user's process)[/yellow]"
        elif s["stale"]:
            what = f"[yellow]STALE: a restart gives {agent_disk_version(s['name'])}[/yellow]"
        else:
            what = "[green]runs the binary on disk[/green]"
        if s["running"]:
            where = "in its systemd unit" if s["in_unit"] else "outside systemd"
        else:
            where = "has a systemd unit" if s["has_unit"] else "no systemd unit"
        print(f"  [cyan]{s['name']:<16}[/cyan] {s['role']:<6} {what}  [dim]{where}[/dim]")

    # Root is no exception: an agent run by hand is started again by this
    # process, and would come back as root. The unit starts its agent as the
    # user of the unit, whoever asks.
    for s in states:
        if of_another_user(s):
            try:
                owner = pwd.getpwuid(s["uid"]).pw_name
            except (KeyError, TypeError):
                owner = str(s["uid"])
            if s["in_unit"] and me != 0:
                if s["readable"]:
                    continue
                print(f"[red]Error: {s['name']} runs as '{owner}', and sudo does not let this user "
                      f"read or restart it. Run this command as '{owner}', or with a user that "
                      f"can use sudo.[/red]")
                raise typer.Exit(code=1)
            print(f"[red]Error: {s['name']} belongs to '{owner}'. Run this command as '{owner}'.[/red]")
            raise typer.Exit(code=1)

    # An agent with no unit is started by this process, as this user.
    for s in states:
        if s["running"] or s["has_unit"]:
            continue
        if me == 0:
            print(f"[red]Error: {s['name']} has no systemd unit, so this command starts it, "
                  f"and it would run as root. Run this command as the user that owns "
                  f"the agents.[/red]")
            raise typer.Exit(code=1)
        owner_uid = agent_binary_uid(s["name"])
        if owner_uid is not None and owner_uid != me:
            try:
                owner = pwd.getpwuid(owner_uid).pw_name
            except KeyError:
                owner = str(owner_uid)
            print(f"[red]Error: {s['name']} has no systemd unit, so this command starts it "
                  f"as this user, and its binary belongs to '{owner}'. "
                  f"Run this command as '{owner}'.[/red]")
            raise typer.Exit(code=1)

    plan = []
    if not spare_state["running"]:
        plan.append(f"start {spare_name}")
    plan.append(f"{'restart' if main_state['running'] else 'start'} {main_name}")
    if spare_state["running"]:
        plan.append(f"restart {spare_name}")
    if not yes and not dry_run:
        question = ", then ".join(plan)
        if not typer.confirm(question[0].upper() + question[1:] + "?", default=False):
            print("[yellow]Aborted: nothing was run.[/yellow]")
            raise typer.Exit(code=1)

    # 1. The spare first when it does not run: it is the way into the node
    # if the main agent does not come up.
    spare_failed = False
    if not spare_state["running"]:
        print(f"[cyan]== {spare_name} ==[/cyan]")
        if not start_agent(spare_state, dry_run):
            spare_failed = True
            if main_state["running"] and not without_spare:
                print(f"[red]{main_name} was NOT touched: with no spare, a main agent that "
                      f"does not come up leaves the node with no agent at all. Give "
                      f"--without-spare to restart {main_name} alone.[/red]")
                raise typer.Exit(code=1)
    spare_runs = not spare_failed

    # 2. The main agent, which must answer before the spare goes down.
    print(f"[cyan]== {main_name} ==[/cyan]")
    if main_state["running"]:
        if main_state["stale"] and not dry_run and not backup_running_agent(main_state):
            print(f"[red]{main_name} was not restarted.[/red]")
            raise typer.Exit(code=1)
        main_ok = restart_agent(main_state, dry_run)
    else:
        main_ok = start_agent(main_state, dry_run)
    if not main_ok:
        report_failed_main(main_state, spare_name, spare_runs)
        raise typer.Exit(code=1)
    if not dry_run and not agent_answers():
        if spare_runs:
            print(f"[red]{spare_name} runs, and is left as it is: it is the way into this node.[/red]")
        raise typer.Exit(code=1)

    # 3. The spare, unless step 1 started it.
    if spare_state["running"]:
        print(f"[cyan]== {spare_name} ==[/cyan]")
        if spare_state["stale"] and not dry_run and not backup_running_agent(spare_state):
            print(f"[red]{spare_name} was not restarted.[/red]")
            raise typer.Exit(code=1)
        if not restart_agent(spare_state, dry_run):
            raise typer.Exit(code=1)

    if dry_run:
        print("[yellow]restart-agents dry-run: nothing was run.[/yellow]")
        return
    if spare_failed:
        print(f"[red]{main_name} runs the binary on disk, but {spare_name} did not start "
              f"(see above).[/red]")
        raise typer.Exit(code=1)
    print("[green]restart-agents done: both agents run the binaries on disk.[/green]")


# The first SDK whose suite passes at once (ctest -j). 7.26.1 declares what
# its tests share (RESOURCE_LOCK, FIXTURES_*, RUN_SERIAL); 7.26.2 split
# test_c_treedb_literal_wins into groups whose watchers exhausted the
# per-user inotify instances in parallel (it failed on a client node and
# artgins), fixed in 7.26.3. An older tree runs its tests one after another.
CTEST_PARALLEL_SINCE = (7, 26, 3)


def sdk_version():
    """The (major, minor, patch) of YUNETA_VERSION, or None (said)."""
    path = os.path.join(YUNETAS_BASE, "YUNETA_VERSION")
    try:
        with open(path) as f:
            text = f.read()
    except OSError as e:
        print(f"[yellow]Cannot read {path}: {e.strerror}[/yellow]")
        return None
    m = re.search(r"^YUNETA_VERSION\s*=\s*(\d+)\.(\d+)\.(\d+)", text, re.M)
    if not m:
        print(f"[yellow]No YUNETA_VERSION=<x.y.z> line in {path}[/yellow]")
        return None
    return tuple(int(x) for x in m.groups())


@app.command(
    rich_help_panel=PANEL_BUILD,
    short_help="Build the SDK and run its tests (ctest). The log goes to build/<date>.j<jobs>.txt.",
)
def test(
    jobs: int = typer.Option(
        default_jobs(), "--jobs", "-j", min=1,
        help="Jobs of make and ctest (default: the cores this process may run on)."
    ),
    serial: bool = typer.Option(
        False, "--serial", help="Run ctest one test after another."
    ),
    clean: bool = typer.Option(
        False, "--clean",
        help="make clean before building. Not needed: a test is relinked when "
             "an installed library it links changes."
    ),
):
    """
    Build the SDK and run ctest in yunetas. The ctest log is
    build/<date>.j<jobs>.txt: timings are compared between runs of one -j.
    """
    make_jobs = f"-j{jobs}"
    stale_config = config_changed_since_init()
    for line in stale_config:
        print(line)
    process_build_command(DIRECTORIES, ["make", make_jobs, "install"], configure_missing=True)
    if clean:
        process_build_command(["."], ["make", "clean"])
    ret = process_build_command(["."], ["make", make_jobs, "install"])
    if ret == 0:
        ctest_jobs = 1 if serial else jobs
        if ctest_jobs > 1:
            version = sdk_version()
            if version is None or version < CTEST_PARALLEL_SINCE:
                since = ".".join(str(x) for x in CTEST_PARALLEL_SINCE)
                print(f"[yellow]ctest runs serially: the suite of this SDK passes "
                      f"in parallel only since {since}.[/yellow]")
                ctest_jobs = 1
        filename = datetime.now().isoformat().replace(":", "-") + f".j{ctest_jobs}.txt"
        # --output-on-failure: the output of a failed test lands in the log
        # kept in build/, not only in LastTest.log, which the next ctest run
        # truncates (--show-only too)
        process_build_command(
            ["."], ["ctest", f"-j{ctest_jobs}", "--output-on-failure", "--output-log", filename]
        )
    for line in stale_config:
        print(line)


#
#   yunetas package
#
#   The package (.deb or .rpm) of THIS machine's target, made from a build
#   from scratch of the tag of YUNETA_VERSION, with a clean tree and the
#   release configuration. A version-release does not name a build: between
#   two tags YUNETA_VERSION and RELEASE stay the same while the code changes,
#   and an incremental build can leave stale binaries in outputs/yunos. And
#   the .config of the machine goes into the package (a development .config
#   has CONFIG_DEBUG_TRACK_MEMORY on), so it must be the one that the release
#   workflow builds with: `alldefconfig`, every symbol at its default.
#
#   The name of the package says its target, `<ID>-<VERSION_ID>` of
#   os-release (the identity card of agent22 carries the same two values in
#   `os`): yuneta-agent-7.32.6-1-amd64-debian-12.deb. The plain name
#   (yuneta-agent-7.32.6-1-amd64.deb) is that of the packages of the release
#   workflow, built in a container. A package made on a node and uploaded
#   with that name replaces one of them, and install.sh looks for the
#   name with the target of its machine first.
#
PACKAGE_PROJECT = "yuneta-agent"

# For each family of os-release, the builder of packages/ for each `uname -m`,
# and the arch in the name of its package.
PACKAGE_BUILDERS = {
    "debian": {
        "x86_64": ("AMD64.sh", "amd64"),
        "riscv64": ("RISCV64.sh", "riscv64"),
        "armv7l": ("ARMhf.sh", "armhf"),
        "armv6l": ("ARMhf.sh", "armhf"),
    },
    "rhel": {
        "x86_64": ("x86_64.sh", "x86_64"),
        "aarch64": ("aarch64.sh", "aarch64"),
        "riscv64": ("riscv64.sh", "riscv64"),
    },
}
PACKAGE_FAMILIES = [
    ("debian", ("debian", "ubuntu")),
    ("rhel", ("rhel", "fedora", "centos")),
]
# The format is also the directory of its builder: packages/deb, packages/rpm.
PACKAGE_FORMAT = {"debian": "deb", "rhel": "rpm"}
PACKAGE_TOOL = {"deb": "dpkg-deb", "rpm": "rpmbuild"}
OS_RELEASE_FILES = ["/etc/os-release", "/usr/lib/os-release"]
# What the builders copy into the package, for the estimate of the disk
# that a package needs (its staging tree, then the package).
PACKAGE_PAYLOAD_DIRS = ["outputs", "outputs_ext", "tools"]
PACKAGE_PAYLOAD_SYSTEM_DIRS = ["/yuneta/bin", "/yuneta/agent"]


def read_os_release():
    """The KEY=value pairs of os-release, unquoted; {} when there is none."""
    for path in OS_RELEASE_FILES:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        values = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            try:
                words = shlex.split(value)
            except ValueError:
                words = [value]
            values[key.strip()] = " ".join(words)
        return values
    return {}


def package_target(os_release=None, machine=None):
    """
    What `yunetas package` makes on this machine: a dict (family, format,
    script, arch, machine, target), or a str that says why it makes nothing.
    """
    osr = read_os_release() if os_release is None else os_release
    if machine is None:
        machine = os.uname().machine
    words = f" {osr.get('ID', '')} {osr.get('ID_LIKE', '')} "
    family = None
    for name, likes in PACKAGE_FAMILIES:
        if any(f" {like} " in words for like in likes):
            family = name
            break
    if family is None:
        return (f"no package for this distribution (ID '{osr.get('ID', '')}'): packages/ "
                f"makes a .deb for Debian and Ubuntu, a .rpm for RHEL, Rocky, Alma and Fedora")
    builder = PACKAGE_BUILDERS[family].get(machine)
    if builder is None:
        return f"packages/{PACKAGE_FORMAT[family]} has no builder for the arch '{machine}'"
    os_id = osr.get("ID", "")
    version_id = osr.get("VERSION_ID", "")
    if not re.match(r"^[a-z0-9][a-z0-9._-]*$", os_id) or \
            not re.match(r"^[A-Za-z0-9][A-Za-z0-9._]*$", version_id):
        return (f"os-release has no ID and VERSION_ID to name the target of the package "
                f"(ID '{os_id}', VERSION_ID '{version_id}')")
    script, arch = builder
    return {
        "family": family,
        "format": PACKAGE_FORMAT[family],
        "script": script,
        "arch": arch,
        "machine": machine,
        "target": f"{os_id}-{version_id}",
    }


def package_patterns(t, version, release):
    """
    The names in dist/ of the packages of one version-release, as fnmatch
    patterns: (the name the builder gives, the name with the target). An .rpm
    has '~' for each '-' of the version, and rpmbuild can add a dist tag
    (.el9) after the release.
    """
    p = PACKAGE_PROJECT
    r = glob.escape(release)
    arch = glob.escape(t["arch"])
    target = glob.escape(t["target"])
    if t["format"] == "deb":
        v = glob.escape(version)
        plain = [f"{p}-{v}-{r}-{arch}.deb"]
        node = [f"{p}-{v}-{r}-{arch}-{target}.deb"]
    else:
        v = glob.escape(version.replace("-", "~"))
        plain = [f"{p}-{v}-{r}.{arch}.rpm", f"{p}-{v}-{r}.*.{arch}.rpm"]
        node = [f"{p}-{v}-{r}.{arch}-{target}.rpm", f"{p}-{v}-{r}.*.{arch}-{target}.rpm"]
    return plain, node


def node_package_pattern(t):
    """The fnmatch pattern of every package of this target that `yunetas package` made."""
    p = PACKAGE_PROJECT
    arch = glob.escape(t["arch"])
    target = glob.escape(t["target"])
    if t["format"] == "deb":
        return f"{p}-*-{arch}-{target}.deb"
    return f"{p}-*.{arch}-{target}.rpm"


def node_package_name(plain_name, t):
    """The name the builder gave, with the target before the extension."""
    base, ext = plain_name.rsplit(".", 1)
    return f"{base}-{t['target']}.{ext}"


def files_matching(directory, patterns):
    """The names of the files of directory that match one of patterns, sorted."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    found = []
    for name in sorted(names):
        if not os.path.isfile(os.path.join(directory, name)):
            continue
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
            found.append(name)
    return found


def read_version_release():
    """
    (YUNETA_VERSION, RELEASE), read the way the builders of packages/ read
    them, or a str that says why they cannot be read.
    """
    version_path = os.path.join(YUNETAS_BASE, "YUNETA_VERSION")
    release_path = os.path.join(YUNETAS_BASE, "RELEASE")
    try:
        with open(version_path, encoding="utf-8") as f:
            version_text = f.read()
        with open(release_path, encoding="utf-8") as f:
            release_text = f.read()
    except OSError as e:
        return f"cannot read {e.filename}: {e.strerror}"
    version = None
    for line in version_text.splitlines():
        m = re.match(r"^\s*YUNETA_VERSION\s*=\s*(.*)$", line)
        if m:
            version = m.group(1).split("#", 1)[0].strip().strip("\"'").strip()
            break
    lines = release_text.splitlines()
    release = lines[0].split("#", 1)[0].strip() if lines else ""
    if not version:
        return f"no YUNETA_VERSION=<version> line in {version_path}"
    if not re.match(r"^[A-Za-z0-9._~+-]+$", version):
        return f"YUNETA_VERSION '{version}' cannot be part of the name of a package"
    if not re.match(r"^[0-9]+$", release):
        return f"RELEASE '{release}' in {release_path} is not a number"
    return version, release


def git_lines(*args):
    """(lines of the output, None) of `git -C YUNETAS_BASE <args>`, or (None, its error)."""
    try:
        r = subprocess.run(
            ["git", "-C", YUNETAS_BASE] + list(args), capture_output=True, text=True
        )
    except OSError as e:
        return None, f"cannot run git: {e.strerror}"
    if r.returncode != 0:
        return None, r.stderr.strip() or f"git {' '.join(args)} exited {r.returncode}"
    return r.stdout.splitlines(), None


def release_config_text():
    """
    The .config of the release workflow: what `alldefconfig` writes (every
    symbol at its default), or None (said). Made in this process by
    kconfiglib, a dependency of the CLI since 1.3.0: up to 1.2.0 it ran the
    `alldefconfig` of a separate `pipx install kconfiglib`.
    """
    try:
        return sdk_config.default_config_text(YUNETAS_BASE)
    except (sdk_config.KconfigUnavailable, OSError) as e:
        print(f"[red]Cannot make the release configuration (alldefconfig): {escape(str(e))}[/red]")
        return None


def parse_kconfig(text):
    """The symbols of a .config: {"CONFIG_X": value}, "n" for "is not set"."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"^# (CONFIG_[A-Za-z0-9_]+) is not set$", line)
        if m:
            values[m.group(1)] = "n"
            continue
        m = re.match(r"^(CONFIG_[A-Za-z0-9_]+)=(.*)$", line)
        if m:
            values[m.group(1)] = m.group(2)
    return values


def config_differences(config_text, release_text):
    """
    Where a .config is not the release one: [(symbol, value here, value in
    the release)]. A symbol that a file does not name is "n".
    """
    mine = parse_kconfig(config_text)
    release = parse_kconfig(release_text)
    diffs = []
    for name in sorted(set(mine) | set(release)):
        here = mine.get(name, "n")
        there = release.get(name, "n")
        if here != there:
            diffs.append((name, here, there))
    return diffs


def tree_bytes(path):
    """
    Bytes of the files under path, without the logs/ and *_temp dirs (the
    builders leave them out of the package).
    """
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d != "logs" and not d.endswith("_temp")]
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total


def free_bytes(path):
    """Bytes free for this user in the filesystem of path."""
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize


def human_bytes(n):
    return f"{n / 1e9:.1f} GB"


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def package_problems(t, version):
    """Why the tree of YUNETAS_BASE cannot make a package now: a list of str, empty when it can."""
    problems = []

    tags, err = git_lines("tag", "--points-at", "HEAD")
    if tags is None:
        problems.append(f"git cannot read the tags of HEAD: {escape(err)}")
    elif version not in tags:
        has = f" (it is {', '.join(tags)})" if tags else ""
        problems.append(
            f"HEAD is not the tag {version} of YUNETA_VERSION{escape(has)}. Check out the tag: "
            f"git checkout {version} && git submodule update --init --recursive"
        )

    status, err = git_lines("status", "--porcelain")
    if status is None:
        problems.append(f"git cannot read the state of the tree: {escape(err)}")
    elif status:
        shown = "\n".join(f"        {escape(line)}" for line in status[:10])
        more = f"\n        ... and {len(status) - 10} more" if len(status) > 10 else ""
        problems.append(f"the tree is not clean (git status --porcelain):\n{shown}{more}")

    release_text = release_config_text()
    if release_text is None:
        problems.append("cannot make the release configuration (alldefconfig, see above)")
    else:
        config_path = os.path.join(YUNETAS_BASE, ".config")
        try:
            with open(config_path, encoding="utf-8") as f:
                config_text = f.read()
        except OSError as e:
            config_text = None
            problems.append(f"cannot read {config_path}: {e.strerror}")
        if config_text is not None:
            diffs = config_differences(config_text, release_text)
            if diffs:
                shown = "\n".join(
                    f"        {name}: {escape(here)} here, {escape(there)} in the release"
                    for name, here, there in diffs
                )
                problems.append(
                    f".config is not the release configuration (alldefconfig):\n{shown}\n"
                    f"      To use the release configuration, in {YUNETAS_BASE}: "
                    f"cp .config ~/yunetas.config.mine && yunetas menuconfig --defaults "
                    f"(keep the copy out of the tree: a file there makes the tree "
                    f"not clean, and the package is refused)"
                )

    detail = ext_libs_mismatch()
    if detail is not None:
        ext_dir = os.path.join(YUNETAS_BASE, "kernel", "c", "linux-ext-libs")
        problems.append(
            f"linux-ext-libs is out of date ({detail}): "
            f"cd {ext_dir} && ./extrae.sh && ./configure-libs.sh"
        )

    tool = PACKAGE_TOOL[t["format"]]
    if not shutil.which(tool):
        problems.append(f"{tool} not found: the builder of packages/{t['format']} needs it")

    pkg_dir = os.path.join(YUNETAS_BASE, "packages", t["format"])
    payload = [os.path.join(YUNETAS_BASE, d) for d in PACKAGE_PAYLOAD_DIRS] + PACKAGE_PAYLOAD_SYSTEM_DIRS
    need = 2 * sum(tree_bytes(p) for p in payload if os.path.exists(p))
    free = free_bytes(pkg_dir)
    if free < need:
        problems.append(
            f"{human_bytes(free)} free for {pkg_dir}, and a package needs about "
            f"{human_bytes(need)} (its staging tree, then the package)"
        )

    return problems


def build_sdk_from_scratch(jobs):
    """
    `yunetas init --sdk-only` then `yunetas build --sdk-only`: outputs/ and
    every build dir of the SDK made again, then make install.
    """
    setup_yuneta_environment(True)
    failed = process_directories(DIRECTORIES)
    if failed:
        print(f"[red]Error: cmake did not configure {len(failed)} director"
              f"{'y' if len(failed) == 1 else 'ies'}; nothing was packaged:[/red]")
        for dir_path in failed:
            print(f"  [red]-[/red] {dir_path}")
        raise typer.Exit(code=1)
    # As `init` does: the new build directories took the copy of the last one away
    why = sdk_config.keep_init_copy(YUNETAS_BASE)
    if why:
        print(f"[yellow]WARNING: {escape(why)}: build and test cannot tell when the "
              f".config changes after this build.[/yellow]")
    process_build_command(DIRECTORIES, ["make", f"-j{jobs}", "install"], configure_missing=True)


# The exit codes of `yunetas package` that say which half failed; the job of
# build-package of agent22 reads them. 1 is any other failure.
PACKAGE_EXIT_COMPILE = 3
PACKAGE_EXIT_BUILDER = 4


def run_package_builder(t):
    """Run the builder of packages/ for this target; True when it ends well."""
    pkg_dir = os.path.join(YUNETAS_BASE, "packages", t["format"])
    env = dict(os.environ)
    env["YUNETAS_BASE"] = YUNETAS_BASE
    print(f"[blue]Running './{t['script']}' in {pkg_dir}[/blue]")
    try:
        r = subprocess.run([f"./{t['script']}"], cwd=pkg_dir, env=env)
    except OSError as e:
        print(f"[red]Cannot run {os.path.join(pkg_dir, t['script'])}: {e.strerror}[/red]")
        return False
    return r.returncode == 0


def remove_package_staging(t):
    """
    The staging trees that the builders leave under packages/<format>/build/
    for this arch: hundreds of MB each, and nothing reads them again. True
    when every one is gone.
    """
    base = os.path.join(YUNETAS_BASE, "packages", t["format"], "build", t["format"], t["arch"])
    if not os.path.isdir(base):
        return True
    ok = True
    for name in sorted(os.listdir(base)):
        if t["format"] == "deb" and \
                not fnmatch.fnmatchcase(name, f"{PACKAGE_PROJECT}-*-{glob.escape(t['arch'])}*"):
            continue
        path = os.path.join(base, name)
        size = tree_bytes(path)
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
        except OSError as e:
            print(f"[red]Cannot remove the staging tree {path}: {e.strerror}[/red]")
            ok = False
            continue
        print(f"[green]Removed the staging tree {path} ({human_bytes(size)})[/green]")
    return ok


def prune_node_packages(dist, t, keep):
    """
    Keep the `keep` newest packages of this target that `yunetas package`
    made in dist/ (and their .sha256); remove the older ones. The packages
    with the builder's own name are not touched. True when every removal
    worked.
    """
    names = files_matching(dist, [node_package_pattern(t)])
    names.sort(key=lambda n: os.path.getmtime(os.path.join(dist, n)), reverse=True)
    ok = True
    for name in names[keep:]:
        for path in (os.path.join(dist, name), os.path.join(dist, name + ".sha256")):
            if not os.path.exists(path):
                continue
            try:
                os.remove(path)
            except OSError as e:
                print(f"[red]Cannot remove the old package {path}: {e.strerror}[/red]")
                ok = False
                continue
            print(f"[green]Removed the old package {path}[/green]")
    return ok


@app.command(
    rich_help_panel=PANEL_BUILD,
    short_help="Make the .deb or .rpm of this machine, at the tag of YUNETA_VERSION.",
)
def package(
    jobs: int = typer.Option(
        default_jobs(), "--jobs", "-j", min=1,
        help="Jobs of make (default: the cores this process may run on)."
    ),
    keep: int = typer.Option(
        2, "--keep", min=1,
        help="Packages of this target to keep in dist/, the new one included "
             "(default 2: the new one and the one before it)."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before the build."),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Check the tree and show the plan, build nothing."
    ),
):
    """
    Make the package (.deb or .rpm) of this machine's target. Only from the
    tag of YUNETA_VERSION, with a clean tree, the release configuration
    (alldefconfig) and the external libraries of configure-libs.sh. The SDK is
    built from scratch (outputs/ is made again), then the builder of
    packages/ for this arch makes the package. It goes to
    packages/<deb|rpm>/dist/ with its target in its name
    (yuneta-agent-<version>-<release>-<arch>-<ID>-<VERSION_ID>.deb) and its
    <package>.sha256 beside it, and a copy goes to the store of packages of
    this node, /yuneta/agent/packages (none on a development machine): the
    store keeps it and the package of the version installed. When dist/
    already has a package of this version-release, nothing is made: two
    packages of one version-release have different bytes. It exits with 3 when
    the SDK does not build, with 4 when the builder of the package fails, and
    with 1 in any other failure.
    """
    if not sdk_has_sources() or \
            not os.path.isdir(os.path.join(YUNETAS_BASE, "kernel")) or \
            not os.path.exists(os.path.join(YUNETAS_BASE, ".git")):
        print(f"[red]Error: {YUNETAS_BASE} holds no sources (kernel/ and .git): a package "
              f"is made on a machine that builds the SDK from source.[/red]")
        raise typer.Exit(code=1)

    vr = read_version_release()
    if isinstance(vr, str):
        print(f"[red]Error: {escape(vr)}[/red]")
        raise typer.Exit(code=1)
    version, release = vr

    t = package_target()
    if isinstance(t, str):
        print(f"[red]Error: {escape(t)}[/red]")
        raise typer.Exit(code=1)

    pkg_dir = os.path.join(YUNETAS_BASE, "packages", t["format"])
    dist = os.path.join(pkg_dir, "dist")
    plain_patterns, node_patterns = package_patterns(t, version, release)
    what = f"{PACKAGE_PROJECT} {version}-{release} for {t['machine']}/{t['target']}"

    made = files_matching(dist, node_patterns)
    if made:
        print(f"[green]{dist} already has the package of {what}: {made[0]}. Nothing to do: "
              f"two packages of one version-release have different bytes.[/green]")
        return
    by_hand = files_matching(dist, plain_patterns)
    if by_hand:
        print(f"[red]Error: {dist} has {by_hand[0]}, a package of {version}-{release} that "
              f"'yunetas package' did not make (it has the builder's own name), and the "
              f"builder writes over it. Two packages of one version-release have "
              f"different bytes: keep that one, or move it out of {dist} to make a new "
              f"one.[/red]")
        raise typer.Exit(code=1)

    print(f"[cyan]Package[/cyan]  {what} ({t['format']})")
    print(f"[cyan]Builder[/cyan]  {os.path.join(pkg_dir, t['script'])}")
    print(f"[cyan]Into[/cyan]     {dist}")

    problems = package_problems(t, version)
    if problems:
        print("[red]Not packaged:[/red]")
        for problem in problems:
            print(f"  [red]-[/red] {problem}")
        raise typer.Exit(code=1)
    print(f"[green]The tree is the tag {version}, clean, with the release configuration "
          f"and the external libraries of configure-libs.sh.[/green]")

    if dry_run:
        print(f"  1. Build the SDK from scratch: init --sdk-only, then build --sdk-only -j{jobs} "
              f"(outputs/ is made again)")
        print(f"  2. {os.path.join(pkg_dir, t['script'])}")
        print(f"  3. Name the package with its target ({t['target']}), write its .sha256, "
              f"remove the staging tree, keep {keep} package(s) of this target in dist/")
        print(f"  4. Copy it to the store of packages, {STORE_DIR}, which keeps it and the "
              f"package of the version installed (no copy on a development machine)")
        print("[yellow]package dry-run: nothing was built.[/yellow]")
        return

    if not yes:
        if not typer.confirm(
            "Build the SDK from scratch (outputs/ is made again) and make the package?",
            default=False
        ):
            print("[yellow]Aborted: nothing was built.[/yellow]")
            raise typer.Exit(code=1)

    try:
        build_sdk_from_scratch(jobs)
    except typer.Exit as e:
        print("[red]Error: the SDK did not build (its error is above): no package was made.[/red]")
        raise typer.Exit(code=PACKAGE_EXIT_COMPILE) from e

    if not run_package_builder(t):
        print(f"[red]Error: the builder failed (its error is above). Its staging tree "
              f"stays under {os.path.join(pkg_dir, 'build')} for a look.[/red]")
        raise typer.Exit(code=PACKAGE_EXIT_BUILDER)

    # dist/ had no package of this version-release before the build.
    built = files_matching(dist, plain_patterns)
    if len(built) != 1:
        print(f"[red]Error: the builder ended well, but {dist} has "
              f"{len(built)} new package(s) of {version}-{release} ({', '.join(built)}): "
              f"cannot tell which one it made.[/red]")
        raise typer.Exit(code=1)

    final_name = node_package_name(built[0], t)
    final_path = os.path.join(dist, final_name)
    if os.path.exists(final_path):
        print(f"[red]Error: {final_path} already exists. The new package stays as "
              f"{os.path.join(dist, built[0])}.[/red]")
        raise typer.Exit(code=1)
    try:
        os.rename(os.path.join(dist, built[0]), final_path)
        sha256 = file_sha256(final_path)
        # The line of sha256sum, with no directory: SHA256SUMS joins these
        # lines, and install.sh looks for the bare name of the package.
        with open(final_path + ".sha256", "w", encoding="utf-8") as f:
            f.write(f"{sha256}  {final_name}\n")
    except OSError as e:
        print(f"[red]Error: cannot name or sum the package: {e.filename}: {e.strerror}[/red]")
        raise typer.Exit(code=1)

    cleaned = remove_package_staging(t)
    pruned = prune_node_packages(dist, t, keep)
    stored = copy_built_package_to_store(final_path, final_name, sha256)

    report_stale_agents()
    if load_registered_projects():
        final_messages.append(
            "[yellow]outputs/ was made again, without the yunos of the registered projects. "
            "Build them again (yunetas build <project>) before you push them from this "
            "machine.[/yellow]"
        )
    final_messages.append(
        f"\n[green]package done[/green]: {what}\n"
        f"    {final_path}  ({human_bytes(os.path.getsize(final_path))})\n"
        f"    sha256 {sha256}\n"
    )
    print("\n".join(final_messages))
    if not cleaned or not pruned or not stored:
        raise typer.Exit(code=1)


#
#   The store of packages of this node
#
#   /yuneta/agent/packages holds the yuneta-agent packages that this node
#   can install: the ones a deploy center uploads through agent22
#   (upload-package), and the one 'yunetas package' makes here. Each one
#   has its <name>.sha256 beside it, the line of sha256sum. When a package
#   comes in, the store keeps it and the package of the version installed,
#   and removes the others (there is no downgrade). agent22 does the same
#   in C (prune_package_store() of c_agent22.c): the two must agree.
#
STORE_DIR = os.path.join(AGENT_DIR, "packages")
INSTALL_DATA_DIR = os.path.join(AGENT_DIR, "install-package")
INSTALL_PROGRAM = "/usr/libexec/yuneta/install-package"
ALLOW_PACKAGE_OVER_SOURCE = "/etc/yuneta/allow-package-over-source"
SOURCE_NODE_DIR = "/yuneta/development/yunetas"
STORED_NAME_MAX = 247   # NAME_MAX less ".sha256" and one


def stored_package_format(name):
    """'deb' or 'rpm' when name is the name of a package of the store
    (yuneta-agent-<...>.deb or .rpm, of [A-Za-z0-9._+~-], no path), else None."""
    if not isinstance(name, str) or len(name) > STORED_NAME_MAX:
        return None
    m = re.fullmatch(rf"{re.escape(PACKAGE_PROJECT)}-[A-Za-z0-9._+~-]+\.(deb|rpm)", name)
    return m.group(1) if m else None


def first_output_line(argv):
    """The first line that argv prints, or '' (a tool that is not there, a failure)."""
    try:
        res = subprocess.run(argv, capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ""
    if res.returncode != 0:
        return ""
    lines = (res.stdout or "").splitlines()
    return lines[0].strip() if lines else ""


def package_file_version(fmt, path):
    """The version-release of a package file ('7.34.18-1'), as dpkg-deb or rpm reads it, or ''."""
    if fmt == "deb":
        return first_output_line(["dpkg-deb", "-f", path, "Version"])
    return first_output_line(["rpm", "-qp", "--qf", "%{VERSION}-%{RELEASE}\\n", path])


def installed_package_version(fmt):
    """The version-release of yuneta-agent installed, as dpkg or rpm says it, or ''."""
    if fmt == "deb":
        line = first_output_line(
            ["dpkg-query", "-W", "-f", "${Status}|${Version}\\n", PACKAGE_PROJECT]
        )
        installed = "install ok installed|"
        return line[len(installed):] if line.startswith(installed) else ""
    if first_output_line(["rpm", "-q", "--qf", "%{NAME}\\n", PACKAGE_PROJECT]) != PACKAGE_PROJECT:
        return ""
    return first_output_line(["rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}\\n", PACKAGE_PROJECT])


def read_stored_sha256(name):
    """The sha256 of the package name of the store, from its .sha256 (the line of
    sha256sum that names it), in lower case; None when there is no such line."""
    path = os.path.join(STORE_DIR, name + ".sha256")
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as f:
            line = f.read(64 + 2 + 256).rstrip("\r\n")
    except (OSError, UnicodeDecodeError):
        return None
    m = re.fullmatch(r"([0-9a-fA-F]{64})[ ][ *](.+)", line)
    if not m or m.group(2) != name:
        return None
    return m.group(1).lower()


def list_stored_packages():
    """The packages of the store, newest first: dicts of file, path, size, mtime,
    sha256, version, installed; and how many files named like a package are
    not listed (a link, or no .sha256 that names them)."""
    packages = []
    others = 0
    try:
        names = os.listdir(STORE_DIR)
    except OSError:
        return packages, others
    installed = {}
    for name in names:
        fmt = stored_package_format(name)
        if fmt is None:
            continue
        path = os.path.join(STORE_DIR, name)
        sha = read_stored_sha256(name)
        if os.path.islink(path) or not os.path.isfile(path) or sha is None:
            others += 1
            continue
        if fmt not in installed:
            installed[fmt] = installed_package_version(fmt)
        version = package_file_version(fmt, path)
        st = os.stat(path)
        packages.append({
            "file": name,
            "path": path,
            "size": st.st_size,
            "mtime": st.st_mtime,
            "sha256": sha,
            "version": version,
            "installed": bool(version) and version == installed[fmt],
        })
    packages.sort(key=lambda p: p["mtime"], reverse=True)
    return packages, others


def prune_package_store(keep):
    """
    Keep in the store the package keep and the one of the version installed;
    remove the others with their .sha256. A link, or another file named like a
    package, is left alone. Return (the names removed, True when every removal
    worked).
    """
    removed = []
    ok = True
    try:
        names = sorted(os.listdir(STORE_DIR))
    except OSError as e:
        print(f"[red]Cannot read the store {STORE_DIR}: {e.strerror}[/red]")
        return removed, False
    installed = {}
    for name in names:
        fmt = stored_package_format(name)
        if fmt is None or name == keep:
            continue
        path = os.path.join(STORE_DIR, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        if fmt not in installed:
            installed[fmt] = installed_package_version(fmt)
        if installed[fmt] and package_file_version(fmt, path) == installed[fmt]:
            continue
        try:
            os.remove(path)
        except OSError as e:
            print(f"[red]Cannot remove the old package {path}: {e.strerror}[/red]")
            ok = False
            continue
        try:
            os.remove(path + ".sha256")
        except FileNotFoundError:
            pass
        except OSError as e:
            print(f"[red]Cannot remove {path}.sha256: {e.strerror}[/red]")
            ok = False
        removed.append(name)
    return removed, ok


def say_bad_package_name(name):
    print(f"[red]Error: '{escape(name)}' is not the name of a package of the store "
          f"({PACKAGE_PROJECT}-<...>.deb or .rpm, of [A-Za-z0-9._+~-]).[/red]")


def put_package_in_store(src, name, sha256=None):
    """
    Copy the package file src into the store as name, with its .sha256 (the
    sha256 given, or computed), then prune the store. Return the sha256, or
    None when it could not be stored (said).
    """
    if stored_package_format(name) is None:
        say_bad_package_name(name)
        return None
    dst = os.path.join(STORE_DIR, name)
    tmp = os.path.join(STORE_DIR, f".copy-{name}")
    try:
        os.makedirs(STORE_DIR, exist_ok=True)
        if sha256 is None:
            sha256 = file_sha256(src)
        shutil.copyfile(src, tmp)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dst)
        with open(dst + ".sha256", "w", encoding="utf-8") as f:
            f.write(f"{sha256}  {name}\n")
    except OSError as e:
        print(f"[red]Error: cannot put {escape(name)} in the store {STORE_DIR}: "
              f"{e.filename}: {e.strerror}[/red]")
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None
    removed, ok = prune_package_store(name)
    for old in removed:
        print(f"[green]Removed the old package {os.path.join(STORE_DIR, old)} "
              f"from the store[/green]")
    if not ok:
        print("[yellow]The store keeps an old package that could not be removed "
              "(said above).[/yellow]")
    return sha256


def copy_built_package_to_store(path, name, sha256):
    """The step of 'yunetas package' that copies the package to the store. True
    when it is there, or when this is a development machine (no copy)."""
    if is_development_machine():
        print(f"[yellow]No copy in the store {STORE_DIR}: this is a development machine "
              f"(the mark development-machine, 'yunetas node-marks show').[/yellow]")
        return True
    if put_package_in_store(path, name, sha256) is None:
        return False
    final_messages.append(f"    in the store too: {os.path.join(STORE_DIR, name)}")
    return True


def node_builds_from_source():
    """The test of the packages' preinst: the sources of the SDK, with kernel/ and .git."""
    return os.path.isdir(os.path.join(SOURCE_NODE_DIR, "kernel")) and \
        os.path.exists(os.path.join(SOURCE_NODE_DIR, ".git"))


@app.command(
    name="list-stored-packages",
    rich_help_panel=PANEL_DEPLOY,
    short_help="List the packages of the store of this node (/yuneta/agent/packages).",
)
def list_stored_packages_cmd():
    """
    The yuneta-agent packages of the store of THIS node, newest first: the ones
    a deploy center uploaded through agent22 (upload-package) and the one
    'yunetas package' made here. Each with its version, its size, its date, its
    sha256, and a mark on the version installed. Install one with 'yunetas
    install-stored-package <name>'.
    """
    packages, others = list_stored_packages()
    if not packages:
        print(f"[yellow]The store {STORE_DIR} has no package.[/yellow]")
    for p in packages:
        mark = "[green]installed[/green]" if p["installed"] else ""
        date = datetime.fromtimestamp(p["mtime"]).strftime("%Y-%m-%d %H:%M")
        print(f"  [cyan]{p['file']}[/cyan]  {p['version'] or '?'}  {human_bytes(p['size'])}  "
              f"{date}  {p['sha256'][:12]}  {mark}")
    if others:
        print(f"[yellow]{others} other {PACKAGE_PROJECT} file(s) not listed: a link, or no "
              f".sha256 that names them.[/yellow]")


@app.command(
    name="install-stored-package",
    rich_help_panel=PANEL_DEPLOY,
    short_help="Install a package of the store of this node, as root, by the program of the package.",
)
def install_stored_package(
    package: str = typer.Argument(
        ...,
        help="The name of a package of the store (yunetas list-stored-packages), or the "
             "path of a .deb or .rpm, which is put in the store first."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before the install."),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Show what would be installed, install nothing."
    ),
):
    """
    Install a yuneta-agent package of the store of THIS node, as agent22's
    install-stored-package does: the program of the package
    (/usr/libexec/yuneta/install-package, run with 'sudo -n') copies it from
    the store as the user of the agents, checks its sha256 and that it is
    yuneta-agent, and installs it in a transient systemd unit. Its postinst
    restarts the main agent, and agent22 once the main agent answers.

    A path to a .deb or .rpm is put in the store first, under its own name,
    after you confirm (the store then removes the packages that are neither it
    nor the version installed). A "no" leaves the store as it was. On a node
    that builds from source the package is refused, as its preinst refuses it,
    unless the node has the mark allow-package-over-source ('yunetas
    node-marks'). Run it as the user that owns the agents.
    """
    if node_builds_from_source() and not os.path.exists(ALLOW_PACKAGE_OVER_SOURCE):
        print(f"[red]Error: this node builds from source ({SOURCE_NODE_DIR} has kernel/ and "
              f".git): the package's preinst refuses it. Its agents are upgraded with a build "
              f"and 'yunetas restart-agents'. To take the package anyway (and rebuild "
              f"everything after it): yunetas node-marks set allow-package-over-source[/red]")
        raise typer.Exit(code=1)
    if os.geteuid() == 0:
        print("[red]Error: run it as the user that owns the agents, not as root: the data "
              "of the install goes in their directory.[/red]")
        raise typer.Exit(code=1)
    if not os.access(INSTALL_PROGRAM, os.X_OK):
        if node_builds_from_source():
            # The package of its setup brings no newer program: its checkout does (SDK 7.34.52+)
            print(f"[red]Error: this node has no {INSTALL_PROGRAM}. It builds from source, so it "
                  f"gets the program from its checkout, as root: "
                  f"sudo {os.path.join(SOURCE_NODE_DIR, 'packages', 'install-yuneta-root-programs.sh')}"
                  f"[/red]")
        else:
            print(f"[red]Error: this node has no {INSTALL_PROGRAM}: its package is 7.31.29 or "
                  f"before. Upgrade the package by hand once (install.sh, or apt-get/dnf install "
                  f"as root).[/red]")
        raise typer.Exit(code=1)

    src = None      # the file to put in the store first, when it is not there
    name = package
    if os.sep in package:
        src = os.path.abspath(package)
        name = os.path.basename(src)
        if not os.path.isfile(src):
            print(f"[red]Error: {escape(src)} is not a file.[/red]")
            raise typer.Exit(code=1)
        if os.path.dirname(src) == STORE_DIR:
            src = None

    fmt = stored_package_format(name)
    if src:
        if fmt is None:
            say_bad_package_name(name)
            raise typer.Exit(code=1)
        path = src
        try:
            sha256 = file_sha256(src)
        except OSError as e:
            print(f"[red]Error: cannot read {escape(src)}: {e.strerror}[/red]")
            raise typer.Exit(code=1)
    else:
        path = os.path.join(STORE_DIR, name)
        sha256 = read_stored_sha256(name)
        if fmt is None or os.path.islink(path) or not os.path.isfile(path) or sha256 is None:
            print(f"[red]Error: '{escape(name)}' is not a package of the store {STORE_DIR} "
                  f"(yunetas list-stored-packages).[/red]")
            raise typer.Exit(code=1)
    version = package_file_version(fmt, path)
    installed = installed_package_version(fmt)
    print(f"[cyan]Package[/cyan]    {name}")
    print(f"[cyan]Version[/cyan]    {version or '?'}  (installed: {installed or 'none'})")
    print(f"[cyan]sha256[/cyan]     {sha256}")
    if src:
        print(f"[cyan]From[/cyan]       {escape(src)}: it goes in the store {STORE_DIR} first")
    if dry_run:
        print("[yellow]install-stored-package dry-run: nothing was installed.[/yellow]")
        return
    if not yes:
        if not typer.confirm(
            "Install it as root? Its postinst restarts both agents of this node.",
            default=False
        ):
            print("[yellow]Aborted: nothing was installed.[/yellow]")
            raise typer.Exit(code=1)

    if src:
        if put_package_in_store(src, name, sha256) is None:
            raise typer.Exit(code=1)
        print(f"[green]{escape(name)} is in the store {STORE_DIR}[/green]")

    try:
        os.makedirs(INSTALL_DATA_DIR, exist_ok=True)
        for old in ("install-package.sh", "result", "name", "url", "file"):
            try:
                os.remove(os.path.join(INSTALL_DATA_DIR, old))
            except FileNotFoundError:
                pass
        for key, value in (("file", name), ("sha256", sha256)):
            data_path = os.path.join(INSTALL_DATA_DIR, key)
            with open(data_path, "w", encoding="utf-8") as f:
                f.write(value)
            os.chmod(data_path, 0o644)
    except OSError as e:
        print(f"[red]Error: cannot write the data of the install in {INSTALL_DATA_DIR}: "
              f"{e.filename}: {e.strerror}[/red]")
        raise typer.Exit(code=1)

    try:
        res = subprocess.run(["sudo", "-n", INSTALL_PROGRAM, "start"], capture_output=True,
                             text=True, stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[red]Error: cannot run 'sudo -n {INSTALL_PROGRAM} start': {e}[/red]")
        raise typer.Exit(code=1)
    output = ((res.stdout or "") + (res.stderr or "")).splitlines()
    unit = ""
    for line in output:
        words = line.split()
        if len(words) > 1 and words[0] == "started":
            unit = words[1]
    if res.returncode != 0 or not unit:
        print(f"[red]Error: the install did not start: "
              f"{escape(output[-1]) if output else 'the program said nothing'}[/red]")
        raise typer.Exit(code=1)
    print(f"[green]Installing {name} in the unit {unit}.[/green] Its postinst restarts the "
          f"main agent, and then agent22.")
    print(f"  Follow it:   sudo journalctl -u {unit} -f")
    print("  Its result:  cat /var/lib/yuneta/install-package/result")


#
#   The marks of this node
#
#   A mark changes what the packages, the agents and this CLI do on one
#   node, and it is set by hand. 'yunetas node-marks show' says each one,
#   its state, where it lives and what it changes; 'set' and 'reset' put it
#   and take it away. A new mark goes in NODE_MARKS.
#
node_marks_app = typer.Typer(
    help="The marks of this node: show them, set one, reset one. A mark changes what the "
         "packages, the agents and this CLI do on this node.",
    no_args_is_help=True,
)
app.add_typer(
    node_marks_app, name="node-marks", rich_help_panel=PANEL_DEPLOY,
    short_help="Show, set and reset the marks of this node (allow-package-over-source, "
               "development-machine).",
)
DEVELOPMENT_MACHINE_KEY = "Agent22.development_machine"


def allow_over_source_is_set():
    return os.path.exists(ALLOW_PACKAGE_OVER_SOURCE)


def set_allow_over_source():
    """Write the mark as root (sudo -n), with what it means inside. True when done (said)."""
    user = pwd.getpwuid(os.geteuid()).pw_name
    text = (
        f"Set by {user} with 'yunetas node-marks set allow-package-over-source' on "
        f"{datetime.now().strftime('%Y-%m-%d %H:%M')}.\n"
        f"The package installs on this node, which builds from source, and replaces "
        f"outputs/, outputs_ext/ and the web server with what it carries. After each "
        f"install, rebuild everything, the external libraries first.\n"
    )
    try:
        r1 = subprocess.run(["sudo", "-n", "mkdir", "-p", os.path.dirname(ALLOW_PACKAGE_OVER_SOURCE)],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        r2 = None
        if r1.returncode == 0:
            r2 = subprocess.run(["sudo", "-n", "tee", ALLOW_PACKAGE_OVER_SOURCE], input=text,
                                capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[red]Error: cannot run sudo: {e}[/red]")
        return False
    failed = r1 if r1.returncode != 0 else r2
    if failed is not None and failed.returncode == 0:
        return True
    print(f"[red]Error: 'sudo -n' could not write {ALLOW_PACKAGE_OVER_SOURCE}: "
          f"{escape((failed.stderr or '').strip()) if failed else ''}. As root: "
          f"touch {ALLOW_PACKAGE_OVER_SOURCE}[/red]")
    return False


def reset_allow_over_source():
    """Remove the mark as root (sudo -n). True when done (said)."""
    try:
        r = subprocess.run(["sudo", "-n", "rm", "-f", ALLOW_PACKAGE_OVER_SOURCE],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[red]Error: cannot run sudo: {e}[/red]")
        return False
    if r.returncode == 0:
        return True
    print(f"[red]Error: 'sudo -n' could not remove {ALLOW_PACKAGE_OVER_SOURCE}: "
          f"{escape((r.stderr or '').strip())}. As root: rm {ALLOW_PACKAGE_OVER_SOURCE}[/red]")
    return False


def write_development_machine(value):
    """
    Set (value True) or take away (False) "Agent22.development_machine" in
    the "global" of agent22's json, the key in any case as the agent reads
    it: one key with true, or none. The file is written whole (a temporary
    file, then a rename), with its mode. True when done (said).
    """
    try:
        with open(AGENT22_JSON, encoding="utf-8") as f:
            config = json.load(f)
        mode = os.stat(AGENT22_JSON).st_mode & 0o7777
    except (OSError, ValueError) as e:
        print(f"[red]Error: cannot read the json of agent22, {AGENT22_JSON}: {e}[/red]")
        return False
    if not isinstance(config, dict):
        print(f"[red]Error: {AGENT22_JSON} is not a json object.[/red]")
        return False
    section = config.get("global")
    if section is None:
        section = {}
        config["global"] = section
    if not isinstance(section, dict):
        print(f"[red]Error: the \"global\" of {AGENT22_JSON} is not a json object.[/red]")
        return False
    for key in [k for k in section if k.lower() == DEVELOPMENT_MACHINE_KEY.lower()]:
        del section[key]
    if value:
        section[DEVELOPMENT_MACHINE_KEY] = True
    tmp = AGENT22_JSON + ".node-marks.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, mode)
        os.replace(tmp, AGENT22_JSON)
    except OSError as e:
        print(f"[red]Error: cannot write {AGENT22_JSON}: {e.strerror}[/red]")
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    return True


NODE_MARKS = {
    "allow-package-over-source": {
        "where": ALLOW_PACKAGE_OVER_SOURCE + " (a file of root; what it holds does not count)",
        "what": "The yuneta-agent package installs on this node although it builds from "
                "source: its preinst, and 'yunetas install-stored-package', refuse it without "
                "the mark. The package then replaces outputs/, outputs_ext/ and the web server "
                "with what it carries: rebuild everything after each install, the external "
                "libraries first. For one install only, give YUNETAS_FORCE_OVER_SOURCE=1 to "
                "the package manager instead.",
        "is_set": allow_over_source_is_set,
        "set": set_allow_over_source,
        "reset": reset_allow_over_source,
        "after": "",
    },
    "development-machine": {
        "where": f"{AGENT22_JSON}: \"global\": {{\"{DEVELOPMENT_MACHINE_KEY}\": true}}",
        "what": "This node is a development machine. agent22 gives no packages "
                "(list-built-packages, read-built-package, build-package and "
                "build-package-status refuse), upgrade-agent and "
                "'yunetas restart-agents' keep no copy of an old agent, and 'yunetas "
                "package' copies nothing into the store of packages.",
        "is_set": lambda: bool(is_development_machine()),
        "set": lambda: write_development_machine(True),
        "reset": lambda: write_development_machine(False),
        "after": "agent22 reads it when it starts: run 'yunetas restart-agents' for it to "
                 "take it.",
    },
}


def node_mark_or_exit(name):
    mark = NODE_MARKS.get(name)
    if mark is None:
        print(f"[red]Error: '{escape(name)}' is no mark. The marks: "
              f"{', '.join(NODE_MARKS)}.[/red]")
        raise typer.Exit(code=2)
    return mark


@node_marks_app.command("show")
def node_marks_show():
    """
    Each mark of this node: whether it is set, where it lives, and what it
    changes.
    """
    for name, mark in NODE_MARKS.items():
        state = "[yellow]SET[/yellow]" if mark["is_set"]() else "[green]not set[/green]"
        print(f"[cyan]{name}[/cyan]  {state}")
        print(f"    where: {escape(mark['where'])}")
        for line in textwrap.wrap(mark["what"], 76, break_on_hyphens=False):
            print(f"    {escape(line)}")
    print("\nSet one with 'yunetas node-marks set <mark>', take it away with "
          "'yunetas node-marks reset <mark>'.")


def change_node_mark(name, value, yes, dry_run):
    mark = node_mark_or_exit(name)
    verb = "set" if value else "reset"
    if bool(mark["is_set"]()) == value:
        print(f"[green]{name} is already {'set' if value else 'not set'}: nothing to do.[/green]")
        return
    print(f"[cyan]{name}[/cyan]  {escape(mark['where'])}")
    for line in textwrap.wrap(mark["what"], 76, break_on_hyphens=False):
        print(f"    {escape(line)}")
    if dry_run:
        print(f"[yellow]node-marks {verb} dry-run: nothing was changed.[/yellow]")
        return
    if not yes:
        if not typer.confirm(f"{'Set' if value else 'Reset'} {name} on this node?", default=False):
            print("[yellow]Aborted: nothing was changed.[/yellow]")
            raise typer.Exit(code=1)
    if not mark[verb]():
        raise typer.Exit(code=1)
    print(f"[green]{name}: {'set' if value else 'reset'}.[/green]")
    if mark["after"]:
        print(f"[yellow]{mark['after']}[/yellow]")


@node_marks_app.command("set")
def node_marks_set(
    name: str = typer.Argument(..., help="The mark: allow-package-over-source, development-machine."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before the change."),
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="Say what changes, change nothing."),
):
    """
    Set a mark on this node. allow-package-over-source is a file of root,
    written with 'sudo -n'. development-machine is a key of agent22's json,
    and agent22 reads it when it starts.
    """
    change_node_mark(name, True, yes, dry_run)


@node_marks_app.command("reset")
def node_marks_reset(
    name: str = typer.Argument(..., help="The mark: allow-package-over-source, development-machine."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before the change."),
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="Say what changes, change nothing."),
):
    """
    Take a mark away from this node: the refusal or the behavior that it
    lifted comes back.
    """
    change_node_mark(name, False, yes, dry_run)


def version_callback(value: bool):
    if value:
        print(f"{__version__}")
        raise typer.Exit()


@app.command(
    rich_help_panel=PANEL_ABOUT,
    short_help="Print the version of this CLI, and say when the SDK checkout or PyPI has a newer one.",
)
def version():
    """
    Print the version of this CLI. Then, on stderr, the version of the CLI in
    the SDK checkout and the last one on PyPI (asked now), and what to run when
    one of them is newer.
    """
    print(f"{__version__}")
    err = Console(stderr=True)
    checkout = cli_update_notice.checkout_cli_version(YUNETAS_BASE)
    pypi, error, _ = cli_update_notice.pypi_version(CLI_VERSION_CACHE_PATH, force=True)
    if checkout:
        err.print(f"SDK checkout: {checkout}")
    else:
        err.print(f"SDK checkout: no CLI source under {escape(YUNETAS_BASE)}")
    if error:
        known = f"; last known {pypi}" if pypi else ""
        err.print(f"PyPI: could not ask ({escape(error)}){known}")
    else:
        err.print(f"PyPI: {pypi}")
    for line in cli_update_notice.notice_lines(__version__, checkout, pypi):
        err.print(f"[yellow]{escape(line)}[/yellow]")


def print_cli_update_notice():
    """
    The notice at the end of a command: one line on stderr when a newer CLI
    exists, nothing otherwise -- nothing either when PyPI cannot be asked
    (`yunetas version` says why; see cli_update_notice.py).
    """
    checkout = cli_update_notice.checkout_cli_version(YUNETAS_BASE)
    pypi, _, _ = cli_update_notice.pypi_version(CLI_VERSION_CACHE_PATH)
    lines = cli_update_notice.notice_lines(__version__, checkout, pypi)
    if lines:
        err = Console(stderr=True)
        for line in lines:
            err.print(f"[yellow]{escape(line)}[/yellow]")


@app.callback(invoke_without_command=True)
def app_main(
    ctx: typer.Context,
    version_: Optional[bool] = typer.Option(
        None,
        "-v",
        "--version",
        callback=version_callback,
        is_eager=True,
        help="Print version and exit",
    )
):
    # Silence warning
    _ = version_
    if ctx.invoked_subcommand not in (None, "version") and cli_update_notice.check_enabled():
        ctx.call_on_close(print_cli_update_notice)
    if ctx.invoked_subcommand is None:
        # No subcommand was provided, so we print the help.
        typer.main.get_command(app).get_help(ctx)
        raise typer.Exit(code=1)


#--------------------------------------------------#
#   Extended help
#
#   Bare `yunetas` lists the commands; `yunetas --help` explains them. The two
#   used to print the identical one-line-per-command summary, which made the
#   flag pointless -- you had already seen it.
#
#   Commands are grouped by the job they belong to. A command missing from the
#   map still shows, under "Other": the listing is built from what is actually
#   registered, so a new command can never silently vanish from the help.
#--------------------------------------------------#
EXTENDED_HELP_GROUPS = [
    ("Build", ["clone-sdk", "pull", "menuconfig", "config", "init", "build", "clean", "test", "package"]),
    ("Projects", ["clone-project", "register-project", "unregister-project", "list-projects"]),
    ("Deploy targets", ["register-node", "unregister-node", "list-nodes"]),
    ("Deploy", ["sync", "sync-binaries", "sync-configs", "upgrade-yunos", "set-start-priorities"]),
    ("SPAs", ["publish-gui", "rollback-gui", "delete-gui", "list-guis"]),
    ("This node", ["restart-agents", "list-stored-packages", "install-stored-package", "node-marks"]),
    ("Misc", ["version"]),
]


def _command_help_text(cmd):
    """
    The command's own description: full docstring when it has one, else the
    short help click derived for the compact listing.
    """
    text = (cmd.help or cmd.short_help or "").strip()
    return text or "(no description)"


def _wrapped(text, width, indent, hanging=None):
    """
    Pre-wrap to the console width instead of letting rich do it: rich restarts
    a wrapped line at column 0, which throws away the indentation that shows
    what belongs to which command.
    """
    if not text:
        return []
    pad = " " * indent
    return textwrap.wrap(
        text,
        width=max(20, width),
        initial_indent=pad,
        subsequent_indent=" " * (hanging if hanging is not None else indent),
    ) or [pad + text]


def _print_extended_help(group_cmd, ctx):
    console = Console()
    width = min(console.width, 100)
    console.print(f"\n[bold]Usage:[/bold] {ctx.info_name} [OPTIONS] COMMAND [ARGS]...")
    console.print("\nTUI for the yunetas SDK: build, deploy and manage yunos.\n")

    grouped = {name: cmds for name, cmds in EXTENDED_HELP_GROUPS}
    placed = {c for cmds in grouped.values() for c in cmds}
    leftovers = sorted(set(group_cmd.commands) - placed)
    sections = list(EXTENDED_HELP_GROUPS) + ([("Other", leftovers)] if leftovers else [])

    for title, names in sections:
        visible = [n for n in names if n in group_cmd.commands]
        if not visible:
            continue
        console.print(f"[bold cyan]── {title} " + "─" * max(0, 60 - len(title)))
        for name in visible:
            cmd = group_cmd.commands[name]
            console.print(f"  [bold green]{name}[/bold green]")
            for paragraph in _command_help_text(cmd).split("\n\n"):
                text = " ".join(paragraph.split())
                for line in _wrapped(text, width - 6, 6):
                    console.print(f"[dim]{line}[/dim]", highlight=False)

            rows = []
            for param in cmd.params:
                flags = ", ".join(param.opts) if param.opts else param.name
                rows.append((flags, " ".join((getattr(param, "help", None) or "").split())))
            if rows:
                col = max(len(f) for f, _ in rows)
                for flags, help_text in rows:
                    head = f"      {flags:<{col}}  "
                    lines = _wrapped(help_text, width - len(head), 0,
                                     hanging=0) or [""]
                    console.print(f"[yellow]{head}[/yellow]{lines[0].strip()}",
                                  highlight=False)
                    for extra in lines[1:]:
                        console.print(" " * len(head) + extra.strip(), highlight=False)
            console.print()

    console.print("[dim]Run '%s COMMAND --help' for a single command.[/dim]\n"
                  % ctx.info_name)


def run():
    command = typer.main.get_command(app)
    default_format_help = command.format_help

    def format_help(ctx, formatter):
        # Only reached for the TOP-LEVEL command, so `yunetas sync --help`
        # keeps click's own rendering. Bare `yunetas` reaches this through the
        # callback's get_help() on a *different* command object, so it still
        # gets the compact listing -- which is the distinction we want.
        if "--help" in sys.argv[1:] or "-h" in sys.argv[1:]:
            _print_extended_help(command, ctx)
            return
        default_format_help(ctx, formatter)

    command.format_help = format_help
    command()


#--------------------------------------------------#
#   Project registry helpers
#--------------------------------------------------#
def load_registered_projects():
    """
    Load the project registry (~/.yuneta/projects.json).

    Returns:
        list: list of {"name": str, "path": str} dicts (empty if no registry).
    """
    if not os.path.isfile(PROJECTS_REGISTRY_PATH):
        return []
    try:
        with open(PROJECTS_REGISTRY_PATH, "r") as f:
            data = json.load(f)
    except Exception as e:
        print(f"[red]Error: cannot read project registry '{PROJECTS_REGISTRY_PATH}': {e}[/red]")
        raise typer.Exit(code=1)

    projects = data.get("projects", []) if isinstance(data, dict) else None
    if not isinstance(projects, list):
        print(f"[red]Error: malformed project registry '{PROJECTS_REGISTRY_PATH}'.[/red]")
        raise typer.Exit(code=1)
    return projects


def save_registered_projects(projects):
    """
    Save the project registry (~/.yuneta/projects.json).
    """
    try:
        os.makedirs(YUNETA_USER_DIR, exist_ok=True)
        with open(PROJECTS_REGISTRY_PATH, "w") as f:
            json.dump({"projects": projects}, f, indent=4)
            f.write("\n")
    except Exception as e:
        print(f"[red]Error: cannot write project registry '{PROJECTS_REGISTRY_PATH}': {e}[/red]")
        raise typer.Exit(code=1)


def load_registered_nodes():
    """
    Load the node registry (~/.yuneta/nodes.json).

    Returns:
        list: list of node dicts (empty if no registry).
    """
    if not os.path.isfile(NODES_REGISTRY_PATH):
        return []
    try:
        with open(NODES_REGISTRY_PATH, "r") as f:
            data = json.load(f)
    except Exception as e:
        print(f"[red]Error: cannot read node registry '{NODES_REGISTRY_PATH}': {e}[/red]")
        raise typer.Exit(code=1)

    nodes = data.get("nodes", []) if isinstance(data, dict) else None
    if not isinstance(nodes, list):
        print(f"[red]Error: malformed node registry '{NODES_REGISTRY_PATH}'.[/red]")
        raise typer.Exit(code=1)
    return nodes


def save_registered_nodes(nodes):
    """
    Save the node registry (~/.yuneta/nodes.json), owner-readable only.
    """
    try:
        os.makedirs(YUNETA_USER_DIR, exist_ok=True)
        with open(NODES_REGISTRY_PATH, "w") as f:
            json.dump({"nodes": nodes}, f, indent=4)
            f.write("\n")
        # It carries no secret by design, but it does map out the deploy
        # surface of this machine. No reason for anyone else to read it.
        os.chmod(NODES_REGISTRY_PATH, 0o600)
    except Exception as e:
        print(f"[red]Error: cannot write node registry '{NODES_REGISTRY_PATH}': {e}[/red]")
        raise typer.Exit(code=1)


def find_registered_node(name):
    """
    Resolve a node by registry name, or exit with the list of known ones.
    """
    nodes = load_registered_nodes()
    for n in nodes:
        if n.get("name") == name:
            return n
    known = ", ".join(sorted(n.get("name", "?") for n in nodes)) or "(none)"
    print(f"[red]Error: node '{name}' is not registered. Registered: {known}[/red]")
    print("[yellow]Add it with 'yunetas register-node <name> --url ... | --ssh ...'.[/yellow]")
    raise typer.Exit(code=1)


def _free_local_port():
    """
    Ask the OS for a free port, then hand it to ssh. There is a race here
    (the port is released before ssh binds it) but it is the standard trick
    and the window is microseconds on a machine that is not port-scanning
    itself.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check_ssh_target(target):
    """
    The SSH target of a node (`host`, `user@host`, or a Host of ssh_config),
    or ValueError. `--ssh` takes any text and the registry is a file that can
    be edited by hand: a target that starts with `-` would be read by ssh as
    an option (`-oProxyCommand=...` runs a command), and one with a blank is
    never a host.
    """
    if not isinstance(target, str) or not target:
        raise ValueError("the SSH target is empty")
    if target.startswith("-"):
        raise ValueError(
            f"the SSH target '{target}' starts with '-': ssh would read it as an option"
        )
    for ch in target:
        if ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F:
            raise ValueError(f"the SSH target {target!r} has a blank or a control character")
    user, at, host = target.rpartition("@")
    if at and (not user or not host or host.startswith("-")):
        raise ValueError(f"the SSH target '{target}' is not host or user@host")
    return target


def check_agent_port(port):
    """A TCP port as an int in 1..65535, or ValueError."""
    if isinstance(port, bool):
        raise ValueError(f"the agent port {port!r} is not a port")
    try:
        value = int(port)
    except (TypeError, ValueError):
        raise ValueError(f"the agent port {port!r} is not a number")
    if not 1 <= value <= 65535:
        raise ValueError(f"the agent port {value} is out of range (1-65535)")
    return value


def ssh_tunnel_argv(ssh_target, local_port, agent_port):
    """
    The argv of the ssh that forwards 127.0.0.1:<local_port> of this machine
    to the agent port on the loopback of the node.

    The bind address is said in the -L: without it, `GatewayPorts yes` in the
    operator's ssh_config opens the port to the network. `--` ends the
    options, so the target is never one.

    WHAT STAYS OPEN: the port is TCP on this machine's loopback, and the
    agent takes whoever reaches its loopback for the local user yuneta. So
    while the command runs, any local account of this machine can connect to
    the port and command the node, and one that binds the port before ssh
    does (see _free_local_port) is taken for the tunnel. On a machine shared
    with other accounts, register the node with --url wss://... instead.
    """
    target = check_ssh_target(ssh_target)
    return [
        "ssh", "-N",
        "-o", "ConnectTimeout=20",
        "-o", "ExitOnForwardFailure=yes",
        "-L", f"127.0.0.1:{check_agent_port(local_port)}:127.0.0.1:{check_agent_port(agent_port)}",
        "--", target,
    ]


class NodeConnection:
    """
    Resolve a registered node into the arguments the agent tools need, and
    own the SSH tunnel when the node is reached that way.

    Two access modes:

      direct  the node's agent is reachable from here (typically wss:// on
              1993 with OAuth2). `url` is used as-is.
      tunnel  only the node's LOCAL agent port is open (ws:// on 1991 bound
              to 127.0.0.1, which is the default and the safer posture). We
              forward a local port over SSH and talk to that. The agent
              takes whoever is on its loopback for the local user yuneta,
              and the forwarded port is open to every local account of this
              machine while the command runs: see ssh_tunnel_argv().

    Used as a context manager so the tunnel dies with the command, including
    on failure — a leaked `ssh -N` would silently keep a port open.
    """

    def __init__(self, node, force_tunnel=False):
        self.node = node
        self.force_tunnel = force_tunnel
        self.proc = None
        self.url = None
        self.jwt = None
        self.jwt_asked = False

    def __enter__(self):
        node = self.node
        url = node.get("url")
        ssh_target = node.get("ssh")

        use_tunnel = bool(ssh_target) and (self.force_tunnel or not url)
        if use_tunnel:
            local_port = _free_local_port()
            try:
                remote_port = check_agent_port(node.get("agent_port", 1991))
                argv = ssh_tunnel_argv(ssh_target, local_port, remote_port)
            except ValueError as e:
                print(f"[red]Error: node '{escape(str(node.get('name')))}': {escape(str(e))}.[/red]")
                raise typer.Exit(code=1)
            print(f"[cyan]Tunnelling {ssh_target}:{remote_port} -> 127.0.0.1:{local_port}[/cyan]")
            self.proc = subprocess.Popen(argv)
            if not self._wait_for_port(local_port):
                self.__exit__(None, None, None)
                print(f"[red]Error: SSH tunnel to '{ssh_target}' did not come up.[/red]")
                raise typer.Exit(code=1)
            self.url = f"ws://127.0.0.1:{local_port}"
        elif url:
            self.url = url
        else:
            print(f"[red]Error: node '{node.get('name')}' has neither 'url' nor 'ssh'.[/red]")
            raise typer.Exit(code=1)

        return self

    def _wait_for_port(self, port, timeout=20.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc is not None and self.proc.poll() is not None:
                return False    # ssh died (bad host, auth, port in use)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    return True
            time.sleep(0.2)
        return False

    def tls_args(self):
        """The TLS flags of a wss:// agent, from the registry."""
        out = []
        for flag, key in (
            ("--ssl-trusted-certificate", "ssl_trusted_certificate"),
            ("--ssl-server-name", "ssl_server_name"),
        ):
            value = self.node.get(key)
            if value:
                out += [flag, value]
        return out

    def identity_args(self):
        """The OAuth2 identity flags of a wss:// agent, from the registry."""
        out = []
        for flag, key in (
            ("-I", "issuer"),
            ("-Z", "client_id"),
            ("-x", "user_id"),
        ):
            value = self.node.get(key)
            if value:
                out += [flag, value]
        return out

    def args(self):
        """
        The flags to forward to the agent tools (sync_binaries, sync_configs,
        set_start_priorities).

        Credentials are read from the environment, never from the registry.
        Only the OAuth2 identity (issuer/client/user) is stored. The password
        and the client secret are NOT put on the tool's command line, where
        any local user reads them in `ps` for the whole run: the tool inherits
        them in $YUNETA_OAUTH_PASSW / $YUNETA_OAUTH_CLIENT_SECRET and logs in
        once with them. Nor is a jwt given in $YUNETA_OAUTH_JWT (up to 1.1.1
        it went as `-j <jwt>`): the tool inherits it too, and takes it when
        it has no --jwt, for a wss:// url only (a tunnelled ws:// agent
        trusts its loopback).
        """
        out = ["-u", self.url]

        # A tunnelled ws:// agent needs no OAuth2: the SSH session already
        # authenticated us, and the agent trusts its own loopback.
        if self.url.startswith("wss://"):
            out += self.identity_args() + self.tls_args()

        return out

    def get_jwt(self):
        """
        The jwt for the ycommand calls of this CLI: $YUNETA_OAUTH_JWT, or one
        password grant with the registry identity and $YUNETA_OAUTH_PASSW,
        asked once and reused. None when there is nothing to log in with.
        """
        if self.jwt_asked:
            return self.jwt
        self.jwt_asked = True

        self.jwt = os.environ.get(ENV_OAUTH_JWT) or None
        if self.jwt:
            return self.jwt

        node = self.node
        passw = os.environ.get(ENV_OAUTH_PASSW)
        if passw and node.get("user_id") and node.get("issuer"):
            # Exits 2 with the reason when the login fails, as the tools do.
            self.jwt = obtain_jwt(types.SimpleNamespace(
                jwt=None,
                user_id=node["user_id"],
                user_passw=passw,
                issuer=node["issuer"],
                token_endpoint=None,
                client_id=node.get("client_id"),
                client_secret=os.environ.get(ENV_OAUTH_CLIENT_SECRET),
            ))
        return self.jwt

    def ycommand_args(self):
        """
        The connection flags of one ycommand call made by this CLI.

        With a jwt, only the url, the jwt and the TLS flags: ycommand runs its
        own password grant whenever it is given an issuer and a user id, even
        next to -j, so the identity flags must not travel with the jwt. And it
        knows no --client-secret: a confidential client is handled by the
        token request in get_jwt(). The jwt goes as jwt_args() gives it: in
        the environment (--jwt-env) with a ycommand that takes it there, and
        as `-j <jwt>` with an older one.
        """
        out = ["-u", self.url]
        if self.url.startswith("wss://"):
            jwt = self.get_jwt()
            if jwt:
                out += jwt_args(ycommand_path(), jwt) + self.tls_args()
            else:
                out += self.identity_args() + self.tls_args()
        return out

    def __exit__(self, exc_type, exc, tb):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        return False


#   The node connection in play. Every ycommand call of this CLI has to carry
#   its url, credential and TLS flags, or a wss:// node answers nothing and
#   ycommand retries for ever -- with the terminal's stdin, which drops the
#   operator inside an interactive session. Kept as the connection, not as a
#   list of flags, so the login happens only when a call needs it.
AGENT_CONN = None


def set_agent_flags(conn):
    """Record the resolved node connection."""
    global AGENT_CONN
    AGENT_CONN = conn


def ycmd_conn_flags(url):
    """Connection flags for one ycommand call: the node's, or a bare url."""
    if AGENT_CONN is not None:
        return AGENT_CONN.ycommand_args()
    return ["-u", url] if url else []


def resolve_node_connection(node_name, url, force_tunnel=False):
    """
    Turn the --node/--url pair into a context manager yielding the connection.

    --url alone keeps working exactly as before (no registry involved), so
    nothing that scripts the old flags breaks.
    """
    if node_name and url:
        print("[red]Error: use --node or --url, not both.[/red]")
        raise typer.Exit(code=1)

    if node_name:
        return NodeConnection(find_registered_node(node_name), force_tunnel)

    # No node: behave as before. A bare url (or the tool's own default) with
    # no tunnel to manage.
    return NodeConnection({"name": "(none)", "url": url or "ws://127.0.0.1:1991"})


def installed_yuno_roles(directories):
    """
    The yuno roles the build trees of `directories` installed in
    outputs/yunos, read from their build/install_manifest.txt (written by
    `make install`; a tree never installed has none). Entries are
    YUNETAS_BASE-relative (wildcards allowed, as DIRECTORIES) or absolute.
    """
    roles = set()
    base_path = Path(YUNETAS_BASE)
    yunos_dir = os.path.join(YUNETAS_BASE, "outputs", "yunos") + os.sep
    for directory in directories:
        if os.path.isabs(directory):
            path_pattern = Path(directory)
        else:
            path_pattern = base_path / directory
        for dir_path in path_pattern.parent.glob(path_pattern.name):
            manifest = dir_path / "build" / "install_manifest.txt"
            if not manifest.is_file():
                continue
            for line in manifest.read_text(errors="replace").splitlines():
                line = line.strip()
                if not line.startswith(yunos_dir):
                    continue
                role = line[len(yunos_dir):]
                if not role or os.sep in role:
                    continue
                roles.add(role)
    return roles


def find_yuno_role_collisions(projects):
    """
    {role: {owner, ...}} for every yuno role installed in outputs/yunos by
    more than one of: the SDK ("yunetas") and the registered `projects`.
    From what each one installed last, so a role a project no longer builds
    stops counting once its tree is installed again.
    """
    owners = {}
    for role in installed_yuno_roles(DIRECTORIES):
        owners.setdefault(role, set()).add("yunetas")
    for project in projects:
        for role in installed_yuno_roles([project_yunos_dir(project)]):
            owners.setdefault(role, set()).add(project["name"])
    return {role: who for role, who in owners.items() if len(who) > 1}


def project_yunos_dir(project):
    """
    Return the buildable yunos/ directory of a registered project.
    """
    return os.path.join(project["path"], "yunos")


def sdk_has_sources():
    """
    True when YUNETAS_BASE holds the framework sources (a development node).

    A runtime-only node (.deb/.rpm sparse SDK) ships outputs/, outputs_ext/,
    tools/ and .config but no sources and no YUNETA_VERSION: there is nothing
    to init/build/clean there, only the registered projects.
    """
    return os.path.isfile(os.path.join(YUNETAS_BASE, "YUNETA_VERSION"))


def resolve_selection(project_names, sdk_only):
    """
    Decide what init/build/clean must process.

    Args:
        project_names (list|None): positional project names (None/empty = not given).
        sdk_only (bool): --sdk-only flag.

    Returns:
        tuple: (include_sdk: bool, projects: list)
            - no names, no flag  -> SDK + every registered project
            - names given        -> only those projects (SDK skipped)
            - --sdk-only         -> only the SDK

    On a runtime-only node the SDK is never selectable: with no names the
    command silently narrows to the registered projects, and --sdk-only is an
    error (it asks for the one thing that cannot be done there).
    """
    if sdk_only and project_names:
        print("[red]Error: --sdk-only and project names are mutually exclusive.[/red]")
        raise typer.Exit(code=1)

    runtime_only = not sdk_has_sources()

    if sdk_only:
        if runtime_only:
            print(f"[red]Error: no YUNETA_VERSION in '{YUNETAS_BASE}' (runtime-only SDK): "
                  f"there are no framework sources to build.[/red]")
            raise typer.Exit(code=1)
        return True, []

    registered = load_registered_projects()
    if project_names:
        by_name = {p["name"]: p for p in registered}
        selected = []
        for name in project_names:
            if name not in by_name:
                known = ", ".join(sorted(by_name)) or "(none)"
                print(f"[red]Error: project '{name}' is not registered. Registered: {known}[/red]")
                raise typer.Exit(code=1)
            selected.append(by_name[name])
        return False, selected

    if runtime_only:
        if not registered:
            print(f"[red]Error: runtime-only SDK in '{YUNETAS_BASE}' and no registered project: "
                  f"nothing to do. Register one with 'yunetas register-project <path>'.[/red]")
            raise typer.Exit(code=1)
        print("[yellow]Runtime-only SDK: skipping the framework, "
              "processing the registered projects.[/yellow]")
        return False, registered

    return True, registered


def run_agent_tool(script_name, args, cwd=None):
    """
    Run one of the bundled agent tools, forwarding arguments.

    They ship inside this package (``yunetas.agent_tools``) rather than being
    read from ``$YUNETAS_BASE/tools/agent/``, so the CLI and the tools it
    drives are always the same version. When they were released separately, a
    ``pipx install --upgrade yunetas`` could hand a new flag to a script from
    an older SDK and die with "unrecognized arguments".

    Still a subprocess, not an import: the tools own their exit codes and
    install their own signal handlers (sync_configs wipes its plaintext
    workdir on SIGINT/SIGTERM), and running them in-process would put both
    under typer's control.

    Returns:
        int: the tool's exit code.
    """
    module = "yunetas.agent_tools.%s" % script_name[:-len(".py")] \
        if script_name.endswith(".py") else "yunetas.agent_tools.%s" % script_name

    env = os.environ.copy()
    env.setdefault("YUNETAS_BASE", YUNETAS_BASE)
    env.pop(ENV_YCOMMAND_JWT, None)     # the token of this CLI's own ycommand calls: the tool logs in itself
    result = subprocess.run(
        [sys.executable, "-m", module] + list(args), cwd=cwd, env=env
    )
    return result.returncode


def resolve_batches_dir(path):
    """
    The batches directory (the one holding the <host>/ dirs) that a
    --batches-dir names: the directory itself, or its batches/ or
    yunos/batches/, so the root of an operations repository or of a project
    works as well as the batches dir. None when the path is no directory.
    """
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(path):
        return None
    for sub in ("batches", os.path.join("yunos", "batches")):
        candidate = os.path.join(path, sub)
        if os.path.isdir(candidate):
            return candidate
    return path


def config_sources(project, batches_dirs, optional=False):
    """
    Where the configs come from, as (name, batches_dir) pairs: the
    --batches-dir directories when given (no project needed: an operations
    repository holding batches/<host>/ is not a project), otherwise the
    yunos/batches/ of each selected registered project. --batches-dir takes
    the configs INSTEAD of the projects, so --project with it is refused. A
    directory reached twice (named twice, or by a symlink) is synced once.
    With no project registered there is nothing to sync from: it says why and
    exits 1, or returns [] when `optional` ('sync', which still has the
    binaries to push).
    """
    if batches_dirs and project:
        print("[red]Error: --batches-dir and --project cannot go together: "
              "--batches-dir takes the configs instead of the registered "
              "projects. Give one or the other.[/red]")
        raise typer.Exit(code=1)

    seen = set()

    def first_time(batches_dir, said_as):
        real = os.path.realpath(batches_dir)
        if real in seen:
            print(f"[yellow]'{said_as}' is '{batches_dir}' again: synced once.[/yellow]")
            return False
        seen.add(real)
        return True

    if batches_dirs:
        sources = []
        for d in batches_dirs:
            resolved = resolve_batches_dir(d)
            if resolved is None:
                print(f"[red]Error: --batches-dir '{d}' is not a directory.[/red]")
                raise typer.Exit(code=1)
            if first_time(resolved, d):
                sources.append((resolved, resolved))
        return sources

    # Not resolve_selection() without names: on a package node it exits when no
    # project is registered, because there is nothing to BUILD there.
    if project:
        _, selected_projects = resolve_selection(project, False)
    else:
        selected_projects = load_registered_projects()
    if not selected_projects:
        if optional:
            print("[yellow]No projects registered: only the binaries will be synced, "
                  "NOT the configs. If a new binary needs a new config, give its "
                  "directory of batches/<host>/ with '--batches-dir <dir>', or use "
                  "'yunetas register-project <path>'.[/yellow]")
            return []
        print("[yellow]No projects registered: nothing to take configs from. Use "
              "'yunetas register-project <path>', or '--batches-dir <dir>' for a "
              "directory of batches/<host>/ (an operations repository).[/yellow]")
        raise typer.Exit(code=1)
    sources = []
    for proj in selected_projects:
        batches_dir = os.path.join(project_yunos_dir(proj), "batches")
        if first_time(batches_dir, proj["name"]):
            sources.append((proj["name"], batches_dir))
    return sources


def push_configs(sources, host, url, forwarded):
    """
    Realm-match the batches/<host>/ directories of each source (name,
    batches_dir) and run sync_configs.py on every match. Shared by the
    'sync-configs' and 'sync' commands. Returns (exit_code, synced_count).

    Without `host`, batches dirs are matched against the realm_ids the local
    agent manages ('*list-realms'); with `host`, only that dir is targeted; if
    the agent is unreachable it falls back to the legacy single-hostname guess.
    """
    # Without --host, auto-match batches dirs against the agent's realm_ids.
    realm_ids = None
    if not host:
        realm_ids = local_realm_ids(url)
        if realm_ids is None:
            print("[yellow]Could not query the agent for realms (*list-realms); falling back to "
                  "hostname match. Pass --host to target a specific batches dir.[/yellow]")
        elif not realm_ids:
            print("[yellow]The agent reports no enabled realms to match against.[/yellow]")

    exit_code = 0
    synced = 0
    for name, batches_dir in sources:
        if not os.path.isdir(batches_dir):
            print(f"[yellow]Skipping {name}: no '{batches_dir}'.[/yellow]")
            continue

        hosts = sorted(
            d for d in os.listdir(batches_dir)
            if os.path.isdir(os.path.join(batches_dir, d))
        )

        if host:
            if host not in hosts:
                print(f"[yellow]Skipping {name}: no batches for host '{host}' (available: {', '.join(hosts) or 'none'}).[/yellow]")
                continue
            chosen_hosts = [host]
        elif realm_ids is not None:
            chosen_hosts = [h for h in hosts if h in realm_ids]
            if not chosen_hosts:
                print(f"[yellow]Skipping {name}: no batches/<host>/ matches a local realm_id "
                      f"(batches: {', '.join(hosts) or 'none'}; realms: {', '.join(sorted(realm_ids)) or 'none'}).[/yellow]")
                continue
        else:
            # Fallback: legacy single-hostname guess (agent unreachable).
            candidates = {socket.gethostname(), socket.getfqdn()}
            chosen_hosts = [h for h in hosts if h in candidates]
            if len(chosen_hosts) != 1:
                print(f"[red]Error: cannot guess the target host for '{name}'. Pass --host. Available: {', '.join(hosts) or 'none'}[/red]")
                raise typer.Exit(code=1)

        for chosen in chosen_hosts:
            config_dir = os.path.join(batches_dir, chosen)
            print(f"[cyan]Syncing configs: {name} -> {chosen} ({config_dir})[/cyan]")
            ret = run_agent_tool("sync_configs.py", forwarded + [config_dir])
            synced += 1
            if ret != 0:
                exit_code = ret

    return exit_code, synced


#--------------------------------------------------#
#   ycommand helpers (talk to the local agent)
#--------------------------------------------------#
# ycommand wraps a JSON payload with a leading blank line and a coloured footer.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _parse_leading_json(text):
    """
    Decode the first JSON value found in ycommand's stdout (ANSI stripped),
    ignoring whatever trails it. Raises ValueError if none is present.
    """
    clean = _ANSI_RE.sub("", text or "")
    start = next((i for i, ch in enumerate(clean) if ch in "[{"), None)
    if start is None:
        raise ValueError("no JSON value found")
    obj, _ = json.JSONDecoder().raw_decode(clean[start:])
    return obj


def ycommand_path():
    """Resolve the ycommand binary, or None if not on PATH."""
    return shutil.which("ycommand")


def run_ycommand(ycommand, url, cmd_str, dry_run=False, timeout=300, echo_output=True):
    """
    Run one `ycommand -c '<cmd_str>'`, echoing it. Returns (ok, stdout).
    `ok` is False on a non-zero exit or an error answer (is_error_answer()).

    With echo_output=False the captured stdout is still returned but not
    printed — used when the caller renders its own concise summary instead
    of dumping ycommand's verbose table (e.g. find-new-yunos).
    """
    cmd = [ycommand] + ycmd_conn_flags(url)
    cmd += ["-c", cmd_str]
    print(f"[cyan]>> ycommand -c '{cmd_str}'[/cyan]")
    if dry_run:
        print("   [dim](dry-run, not executed)[/dim]")
        return True, ""
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[red]   ERROR: {e}[/red]")
        return False, ""
    out = (res.stdout or "").strip()
    if out and echo_output:
        print(out)
    err = (res.stderr or "").strip()
    if err:
        print(f"[dim]{err}[/dim]")
    ok = res.returncode == 0 and not is_error_answer(out)
    return ok, out


def local_realm_ids(url=None):
    """
    Realm ids the local agent manages, via '*list-realms'.

    Returns a set of enabled realm_id strings, or None if the agent can't be
    queried (binary missing, connection refused, unparsable answer).
    """
    ycommand = ycommand_path()
    if not ycommand:
        return None
    cmd = [ycommand] + ycmd_conn_flags(url)
    cmd += ["-c", "*list-realms"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        data = _parse_leading_json(res.stdout)
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, list):
        return None
    ids = set()
    for r in data:
        if isinstance(r, dict) and r.get("id") and not r.get("realm_disabled"):
            ids.add(r["id"])
    return ids


def snap_exists(ycommand, url, name):
    """
    True/False whether a snap named `name` exists on the agent; None if the
    snap list can't be read. The 'snaps' command renders a table whose Name
    column holds the name quoted, so an exact quoted match is unambiguous.
    """
    cmd = [ycommand] + ycmd_conn_flags(url)
    cmd += ["-c", "snaps"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    text = _ANSI_RE.sub("", res.stdout or "")
    return f'"{name}"' in text


def active_snap_name(ycommand, url):
    """
    Name of the currently active snap on the agent, or None if none is active.
    Returns None too if the snap list can't be read (the caller then falls back
    to the by-name idempotency check). Uses '*snaps' (the leading '*' makes
    ycommand emit raw JSON); the agent keeps at most one snap active (treedb
    activates a single tag), so the first record flagged active wins.
    """
    cmd = [ycommand] + ycmd_conn_flags(url)
    cmd += ["-c", "*snaps"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    try:
        data = _parse_leading_json(res.stdout)
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, list):
        return None
    for snap in data:
        if isinstance(snap, dict) and snap.get("active"):
            return snap.get("name") or "(unnamed)"
    return None


def kconfig2include(config_file_path):
    """
    Convert a Kconfig-style configuration file into a C-style header content.

    Args:
        config_file_path (str): Path to the configuration file.

    Returns:
        str: Generated C header content.
    """
    header_content = ""

    try:
        with open(config_file_path, "r") as config_file:
            for line in config_file:
                line = line.strip()  # Remove leading and trailing whitespace
                if not line or line.startswith("#"):
                    continue  # Skip comments and empty lines

                # Split configuration line into key and value
                if "=" in line:
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip()

                    # Process value
                    if value == "y":
                        header_content += f"#define {key} 1\n"
                    elif value.isdigit():
                        header_content += f"#define {key} {value}\n"
                    else:
                        value = value.strip('"')  # Remove quotes if present
                        header_content += f"#define {key} \"{value}\"\n"

    except Exception as e:
        raise RuntimeError(f"Error processing configuration file {config_file_path}: {e}")

    return header_content

def write_generated_header(path, content):
    """
    Write a generated header only when its TEXT changes. Returns True when
    it was written.

    It used to be written when its source was NEWER (mtimes): a source put
    back with an older time (cp -p, a branch switch) left the header saying
    the old version, and a source touched with nothing changed rewrote it,
    and every file that includes it was rebuilt for nothing.
    """
    if os.path.isfile(path):
        with open(path) as f:
            if f.read() == content:
                return False
    with open(path, "w") as f:
        f.write(content)
    return True

def setup_yuneta_environment(reset_outputs=False):
    """
    Check and configure Yuneta environment variables, and prepare directories for generated files.
    Ensures YUNETAS_BASE and its required files exist.
    Generates yuneta_version.h and yuneta_config.h using kconfig2include.
    """
    #--------------------------------------------------#
    # Check if YUNETA_VERSION and .config files exist in YUNETAS_BASE
    #--------------------------------------------------#
    yuneta_version_path2 = os.path.join(YUNETAS_BASE, "YUNETA_VERSION")
    yuneta_config_path = os.path.join(YUNETAS_BASE, ".config")

    # A runtime-only node (.deb/.rpm sparse SDK) has outputs/, outputs_ext/,
    # tools/ and .config but NO framework sources and NO YUNETA_VERSION:
    # the generated headers are shipped inside outputs/include.
    has_framework_sources = os.path.isfile(yuneta_version_path2)

    if not os.path.isfile(yuneta_config_path):
        print(f"Error: .config file not found in '{YUNETAS_BASE}'. Make it with "
              f"'yunetas menuconfig' (the menus) or 'yunetas menuconfig --defaults'.")
        sys.exit(1)

    if reset_outputs and not has_framework_sources:
        print(f"Error: no YUNETA_VERSION in '{YUNETAS_BASE}' (runtime-only SDK): "
              f"refusing to reset outputs/. Use 'yunetas init <project>'.")
        sys.exit(1)

    if has_framework_sources:
        # Only meaningful where menuconfig can be run: a runtime-only node gets
        # its .config from the .deb/.rpm and has no Kconfig tree to re-run.
        final_messages.append(
            f"\n[yellow]WARNING:[/yellow] The file [green]'yuneta_config.h'[/green] is created "
            f"by init or build option but from options selected previously by "
            f"[blue]yunetas menuconfig[/blue] \n"
        )


    #--------------------------------------------------#
    #   Detect compiler from .config (Clang, GCC)
    #--------------------------------------------------#
    global compiler
    compiler = get_compiler_from_config()

    #--------------------------------------------------#
    # Get parent directory of YUNETAS_BASE and set up output directories
    #--------------------------------------------------#
    # yunetas_parent_base_dir = os.path.dirname(YUNETAS_BASE)
    outputs_dir = os.path.join(YUNETAS_BASE, "outputs")
    inc_dest_dir = os.path.join(outputs_dir, "include")
    lib_dest_dir = os.path.join(outputs_dir, "lib")
    bin_dest_dir = os.path.join(outputs_dir, "bin")
    yunos_dest_dir = os.path.join(outputs_dir, "yunos")

    try:
        if reset_outputs:
            if os.path.isdir(outputs_dir):
                shutil.rmtree(outputs_dir)
        # Create 'outputs/include' directory if it doesn't exist
        os.makedirs(outputs_dir, exist_ok=True)
        os.makedirs(inc_dest_dir, exist_ok=True)
        os.makedirs(lib_dest_dir, exist_ok=True)
        os.makedirs(bin_dest_dir, exist_ok=True)
        os.makedirs(yunos_dest_dir, exist_ok=True)
    except OSError as e:
        print(f"Error: Unable to create directories '{outputs_dir}'. {e}")
        sys.exit(1)

    #--------------------------------------------------#
    # Generate yuneta_version.h from YUNETA_VERSION
    #--------------------------------------------------#
    yuneta_version_h_path = os.path.join(inc_dest_dir, "yuneta_version.h")
    if not has_framework_sources:
        # Runtime-only SDK: the header must have been shipped in outputs/include
        if not os.path.isfile(yuneta_version_h_path):
            print(f"Error: neither YUNETA_VERSION nor a shipped '{yuneta_version_h_path}' found.")
            sys.exit(1)
    else:
        version_header_content = """\
/*
 *  Yuneta Version
 *  Automatically generated file. DO NOT EDIT.
 *  Set version in YUNETA_VERSION file.
 *
 *  Copyright (c) ArtGins
 */
#pragma once

"""
        try:
            version_header_content += kconfig2include(yuneta_version_path2)
            if write_generated_header(yuneta_version_h_path, version_header_content):
                final_messages.append(f"Generated 'yuneta_version.h' at {yuneta_version_h_path}")
        except Exception as e:
            print(f"Error: Unable to generate yuneta_version.h. {e}")
            sys.exit(1)

    #--------------------------------------------------#
    # Generate yuneta_config.h from .config
    #--------------------------------------------------#
    yuneta_config_h_path = os.path.join(inc_dest_dir, "yuneta_config.h")
    config_header_content = """\
/*
 *  Yuneta Configuration
 *  Automatically generated file. DO NOT EDIT.
 *  Set configuration in .config file.
 *  Modify with `menuconfig` command in yunetas root directory.
 *
 *  Copyright (c) ArtGins
 */
#pragma once

"""
    try:
        config_header_content += kconfig2include(yuneta_config_path)
        if write_generated_header(yuneta_config_h_path, config_header_content):
            final_messages.append(f"Generated 'yuneta_config.h' at {yuneta_config_h_path}")
    except Exception as e:
        print(f"Error: Unable to generate yuneta_config.h. {e}")
        sys.exit(1)

    msg = f"Setup completed successfully:"
    final_messages.append(msg)

    msg = f"  - YUNETAS_BASE: {YUNETAS_BASE}"
    final_messages.append(msg)

    if has_framework_sources:
        msg = f"  - YUNETA_VERSION: {yuneta_version_path2}"
    else:
        msg = f"  - YUNETA_VERSION: (runtime-only SDK, headers shipped in outputs/include)"
    final_messages.append(msg)

    msg = f"  - [green]'.config'[/green]: {yuneta_config_path}"
    final_messages.append(msg)

    msg = f"  - Include directory: {inc_dest_dir}"
    final_messages.append(msg)


#--------------------------------------------------#
#   Detect compiler from .config
#--------------------------------------------------#
def get_compiler_from_config():
    """
    Parse .config and return CC (C compiler) based on CONFIG_USE_COMPILER_*
    """
    config_path = os.path.join(YUNETAS_BASE, ".config")
    if not os.path.isfile(config_path):
        return None

    with open(config_path, "r") as f:
        for line in f:
            line = line.strip()
            if line == "CONFIG_USE_COMPILER_CLANG=y":
                return "clang"
            elif line == "CONFIG_USE_COMPILER_GCC=y":
                return "gcc"

    return None


#--------------------------------------------------#
#   Detect build type from .config
#--------------------------------------------------#
def get_build_type_from_config():
    """
    Parse .config and return build type based on CONFIG_BUILD_TYPE_*
    """
    config_path = os.path.join(YUNETAS_BASE, ".config")
    if not os.path.isfile(config_path):
        return None

    with open(config_path, "r") as f:
        for line in f:
            line = line.strip()
            if line == "CONFIG_BUILD_TYPE_RELEASE=y":
                return "Release"
            elif line == "CONFIG_BUILD_TYPE_DEBUG=y":
                return "Debug"
            elif line == "CONFIG_BUILD_TYPE_RELWITHDEBINFO=y":
                return "RelWithDebInfo"
            elif line == "CONFIG_BUILD_TYPE_MINSIZEREL=y":
                return "MinSizeRel"

    return None


#--------------------------------------------------#
#   Process directories and run cmake
#--------------------------------------------------#
def process_directories(directories: List[str]):
    """
    Process directories and execute cmake with build type and detected compiler

    Args:
        directories (List[str]): List of directories to process.

    Returns:
        List of directories whose cmake failed. Empty means every one
        configured. Callers MUST NOT report success without checking it: a
        cmake that fails here (a glibc mismatch caught by libc_guard.cmake, a
        missing dependency) leaves no Makefile behind, so the later build
        breaks with an unrelated-looking error.
    """
    failed = []

    base_path = Path(YUNETAS_BASE)
    if not base_path.is_dir():
        print(f"[red]Error: YUNETAS_BASE '{YUNETAS_BASE}' does not exist or is not a directory.[/red]")
        raise typer.Exit(code=1)

    #--------------------------------------------------#
    #   Detect compiler from .config (Clang, GCC)
    #--------------------------------------------------#
    global compiler
    compiler = get_compiler_from_config()
    if compiler is None:
        print(f"[red]Error: No compiler found [/red]")
        raise typer.Exit(code=1)
    build_type = get_build_type_from_config()
    if build_type is None:
        print(f"[red]Error: No build type found [/red]")
        raise typer.Exit(code=1)

    CC = None
    if compiler == "clang":
        CC = "/usr/bin/clang"
    elif compiler == "gcc":
        CC = "/usr/bin/gcc"
    else:
        print(f"[red]Error: Compiler found [/red]")
        raise typer.Exit(code=1)

    for directory in directories:
        # Registered projects come as absolute paths; SDK entries are YUNETAS_BASE-relative
        if os.path.isabs(directory):
            path_pattern = Path(directory)
        else:
            path_pattern = base_path / directory
        for dir_path in path_pattern.parent.glob(path_pattern.name):  # Support wildcard directories
            if dir_path.is_dir():
                print(f"[cyan]Processing directory: {dir_path}[/cyan]")

                build_dir = dir_path / "build"

                try:
                    # Remove build directory if it exists, keeping the ctest logs
                    ctest_logs = {}
                    if build_dir.exists():
                        for log in build_dir.glob("*.txt"):
                            if CTEST_LOG_NAME.match(log.name):
                                ctest_logs[log.name] = log.read_bytes()
                        print(f"[yellow]Removing existing build directory: {build_dir}[/yellow]")
                        subprocess.run(["rm", "-rf", str(build_dir)], check=True)

                    # Create a new build directory
                    print(f"[green]Creating build directory: {build_dir}[/green]")
                    build_dir.mkdir(parents=True, exist_ok=True)
                    for name, data in ctest_logs.items():
                        (build_dir / name).write_bytes(data)
                    if ctest_logs:
                        print(f"[green]Kept {len(ctest_logs)} ctest log(s) in {build_dir}[/green]")

                    # Run cmake with build type and optional compiler
                    cmake_command = [
                        "cmake",
                        f"-DCMAKE_BUILD_TYPE={build_type}",
                        f"-DCMAKE_C_COMPILER={CC}",
                    ]
                    cmake_command.append("..")

                    print(f"[blue]Running cmake command '{cmake_command}' in '{build_dir}'[/blue]")
                    subprocess.run(cmake_command, cwd=build_dir, check=True)

                except subprocess.CalledProcessError as e:
                    print(f"[red]Error occurred while processing {dir_path}: {e}[/red]")
                    failed.append(dir_path)

    return failed


def process_build_command(directories: List[str], command: List[str], configure_missing: bool = False):
    """
    Process build commands (e.g., ["make", "install"], ["ninja", "clean"]) in specified directories.

    Args:
        directories (List[str]): List of directories to process.
        command (List[str]): The build command to execute as a list (e.g., ["make", "install"]).
        configure_missing (bool): a module with a CMakeLists.txt and no build
            directory is configured first, as `yunetas init` does, and then
            built. That is a module that came after the last init (a new yuno
            pulled in). Without it, the module is skipped with a yellow line:
            up to CLI 1.7.1 the build always skipped it, and the package of a
            deploy center that builds with `yunetas build` left the new yuno
            out (program_runner, SDK 7.34.31).
    """

    ret = 0
    base_path = Path(YUNETAS_BASE)
    if not base_path.is_dir():
        print(f"[red]Error: YUNETAS_BASE '{YUNETAS_BASE}' does not exist or is not a directory.[/red]")
        raise typer.Exit(code=1)

    for directory in directories:
        # Registered projects come as absolute paths; SDK entries are YUNETAS_BASE-relative
        if os.path.isabs(directory):
            path_pattern = Path(directory)
        else:
            path_pattern = base_path / directory
        for dir_path in path_pattern.parent.glob(path_pattern.name):  # Support wildcard directories
            if not dir_path.is_dir():
                continue

            cmake_file = dir_path / "CMakeLists.txt"
            if not cmake_file.exists():
                print(f"[yellow]Skipping {dir_path}: No CMakeLists.txt found[/yellow]")
                continue

            build_dir = dir_path / "build"
            if not build_dir.is_dir() and configure_missing:
                print(f"[yellow]{dir_path} has no build directory: it came after the last "
                      f"'yunetas init'. Configuring it as init does.[/yellow]")
                failed = process_directories([str(dir_path)])
                if failed or not build_dir.is_dir():
                    print(f"[red]Error: cmake did not configure {dir_path}: read the error above.[/red]")
                    raise typer.Exit(code=1)
                final_messages.append(
                    f"[yellow]{dir_path} had no build directory (a module newer than the last "
                    f"'yunetas init'): configured and built.[/yellow]"
                )
            if build_dir.is_dir():
                print(f"[cyan]Processing build directory: {build_dir}[/cyan]")
                try:
                    # Execute the specified build command
                    print(f"[blue]Running '{' '.join(command)}' in {build_dir}[/blue]")
                    subprocess.run(command, cwd=build_dir, check=True) #, env=env)
                except subprocess.CalledProcessError as e:
                    print(f"[red]Error occurred while running '{' '.join(command)}' in {build_dir}: {e}[/red]")
                    # typer.Exit, not the bare `exit()`: that one is installed
                    # by `site` and is absent under `python -S`, and it exits
                    # 255 instead of a plain 1.
                    raise typer.Exit(code=1)
            else:
                print(f"[yellow]Skipping {dir_path}: No build directory found[/yellow]")

    return ret

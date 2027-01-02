# TUI for yunetas

> This is the TUI (Terminal User Interface) for [Yuneta Simplified](https://yuneta.io)

<a href="https://yuneta.io/">
    <img src="https://github.com/artgins/yunetas/blob/main/docs/doc.yuneta.io/_static/yuneta-image.svg?raw=true" alt="Icon" width="200" /> <!-- Adjust the width as needed -->
</a>

[Yuneta Simplified](https://yuneta.io) is a development framework about messages and services, based on 
[Event-driven](https://en.wikipedia.org/wiki/Event-driven_programming), 
[Automata-based](https://en.wikipedia.org/wiki/Automata-based_programming) 
and [Object-oriented](https://en.wikipedia.org/wiki/Object-oriented_programming) 
programming.

Yuneta is based in functions, but it manages a system of virtual classes 
defined by programmatically and schematically.  

All his philosophy is based on that virtual classes (namely GClass or class G).

All architecture done by configuration, based in schema,
easy to see by human eye. 
An API has functions to change the configuration and the data in real time. 

For [Linux](https://en.wikipedia.org/wiki/Linux) and [RTOS/ESP32](https://www.espressif.com/en/products/sdks/esp-idf). 

Versions in C, Javascript and (TODO) Python.

For more details, see [doc.yuneta.io](https://doc.yuneta.io) 



[pypi-badge]: https://img.shields.io/pypi/v/yunetas


# Commands

```shell
yunetas clone-sdk [--main] [--url URL]
                              # the SDK repository into the sparse SDK of a package node
yunetas pull                  # git pull --ff-only --recurse-submodules: SDK + registered projects
yunetas menuconfig [--defaults]
                              # edit the .config of the SDK (kconfiglib's menus), from any directory
yunetas config show|set|defaults|diff
                              # the same with no menus, for scripts and nodes
yunetas init                  # create build dirs, compiler/build-type from .config
yunetas build [-j N]          # make -jN install: SDK + registered projects
yunetas clean                 # make clean:   SDK + registered projects
yunetas test [-j N] [--serial] [--clean]
                              # make -jN install (SDK + root build/), then ctest -jN
                              # (serially on an SDK older than 7.26.3); the log is
                              # build/<date>.j<N>.txt
yunetas package [-n|-y|-j N|--keep N]
                              # the .deb/.rpm of this machine's target: only at the tag,
                              # with a clean tree and the release .config; the SDK is
                              # built from scratch, then the builder of packages/ runs

# External projects (registry in ~/.yuneta/projects.json, machine-local)
yunetas clone-project <url>...      # clone into /yuneta/development/projects/<name>, then register
yunetas register-project <path>     # <path> must contain yunos/CMakeLists.txt
yunetas unregister-project <name>
yunetas list-projects
yunetas pull|init|build|clean <name>...  # only those projects (SDK skipped)
yunetas pull|init|build|clean --sdk-only # only the SDK

# Deploy targets (registry in ~/.yuneta/nodes.json, mode 600, no credential in it)
yunetas register-node <name> --url wss://<host>:1993 -I <issuer> -Z <client-id> -x <user>
yunetas register-node <name> --ssh yuneta@<host>   # tunnel to the node's loopback agent
yunetas unregister-node <name>
yunetas list-nodes

# Deploy (the agent tools ship inside this package, yunetas.agent_tools)
yunetas sync                  [-n|-a|...]          # binaries AND configs together (recommended)
yunetas sync-binaries         [-n|-a|--role R|...] # outputs/yunos vs the agent
yunetas sync-configs          [-n|-a|-r|...]       # auto-match batches/<host>/ to the agent's realm_ids
yunetas sync-configs --host <host> [...]          # or target one batches dir explicitly
yunetas sync-configs --batches-dir <dir> [...]    # configs from a dir of batches/<host>/, no project needed (not with -p)
yunetas upgrade-yunos [--no-snap|--snap-name N|-y|-n]  # find-new-yunos -> snapshot -> deactivate-snap
yunetas set-start-priorities  [-n|-a|--rule P=N]  # launch tier of each yuno, by role

# every deploy command takes --node <name> (and --tunnel) to act on a registered node

# SPAs (through the agent, SDK 7.34.48+; also take --node)
yunetas publish-gui <dist> --fqdn <vhost> [-n|-y|-x PATTERN|--hidden]  # dist/ -> /yuneta/gui/<vhost>
yunetas rollback-gui --fqdn <vhost> [-n|-y]     # put back the previous version
yunetas list-guis                               # the SPAs of the node

# This node
yunetas restart-agents [-n|-y|--without-spare]  # restart both agents (start the
                                # ones that do not run): the main one, then the
                                # spare once the main answers
yunetas list-stored-packages                    # the store of packages of the node
yunetas install-stored-package <name|path> [-n|-y]  # install one of the store, as root
yunetas node-marks show|set|reset [<mark>]      # the marks of this node
```

On a **runtime-only node** (installed from the `.deb`/`.rpm`: `outputs/`,
`outputs_ext/`, `tools/` and `.config`, but no framework sources and no
`YUNETA_VERSION`) there is no SDK to build, so `init`/`build`/`clean` with no
arguments process the registered projects only — naming them is optional.
`--sdk-only` is an error there.

The deploy commands exit with `1` when a push (or a restart they did) failed,
so a script can tell. `sync` reads it: it does not push the configs after a
failed binaries pass.

`sync` takes the configs from the registered projects. On a node with no
registered project it says that it pushes no configs, and it pushes only the
binaries (since 1.8.0). Up to 1.7.9 it exited with `1` and pushed nothing. To
push both there, give the directory of the configs:

```shell
yunetas sync                                  # no project: only the binaries
yunetas sync --batches-dir /path/to/ops-repo  # the binaries, then its configs
```

`sync-binaries --role <role>` (repeatable) pushes only those roles. Without
it, a change to one yuno can drag in every other binary that differs by a few
bytes, because the local SDK is newer than the node's. A role that the agent
does not have, or that has no local build, is an error (exit 2).


# The sources of a node installed from a package

The `.deb` and the `.rpm` make `/yuneta/development/yunetas` for their sparse
SDK (`outputs/`, `outputs_ext/`, `tools/`, `.config`). So `git clone` into it
fails: the directory is not empty. `yunetas clone-sdk` puts the repository of
the SDK into it:

```shell
yunetas clone-sdk             # the tag of the installed version
yunetas clone-sdk --main      # origin/main, for a node that follows the development
```

It runs `git init`, adds the remote (GitHub, or `--url`), fetches the tags,
runs `git checkout -f` of the tag (or `-B main origin/main`), and updates the
submodules. The command reads the tag in `outputs/include/yuneta_version.h`, so the
sources are the code that the node runs. `checkout -f` replaces the files that
git tracks, for example `tools/`. git does not track `outputs/`, `outputs_ext/`
and `.config`, so they stay. When the fetch or the checkout fails, the command
removes the `.git` that it made, so you can run it again. When only the update
of the submodules fails, the tree stays checked out: run
`git submodule update --init --recursive` again in the SDK.

The package gives that directory to the user `yuneta`, and git refuses a
directory of another user (*"detected dubious ownership"*). When you run the
command with your own user, it first adds the directory to `safe.directory` of
your git configuration (`git config --global`), and says so (1.8.2+). git then obeys
the `.git/config` of that directory when you use it, and `yuneta` can write that file.
If other people can log in as `yuneta`, run the command as `yuneta`.

After the checkout, the command lists the files of the package that the tag
does not have or that differ from it (`git status --short`). When the tag is
the version of the package, the list is empty. With a tag, HEAD is detached,
and `yunetas pull` refuses a detached HEAD. Run `git checkout main` before the
first `yunetas pull`.

A directory that is already a git checkout is skipped and left as it is
(`yunetas pull` updates it). A directory that holds files and is not the sparse
SDK of a package is refused. The command exits with `1` when it refuses or
fails. It builds nothing. It ends with what to run:

```text
Next, as the user that owns the SDK:
    cd /yuneta/development/yunetas
    ./install-dependencies.sh    # without sudo: it calls sudo for dnf or apt
    source yunetas-env.sh && ./set_compiler.sh
    (cd kernel/c/linux-ext-libs && ./extrae.sh && ./configure-libs.sh)
    yunetas init && yunetas build
    yunetas restart-agents
```

Keep the package installed: it holds the systemd units, `/etc/yuneta` and the
limits. From then on, the node builds from source, and the installer refuses a
package over it.

`yunetas clone-project` clones projects beside the SDK, in
`/yuneta/development/projects/<name>`, with their submodules, and registers
each one:

```shell
yunetas clone-project git@github.com:myorg/myapp.git
yunetas clone-project <url> --name myapp2 --projects-dir /srv/projects
```

A directory that is already a clone of that url is registered as it is. A
directory of another repository is refused. A repository without
`yunos/CMakeLists.txt` is cloned but not registered, because the CLI cannot
build it. `--name` takes one url only. git never asks for a password, so give
the node the credentials of a private repository first (an ssh key, or
`gh auth setup-git`).

The command ends with `yunetas init <names>` and `yunetas build <names>` for
the projects that it registered. It exits with `1` when a url was not cloned
or not registered. It still clones and registers the other urls.


# Update the sources

`yunetas pull` updates the SDK checkout and every registered project from its
upstream. Name projects to pull only those, or give `--sdk-only`:

```shell
yunetas pull                  # the SDK and every registered project
yunetas pull myproject        # only that project
yunetas pull --sdk-only       # only the SDK
```

In each repository it runs `git pull --ff-only --recurse-submodules`, then
`git submodule update --init --recursive`. The second step is the one that a
bare `git pull` leaves undone: the pointers of the submodules move, and their
trees stay on the old commits. A pull never merges and never uses hg.

It refuses a repository, and changes nothing in it, in these cases:

- A tracked file has changes, in the repository or in a submodule.
- HEAD is detached. A node where `build-package` ran is at a tag: run
  `git checkout main` first.
- The branch has no upstream.
- A submodule is ahead of the commit that the repository records. Its new
  commits have no pointer yet, and the update moves it back. A submodule
  that is behind is brought forward.

A directory that is not a git checkout is skipped. That is the case of the
sparse SDK of a node installed from the `.deb` or the `.rpm`. The command
exits with `1` when it refused or failed a repository.

`pull` builds nothing. At the end it says what to run, in this order:

1. `./extrae.sh && ./configure-libs.sh` in `kernel/c/linux-ext-libs`, when the
   installed external libraries are not those of `configure-libs.sh`.
2. `yunetas init`, when `YUNETA_VERSION` changed.
3. `yunetas build`, when the SDK changed. When only projects changed, it is
   `yunetas build <project>...`.

A pull can bring a new module: a directory of the SDK with a
`CMakeLists.txt` and no build directory yet, such as a new yuno in
`yunos/c/`. Since 1.7.2, `yunetas build`, `yunetas test` and `yunetas
package` configure such a module first, as `yunetas init` does, and then
build it. A cmake that fails stops the build. Up to 1.7.1 the build skipped
the module with a yellow line, and a package built after a pull left the
new yuno out.


# The .config of the SDK

`yunetas menuconfig` opens the menus of the `Kconfig` of the SDK on its
`.config`, from any directory. The menus are those of kconfiglib, which is a
dependency of the CLI since 1.3.0. Before, `menuconfig` was a separate
`pipx install kconfiglib`, and it had to run in the root of the SDK.

```shell
yunetas menuconfig            # the menus
yunetas menuconfig --defaults # every option at its default, as the release packages
```

`--defaults` writes what `alldefconfig` writes, and keeps the old file as
`.config.old`. It needs no terminal. When the `.config` changes, the command
names each option that changed and says to run `yunetas init`.

`init` gives cmake the compiler and the build type of the `.config`. So a
`.config` that changed after the last `init` leaves the build directories with
the old configuration. `init` keeps a copy of the `.config` it used, in
`kernel/c/gobj-c/build/yunetas-init.config`. `yunetas build` and `yunetas test`
compare the `.config` with that copy, and when they differ they name each
option and say to run `yunetas init`. The warning starts after the first
`init` with CLI 1.3.0 or newer.

`yunetas package` makes the release configuration in its own process with
kconfiglib. It no longer looks for the `alldefconfig` script in the PATH.

`yunetas config` (1.4.0+) does what the menus do, with no terminal:

```shell
yunetas config show [--all]                 # the options away from their default (--all: every one)
yunetas config set NAME=VALUE...            # through kconfiglib: dependencies and choices apply
yunetas config defaults [-o FILE]           # every option at its default, in .config or in FILE
yunetas config diff [--init]                # against the release configuration, or the last init
```

`set` writes nothing when one option is refused or does not take its value,
and names the reason. `diff` names each option that differs, and exits with
`0` when the files are the same, `1` when they differ, and `2` when it cannot
tell. The `build-package` job of agent22 uses it.


# A newer CLI

At the end of a command, the CLI says on stderr when a newer `yunetas` exists:

```
yunetas 1.2.1 is on PyPI (installed 1.2.0): pipx upgrade yunetas
```

It compares the installed version with two other versions:

- The version of the CLI in the SDK checkout
  (`utils/python/tui_yunetas`). It needs no network, and it is the first to
  change after a `yunetas pull`. When it is newer than the version on PyPI,
  the release is not out yet, and the notice says so.
- The last version on PyPI. The CLI asks PyPI at most once a day, with a
  timeout of 3 s for the whole question (the DNS too), and keeps the answer
  in `~/.yuneta/cli-version-check.json`. When it cannot write that file, it
  does not ask at the end of a command.

The CLI never upgrades itself. When PyPI does not answer, the notice says
nothing, so a node with no way to the internet gets no warning on every
command. `yunetas version` prints the installed version on stdout, as before.
Then it asks PyPI again and says on stderr what each place has, or why it
did not answer. Set `YUNETAS_NO_VERSION_CHECK=1` to turn the notice off.


# The agents of this node

`yunetas restart-agents` restarts `yuneta_agent` and `yuneta_agent22`, for any
reason (since 1.6.0):

```bash
yunetas restart-agents -n     # show the state of both agents and the plan
yunetas restart-agents        # ask, then restart
```

There are two usual reasons:

- A build from source installed new binaries in `/yuneta/agent`, while the old
  processes go on running the old binary. `yunetas build` ends with a warning
  when that is the case.
- You changed the configuration of an agent (`/yuneta/agent/yuneta_agent.json`,
  `yuneta_agent22.json`). An agent reads it only when it starts.

The command does these steps, in this order:

1. If the spare does not run, it starts the spare first. The spare is the way
   into a node whose main agent does not come up.
2. It restarts the main agent, or starts it if it does not run. Then it checks
   that the main agent runs the binary on disk and answers a command.
3. Only then does it restart the spare, unless step 1 started it. If step 2
   failed, the spare stays as it is.

If a build replaced the binary that runs, the command first keeps that binary
as `/yuneta/agent/backups/<agent>`, because after the restart it exists nowhere
else. There is one copy for each agent, and the next restart replaces it. A
development machine (`"Agent22.development_machine": true` in the json of
agent22) keeps no copy. An agent that runs the binary on disk gets no copy.

If the spare does not start, the command does not touch the main agent. With
no spare, a main agent that does not come up leaves the node with no agent at
all. Give `--without-spare` to restart the main agent alone. The command then still
exits 1, because the spare does not run.

An agent in its systemd unit is restarted with `sudo -n systemctl restart`. An
agent run by hand is restarted with `--stop` and its own command line again. An
agent that does not run is started with `sudo -n systemctl start`, or with
`--start` and `/yuneta/agent/<agent>.json` on a node with no unit.

Run the command as the user of the agents, or as your own user when both agents
run in their systemd units (1.8.2+). It then uses `sudo`, which asks for your
password on a terminal, and the agents run as their own user again. When `sudo`
lets the user of the agents restart the units, nothing asks for a password (1.8.3+).
Example of `/etc/sudoers.d/yuneta-agents`:

```text
yuneta ALL=(root) NOPASSWD: /usr/bin/systemctl restart yuneta_agent, \
    /usr/bin/systemctl restart yuneta_agent22, \
    /usr/bin/systemctl start yuneta_agent, \
    /usr/bin/systemctl start yuneta_agent22
```

An agent
that runs outside its unit is restarted only by its own user. A start with
`--start` is refused to root. In both cases the agent runs as the user that
starts it.

The command is never automatic. The release suite builds on a node in a
worktree of its own, and an automatic restart loads that build into the agents
of the node.

Up to 1.5.1 the command restarted only the agents that ran a replaced binary,
and said "Nothing to do" for the others. It also refused to start an agent
that did not run.


# The package of this machine

`yunetas package` makes the `.deb` or the `.rpm` of the machine on which it
runs. It runs only on a machine that builds the SDK from source:

```shell
yunetas package -n            # check the tree and show the plan
yunetas package               # ask, then build the SDK from scratch and make the package
```

It refuses to start, and builds nothing, in these cases:

- `HEAD` is not the tag of `YUNETA_VERSION`.
- `git status --porcelain` shows a change or an untracked file.
- `.config` is not the release configuration: each symbol at the value that
  `alldefconfig` gives it.
- The external libraries are not those of `configure-libs.sh`.
- The disk does not have about two times the size of the payload.

A version and release (`7.32.6-1`) does not identify a build: between two tags
the numbers do not change while the code does. The `.config` of the machine
goes into the package, and a development `.config` has
`CONFIG_DEBUG_TRACK_MEMORY` on. That is why the gates exist.

Then it does the same as `yunetas init --sdk-only` and `yunetas build
--sdk-only`, and runs the builder of `packages/` for the arch (`AMD64.sh`,
`RISCV64.sh`, `x86_64.sh`, ...). The package goes to
`packages/<deb|rpm>/dist/`, with its target in its name and its `.sha256`
beside it:

```text
yuneta-agent-7.32.6-1-amd64-debian-12.deb
yuneta-agent-7.32.6-1-amd64-debian-12.deb.sha256
```

The target is the `ID` and `VERSION_ID` of `/etc/os-release`. The packages of
the release workflow have the plain name (`yuneta-agent-7.32.6-1-amd64.deb`),
so the two kinds of package do not replace each other on a GitHub release.

When `dist/` already has a package of this version and release, the command
makes nothing, because two packages of one version and release have
different bytes. It removes the
staging tree of the builder, and it keeps the newest `--keep` packages of the
target in `dist/` (2 by default). A package with the builder's own name is
not removed.

Then it copies the package, with its `.sha256`, into the store of packages
of the node, `/yuneta/agent/packages` (since 1.7.0). A development machine
(`"Agent22.development_machine": true` in the json of agent22) gets no copy.

The build replaces `outputs/`, so the yunos of the registered projects are
not there after it. Build them again before you push them from this machine.
The agents are installed again too: `yunetas restart-agents` starts them.


# The store of packages of this node

Each node keeps the `yuneta-agent` packages that it can install in
`/yuneta/agent/packages` (since 1.7.0, with SDK 7.34.18+). A deploy center
uploads them there through agent22 (`upload-package`), and `yunetas package`
copies there the one that it makes. Run these commands on the node, as the
user that owns the agents:

```shell
yunetas list-stored-packages                                    # the store, newest first
yunetas install-stored-package yuneta-agent-7.34.18-1-amd64.deb  # install one of them
yunetas install-stored-package /tmp/yuneta-agent-7.34.18-1-amd64.deb   # store a file, then install it
```

`install-stored-package` writes the name and the sha256 of the package in
`/yuneta/agent/install-package/` and runs `sudo -n
/usr/libexec/yuneta/install-package start`. That program of the package
copies the package from the store, checks its sha256 and installs it in a
transient systemd unit. Its postinst restarts the main agent, and then
agent22. The command prints the unit: follow it with `sudo journalctl -u
<unit> -f`.

With a path, the command shows the version and the sha256 of the file and
asks first. It puts the file in the store only after a "yes". A "no" leaves
the store as it was (up to CLI 1.7.7 the file was already there, and the old
packages were gone).

When a package comes in, the store keeps it and the package of the version
installed, and removes the others: there is no downgrade. On a node that
builds from source the command refuses, as the preinst of the package does,
unless the node has the mark `allow-package-over-source`.


# The marks of this node

A mark changes what the packages, the agents and this CLI do on one node, and
you set it by hand (since 1.7.1):

```shell
yunetas node-marks show                                  # each mark, its state, where it lives
yunetas node-marks set allow-package-over-source         # asks first (-y asks nothing)
yunetas node-marks reset development-machine -n          # say what changes, change nothing
```

| Mark | Where it lives | What it changes |
|------|----------------|-----------------|
| `allow-package-over-source` | `/etc/yuneta/allow-package-over-source`, a file of root (written with `sudo -n`) | The package installs on a node that builds from source. Then rebuild everything, the external libraries first. |
| `development-machine` | `"Agent22.development_machine": true` in `/yuneta/agent/yuneta_agent22.json` | agent22 gives no packages, the agents keep no copy of an old agent, and `yunetas package` copies nothing into the store. agent22 reads it when it starts: run `yunetas restart-agents`. |


# Deploy flow

Two steps: **push the artifacts, then promote them.**

```shell
# 1. Push binaries AND configs in one go (so a binary bump never ships
#    without its matching config bump — the verify-by-default footgun:
#    a new fail-closed runtime against a stale no-CA config breaks OIDC).
yunetas sync                  # = sync-binaries + sync-configs

# 2. Promote the freshly installed releases to primary and restart.
yunetas upgrade-yunos         # find-new-yunos (confirm) -> snapshot -> deactivate-snap
```

`sync` installs a new version next to the old one and does not activate it.
`upgrade-yunos` is the promote step. It previews `find-new-yunos` first and
stops there when there is nothing new. Then it asks, and shoots a rollback
snapshot (`--no-snap` skips it). A snap of that name is not shot twice, and an
active snap is used again. Then it runs `create=1`, and `deactivate-snap`
triggers `restart_nodes()` on the agent. Preview the steps with `-n`.

With `--check-after N` (CLI 1.7.3, SDK 7.34.40), it then waits `N` seconds
and asks the agent whether the deploy went well (`check-yunos`, counting
from the start of the run). Each yuno that is not ok is printed with its
verdict (`not running`, `wrong release`, `not playing`, `restarted`), and
the exit code is 1:

```bash
yunetas upgrade-yunos -y --check-after 30
```

From SDK 7.44.0 the agent also knows how a yuno ended. A yuno that is
`not running` or `restarted` has a second line, with its end and its last
ERROR (CLI 1.8.1):

```text
   7 gate^one (example.com): not running, release - (expected 1.2.0-7.44.0), restarts 0
      exited with code 0. Its last error: TLS server without its TLS context: exiting
```

Look at `end_errors` of `check-yunos` for the errors before it. A yuno built with
an older SDK has no second line.

An agent of SDK 7.38.0 also says whether its restart goes on. The CLI (1.7.9)
waits for its end, 15 minutes at most, and then counts the `N` seconds.

From SDK 7.38.0 the agent refuses the promotion when a yuno that it has to
restart says that it is busy. It then restarts nothing, and the exit code is 1.
The new rows stay registered. Run the command again when the yuno ends its work.
To restart it now, and lose its work (CLI 1.7.9):

```bash
yunetas upgrade-yunos -y --ignore-busy
```

The exit code is 1 too when the CLI cannot make the check: `ycommand` got no
answer, or the agent refused the command. The CLI says so. Up to CLI 1.7.7
the exit code was 0 there. An older agent has no `check-yunos`: the CLI says that the check is not
available, and the exit code stays 0.

A row that the agent marks `already registered, pending promotion
(deactivate-snap): create-yuno ...` (a `create=1` of an earlier run that was
never promoted, SDK 7.25.5 and later) is counted apart. It needs no
`create=1`, only the promotion:

```text
1 new yuno row(s) would be created:
  create-yuno id=gate^one ...
1 yuno row(s) already registered, pending promotion:
  already registered, pending promotion (deactivate-snap): create-yuno id=gate^two ...
...
1 created, 1 already registered.
```

When every row is already registered, `create=1` is skipped and the command
goes on to `deactivate-snap`.

For a same-version hot-patch (no `APP_VERSION` bump) you do not need
`upgrade-yunos`: `sync-binaries` stops each rebuilt yuno, overwrites its
binary and starts it again (`--no-restart` to skip that).

A config is applied in one of two ways:

- **Same version, new content** (`UPDATE`): the yuno reads it at its next
  start. `sync-configs -r` restarts the yunos that use it.
- **New version** (`BUMP`): a yuno runs the config version of its own row,
  so a restart changes nothing. `upgrade-yunos` promotes it.


# Publish a SPA

`yunetas publish-gui` (CLI 1.7.4) publishes the `dist/` of a SPA to
`/yuneta/gui/<fqdn>/` of a node, through the command `upload-gui` of its
agent (SDK 7.34.48+). It needs no `rsync` and no SSH, so a sealed node takes
it too:

```shell
npm run build
yunetas publish-gui dist --fqdn app.example.com --node prod
yunetas publish-gui dist --fqdn app.example.com --exclude '*.map' --node prod
yunetas list-guis --node prod
yunetas rollback-gui --fqdn app.example.com --node prod
yunetas delete-gui --fqdn old.example.com --node prod
```

`publish-gui` does these steps:

1. It checks the fqdn (`a-z`, `0-9`, `.` and `-`, 200 bytes at most) and
   the directory. A symbolic link or a special file in the directory is
   refused here, before anything is sent, because the agent refuses it.
   A hidden file or directory is refused too (see below). What `--exclude`
   matches is left out first (CLI 1.7.5).
2. It makes a tar.gz of the directory in a private temporary directory, with
   its sha256. A bundle over 512 MiB is refused. Each part is a file there
   only while it is sent. The temporary directory is removed at the end.
3. It asks for confirmation. `-y` asks nothing, and `-n` makes the bundle
   and prints the agent commands, but sends nothing.
4. It sends the bundle in parts of 8 MiB (`--part-size` changes it, 1 to
   64), one `upload-gui` for each part.

When the last part arrives, the agent checks the sha256 of the whole file.
It unpacks the bundle beside the SPA and exchanges the two directories in
one step, so the web server never serves half a bundle. The agent keeps the
last 3 old versions. If a part fails, the command stops with exit code 1,
and the SPA in place does not change. Run the command again: it starts
from the first part. The last part is an exception. If the agent does not
answer it (a timeout, or a lost connection), the new SPA can be in place
already. The CLI says so. Look at its time with `yunetas list-guis` before
you publish it again.

A name that starts with a dot is refused after CLI 1.7.7, because the web
server can give a `.env` or a `.git/` to anybody. The directory
`.well-known` at the top of `dist/` is published, because its files are for
everybody. Leave a hidden entry out with `--exclude`, or publish it with
`--hidden`:

```shell
yunetas publish-gui dist --fqdn app.example.com --exclude .DS_Store --node prod
yunetas publish-gui dist --fqdn app.example.com --hidden --node prod
```

`--exclude <pattern>` leaves out each entry whose path, or last name, the
pattern of `fnmatch` matches. `--exclude '*.map'` leaves out the source maps
at any depth, and `--exclude assets/old` leaves out a directory with what it
holds. Give `--exclude` once for each pattern.

`rollback-gui` puts the previous version back. What was in place becomes the
newest previous version, so a second `rollback-gui` goes forward again.
`list-guis` gives each SPA of the node, the time of its last change, the
number of its previous versions, and an upload in progress. With an agent
of SDK 7.34.50 or newer, it also names the files of the web server that
serve each one, or says `not served by the web server`. An agent older
than 7.34.48 has none of these commands, and the CLI says so.

`delete-gui` (CLI 1.7.5, SDK 7.34.50+) deletes `/yuneta/gui/<fqdn>/`, its
previous versions and an upload in progress. There is no way back: to have
the SPA again, publish it again. It shows the SPA as `list-guis` sees it,
then asks (`-y` asks nothing, `-n` runs nothing). The agent refuses while a
vhost of the web server serves the directory. Delete the vhost first, with
`delete-webserver-conf` of the agent, or give `--force`.


# Remote nodes

Register the node once, then add `--node <name>` to any deploy command:

```shell
yunetas register-node prod --url wss://myhost:1993 \
    -I https://auth.example.com/realms/r -Z myhost -x me@example.com
export YUNETA_OAUTH_PASSW=...        # or YUNETA_OAUTH_JWT=<a token you have>
yunetas sync -n --node prod
yunetas upgrade-yunos --node prod
```

The registry stores where a node is and which identity you present, never a
credential. The CLI reads the password from `$YUNETA_OAUTH_PASSW` (and the secret of
a confidential client from `$YUNETA_OAUTH_CLIENT_SECRET`). The CLI never puts
them on a command line, where any local user reads them in `ps`: the agent
tools inherit them in the environment, and the CLI's own `ycommand` calls log
in once and carry the token. The token is not on a command line either
(1.1.2): each `ycommand` call gets it in its environment (`--jwt-env`), and a
`$YUNETA_OAUTH_JWT` you give is inherited by the tools. This needs a
`ycommand` that takes `--jwt-env` (the SDK after 7.33.0). With an older one
the token still goes as `-j <jwt>`, readable in `ps` while each call runs.

A token lives some minutes, and a command can take longer. After CLI 1.7.7
the CLI and the agent tools log in again before a call when the token has
less than 30 seconds left. If that login fails, they say so and go on with
the token that they have. They do not renew a `$YUNETA_OAUTH_JWT`, because
only its owner can.

The issuer must be an `https://` url, because the password goes to it. The
CLI refuses an `http://` url, also when the discovery document or a redirect
gives it. It takes `http://` only for an IdP on this machine (`localhost`,
`127.0.0.1`):

```shell
yunetas register-node lab --url wss://lab:1993 \
    -I http://localhost:8080/realms/test -Z lab -x me@example.com
```

A node whose agent listens only on its loopback (ws:// on 1991, the default)
can be reached over SSH instead, with no OAuth2:

```shell
yunetas register-node edge --ssh yuneta@myhost     # --agent-port N if not 1991
yunetas sync -n --node edge
yunetas sync --node prod --tunnel                  # a node with --url AND --ssh: force the tunnel
```

The target is `host` or `user@host`. One that starts with `-` or has a blank
is refused. **Use `--ssh` only on a machine that is yours alone.** The agent
takes whoever is on its loopback for the local user `yuneta`, and the tunnel
is `ssh -L 127.0.0.1:<port>:127.0.0.1:1991`: while a command runs, any local
account of your machine can connect to that port and command the node, and
one that binds the port before `ssh` does receives what the CLI sends. On a
shared workstation, register the node with `--url wss://...`.


# How to build this package

## Build and publish

`pdm` builds and publishes it. No permanent install is needed:

```shell
  # 1. Change the version in yunetas/__version__.py, write the CHANGELOG, commit
  # 2. From the source root folder:
  pipx run pdm build
  pipx run pdm publish --no-build --username __token__ --password <your-api-token>
```

PyPI never accepts a version number twice: check the built wheel before
the upload.

## Tests

The tests use `pytest` and need the packages of the CLI (typer, rich, kconfiglib).
`test_node_tunnel_real_ssh.py` starts an `sshd` of its own, and is skipped on a
machine that has none:

```shell
  python3 -m venv /tmp/venv-yunetas
  /tmp/venv-yunetas/bin/pip install typer rich kconfiglib pytest
  /tmp/venv-yunetas/bin/python -m pytest tests
```

## Install the package in editable mode using pip from the source root folder:

```shell
  pip install -e .
```

# **Changelog**

## 1.8.3 -- 31-Dec-2026
- **`yunetas restart-agents` does not ask for a password that nobody has.** On a
  node whose administrator limited the `sudo` of `yuneta` to the units of the agents,
  the command asked for the password of `yuneta`, which has none. Now it runs
  `sudo -n systemctl restart yuneta_agent` first, and asks only when `sudo`
  says that it needs the password.
- **`yunetas package` says with its exit code which half failed**: 3 when the SDK
  does not build, 4 when the script that makes the package fails, and 1 in any
  other failure, as before. `build-package-status` of `agent22` gives it to the
  deploy center (`failed_part`).
- When `yunetas restart-agents` cannot write the copy of the old agent, it says how
  to correct it: `sudo chmod g+ws /yuneta/agent/backups`.

## 1.8.2 -- 28-Dec-2026
- **`yunetas clone-sdk` works with your own user.** The package gives
  `/yuneta/development/yunetas` to the user `yuneta`, and git refused it to a
  developer of the group (*"detected dubious ownership"*). The command now adds
  the directory to `safe.directory` of your git configuration, and says so.
- **`yunetas restart-agents` restarts the agents of `yuneta` for your own
  user**, when they run in their systemd units. It refused them. It uses `sudo`,
  which asks for your password on a terminal. An agent that runs outside its
  unit is still restarted only by its own user.
- `yunetas restart-agents` does not count a process that ended as an agent. In
  a container with no init, the old agent stayed as a zombie and the restart
  was said to fail.
- `yunetas restart-agents` no longer says *"does not run after its start"* of an
  agent of `yuneta` that it started with your own user. It could not see that
  the agent ran.
- After a build, `yunetas build` says to use `restart-agents` when the agents
  run as another user.

## 1.8.1 -- 28-Dec-2026
- **`yunetas upgrade-yunos --check-after` says why a yuno does not run.** Under
  a yuno that is `not running` or `restarted`, it prints how it ended and its
  last ERROR. For example: *exited with code 0. Its last error: TLS server
  without its TLS context: exiting*. The agent and the yuno must have SDK
  7.44.0. With an older one nothing changes.

## 1.8.0 -- 27-Dec-2026
- **`yunetas sync` pushes the binaries on a node with no registered project.**
  It exited with 1 before it pushed them. It now says first that it pushes no
  configs, then it runs `sync-binaries`, and it exits with 0 when the push goes
  well. With `--batches-dir <dir>` it pushes both, as before.
- `yunetas sync --host <host>` with no registered project is still an error,
  because `--host` asks for configs. So is `sync-configs`.
- `yunetas sync-configs` with no registered project says how to give the
  configs (`--batches-dir`) on a node installed from the package too. It said
  that there was nothing to do.

## 1.7.9 -- 25-Dec-2026
- `yunetas upgrade-yunos --check-after N` waits until the agent ended the
  restart, and then counts its `N` seconds. An agent of SDK 7.38.0 says it
  (`restarting` of `check-yunos`). With an older agent nothing changes.
- `yunetas upgrade-yunos --ignore-busy` restarts also the yunos that say that
  they are busy. Without it, an agent of SDK 7.38.0 refuses the promotion, and
  the exit code is 1. An older agent does not know the parameter and refuses
  the command.

## 1.7.8 -- 22-Dec-2026
- **`yunetas upgrade-yunos --check-after` exits with 1 when it cannot make the
  check.** It exited with 0, as after a good check.
- **The login takes only an `https://` issuer, token endpoint and redirect.**
  It takes `http://` only for this machine. An `http://` issuer in
  `nodes.json` must change.
- **`yunetas publish-gui` refuses hidden files** (`.env`, `.git/`), but not the
  `.well-known/` at the top. `--exclude` leaves one out, and the new option
  `--hidden` publishes them.
- **`yunetas install-stored-package <path>` asks before it puts the file in the
  store.** A "no" had already removed the old packages of the store.
- **`yunetas sync-binaries` and `sync-configs` do not count "already exists" as
  a failure.** A sync made again exited with 1.
- A token near its end is renewed before the next call. A long `publish-gui` or
  `--check-after` failed when the token ended.
- `publish-gui` says that the new SPA can be in place when the agent does not
  answer the last part. It said that nothing changed.
- `publish-gui` makes the bundle about 3.5 times faster, for 1.2 % more bytes,
  and keeps one part at a time on disk.
- An answer of an agent that only contains the word ERROR is not a failure.
- `restart-agents` says why a restart cannot run, and the command to run by
  hand. It ended with a traceback.
- `build` and `test` warn about a changed `.config` after `yunetas package` too.
- The question to PyPI takes 3 s at most, with the DNS. When its file cannot be
  written, the end of a command does not ask.

## 1.7.7 -- 21-Dec-2026
- `yunetas install-stored-package` on a node that builds from source and has
  no `/usr/libexec/yuneta/install-package` names
  `packages/install-yuneta-root-programs.sh`, the one script of SDK 7.34.52
  that installs every program of root of such a node.
  `install-yuneta-package-installer.sh` of 1.7.6 (SDK 7.34.51) is gone.

## 1.7.6 -- 21-Dec-2026
- **`yunetas install-stored-package` names the script on a node that builds
  from source.** When `/usr/libexec/yuneta/install-package` is missing on
  such a node, it says to run `packages/install-yuneta-package-installer.sh`
  of the checkout as root (SDK 7.34.51+). Up to now it said to upgrade the
  package by hand, but the package of the setup of a source node brings no
  newer program.

## 1.7.5 -- 21-Dec-2026
- **`yunetas delete-gui --fqdn <vhost>` deletes a SPA of a node through
  its agent:** `/yuneta/gui/<fqdn>/`, its previous versions and an upload
  in progress. It shows the SPA first, as `list-guis` sees it, and asks.
  The agent refuses while a vhost of the web server serves the directory:
  delete the vhost first, or give `--force`. It needs an agent of SDK
  7.34.50 or newer, and an older agent is named.
- **`yunetas publish-gui --exclude <pattern>`** leaves out what the pattern
  matches, on the path or on the last name (`--exclude '*.map'`). It can be
  given more than once. Before, a SPA that kept its source maps out had to
  publish a copy of `dist/` without them.
- **`yunetas list-guis` names the files of the web server that serve each
  SPA**, or says `not served by the web server` (an agent of SDK 7.34.50 or
  newer). A directory of `/yuneta/gui/` that is not a SPA, such as an old
  directory of backups, shows up that way.

## 1.7.4 -- 21-Dec-2026
- **`yunetas publish-gui <dist> --fqdn <vhost>` publishes a SPA through the
  agent.** It replaces the `rsync` of `dist/` to the vhost, so a sealed node
  with no SSH takes a SPA too. It needs an agent of SDK 7.34.48 or newer
  (`upload-gui`).
    - It refuses a bad fqdn, a symbolic link or a special file in the
      directory, and a bundle over 512 MiB, before anything is sent.
    - It makes a tar.gz of the directory in a private temporary directory,
      with its sha256, and sends it in parts of 8 MiB (`--part-size`).
    - It asks first: `-y` asks nothing, `-n` sends nothing.
    - A part that fails stops it with exit code 1, and the SPA in place does
      not change.
- **`yunetas rollback-gui --fqdn <vhost>`** puts the previous version of a SPA
  back, and **`yunetas list-guis`** gives the SPAs of a node. All three take
  `--node`. An agent older than 7.34.48 has none of these commands, and the
  CLI says so.
- `yunetas --help` lists them in a group `SPAs`. `list-stored-packages`,
  `install-stored-package` and `node-marks` move from `Other` to
  `This node`.

## 1.7.3 -- 19-Dec-2026
- **`yunetas upgrade-yunos --check-after N` says whether the deploy went
  well.** After the promotion it waits `N` seconds and asks the agent
  `check-yunos` (SDK 7.34.40), counting from the start of the run. Each yuno
  that is not ok is printed with its verdict (`not running`, `wrong
  release`, `not playing`, `restarted`), and the exit code is 1. An agent
  older than 7.34.40 has no `check-yunos`: the CLI says that the check is not
  available, and the exit code stays 0. With `-n` it prints the check and
  runs nothing. The deploy center asks the same command, so there is one
  check and not two (proposal E of the closed system of the deploy center).
- **`yunetas node-marks` no longer says that agent22 shows the mark
  `development-machine` in its card.** Since SDK 7.34.39 the card of agent22
  does not say it: the deploy center keeps the kind of each node. The mark
  still makes agent22 refuse to give packages.

## 1.7.2 -- 16-Dec-2026
- **`yunetas build` configures a new module.** A module of the SDK with a
  `CMakeLists.txt` and no build directory came after the last
  `yunetas init`: a new yuno that a pull brought in. `build`, `test` and
  `package` now configure it first, as `init` does (the compiler and the
  build type of the `.config`), and then build it. A cmake that fails
  stops the build with an error. Up to 1.7.1 the build skipped the module
  with a yellow line. So the package that a deploy center built after a
  pull of SDK 7.34.32 left out the new yuno `program_runner`. `clean` and
  the projects do as before: a project with no build directory is still an
  error that asks for `yunetas init <project>`.

## 1.7.1 -- 12-Dec-2026
- **`yunetas node-marks show|set|reset`: the marks of this node.** A mark
  changes what the packages, the agents and this CLI do on one node, and it
  is set by hand. Up to 1.7.0 no command showed them, and an operator had to
  know where each one lives.
    - `show` gives each mark, whether it is set, where it lives and what it
      changes.
    - `set <mark>` and `reset <mark>` put it and take it away, after a
      question (`-y` asks nothing, `-n` changes nothing).
    - `allow-package-over-source` is the file
      `/etc/yuneta/allow-package-over-source`, of root, written and removed
      with `sudo -n`. With it the package installs on a node that builds from
      source.
    - `development-machine` is `"Agent22.development_machine": true` in the
      json of agent22, the key in any case. agent22 reads it when it
      starts: run `yunetas restart-agents` after a change.
- The refusal of `install-stored-package` on a node that builds from source,
  and the message of `package` on a development machine, name the mark.

## 1.7.0 -- 12-Dec-2026
- **The store of packages of the node.** `/yuneta/agent/packages` holds the
  `yuneta-agent` packages that the node can install: the ones that a deploy
  center uploads through agent22 (SDK 7.34.18+), and the one that `yunetas
  package` makes. Each one has its `.sha256` beside it. When a package comes
  in, the store keeps it and the package of the version installed, and
  removes the others.
- **`yunetas list-stored-packages`** lists the store, newest first, with the
  version of each package and the one installed.
- **`yunetas install-stored-package <name or path>`** installs a package of
  the store, as `install-stored-package` of agent22 does: it writes the name
  and the sha256 for `/usr/libexec/yuneta/install-package` and runs it with
  `sudo -n`. A path to a `.deb` or `.rpm` goes into the store first. On a
  node that builds from source it refuses, as the preinst of the package
  does, unless `/etc/yuneta/allow-package-over-source` is there. `-n` shows
  the package, and installs nothing.
- **`yunetas package` copies the package that it makes into the store**,
  with its `.sha256`. A development machine
  (`"Agent22.development_machine": true`) gets no copy.

## 1.6.2 -- 12-Dec-2026
- **`restart-agents` keeps one copy of an agent, in
  `/yuneta/agent/backups/`.** Up to 1.6.1 it kept the binary that ran as
  `/yuneta/agent/<agent>.bak-running-<date>`, beside the agents, one more at
  each restart. Now it keeps `/yuneta/agent/backups/<agent>`, and the next
  restart replaces it. A development machine
  (`"Agent22.development_machine": true` in the json of agent22) keeps no
  copy.

## 1.6.1 -- 12-Dec-2026
- **The help of `yunetas` lists the commands in panels with titles:** Build,
  Sources, Configuration of the SDK, Projects, Nodes, Deploy and About. Each
  command has a summary of one line. The full text stays in
  `yunetas <command> --help`. No command or option changed.
- The description of the CLI says what it does, and no longer calls it a TUI.

## 1.6.0 -- 11-Dec-2026
- **`yunetas restart-agents` restarts both agents, for any reason.** Up to
  1.5.1 it restarted only an agent that ran a binary that a build replaced, and
  said "Nothing to do" for the others. But the usual reason to restart an agent
  is a changed configuration, and the command did nothing then. Now it always
  restarts both agents, in the same order: the main agent, then the spare once
  the main agent answers. The running binary is kept as
  `<agent>.bak-running-<date>` only when a build replaced it.
- **`restart-agents` starts an agent that does not run.** A main agent that
  does not run is started, through `sudo -n systemctl start <unit>`, or with
  `--start` on a node with no unit. Up to 1.5.1 the command exited 1.
- **A spare that does not run is started first,** before the main agent goes
  down, so that the node keeps a way in. Up to 1.5.1 the command refused to
  restart the main agent until the operator started the spare.
  `--without-spare` now means: restart the main agent although the spare does
  not start. The command then exits 1, because the spare does not run.
- A start with `--start` is refused to root, and to a user that does not own
  the binary of the agent. The agent runs as the user that starts it.

## 1.5.1 -- 10-Dec-2026
- **`clone-sdk` no longer says `sudo ./install-dependencies.sh`** in its next
  steps. The script calls `sudo` itself for dnf or apt. Run with `sudo`, it
  installed pipx, the CLI and the docs linter for root, in `/root/.local`, and
  not for the user that builds.

## 1.5.0 -- 10-Dec-2026
- **`yunetas clone-sdk` puts the repository of the SDK into the sparse SDK of
  a package node.** The `.deb` and the `.rpm` make `/yuneta/development/yunetas`,
  so `git clone` into it fails. The command runs `git init`, the remote, `git
  fetch --tags`, `git checkout -f` of the tag of the installed version (read in
  `outputs/include/yuneta_version.h`), or of `origin/main` with `--main`, and
  updates the submodules. `outputs/`, `outputs_ext/` and `.config` stay. A
  failed fetch removes the `.git` that it made. It refuses a directory that is
  already a checkout, or that holds files and is not a sparse SDK. It builds
  nothing, and says what to run next.
- **`yunetas clone-project <url>...` clones projects beside the SDK**, in
  `/yuneta/development/projects/<name>` (`--projects-dir`, `--name`), with
  their submodules, and registers each one. A directory that is already a
  clone of that url is registered as it is. A directory of another repository
  is refused.
- `register-project` keeps its checks and messages. They are now one function
  that `clone-project` uses too.

## 1.4.0 -- 10-Dec-2026
- **`yunetas config`: the `.config` of the SDK with no menus**, for scripts
  and nodes.
    - `show [--all]` prints the options away from their default, with the
      default beside each one (`--all`: every option).
    - `set NAME=VALUE...` goes through kconfiglib, so the rules of the
      `Kconfig` apply (dependencies, choices). It writes nothing when one
      option is refused or does not take its value, and names the reason.
    - `defaults [-o FILE]` writes every option at its default, in the
      `.config` (the old one kept as `.config.old`) or in another file.
    - `diff [--init]` compares the `.config` with the release configuration,
      or with the one of the last `init`. It names each option that differs
      and exits with `0` (the same), `1` (different) or `2` (it cannot tell).

  The `build-package` job of agent22 (SDK after 7.34.10) uses `config diff`,
  and the release workflow uses `config defaults`. Neither needs the
  `alldefconfig` script of a separate kconfiglib any more.

## 1.3.0 -- 10-Dec-2026
- **`yunetas menuconfig` edits the `.config` of the SDK**, from any
  directory. kconfiglib is now a dependency of the CLI, and the menus are its
  `menuconfig`. Up to 1.2.0 it was a separate `pipx install kconfiglib`, run
  in the root of the SDK. `--defaults` writes every option at its default
  (what `alldefconfig` writes, the configuration of the release packages) and
  needs no terminal. When the `.config` changes, the command names each
  option that changed and says to run `yunetas init`.
- **`build` and `test` warn when the `.config` changed after the last
  `init`.** `init` gives cmake the compiler and the build type of the
  `.config`, and nothing said when a later edit left the build directories
  with the old ones. `init` now keeps a copy of the `.config` it used in
  `kernel/c/gobj-c/build/yunetas-init.config`, and `build` and `test` name
  each option that differs from it. The warning starts after the first
  `init` with this CLI.
- **`yunetas package` makes the release configuration in its own process**,
  with kconfiglib, byte for byte what `alldefconfig` writes. It no longer
  needs `alldefconfig` in the PATH. Its advice to use the release
  configuration is now `cp .config ~/yunetas.config.mine && yunetas
  menuconfig --defaults`.
- A missing `.config` says what makes it: `yunetas menuconfig`, or
  `yunetas menuconfig --defaults`.

## 1.2.0 -- 10-Dec-2026
- **`yunetas pull` updates the SDK checkout and the registered projects.** In
  each repository it runs `git pull --ff-only --recurse-submodules`, then
  `git submodule update --init --recursive`. Names and `--sdk-only` select
  the repositories as for `init`, `build` and `clean`. It refuses a
  repository, and changes nothing in it, when a tracked file has changes
  (also in a submodule), HEAD is detached, the branch has no upstream, or a
  submodule is ahead of its pointer. A submodule behind its pointer is
  brought forward, which a bare `git pull` does not do. A directory that is
  not a git checkout (the sparse SDK of a package node) is skipped. It builds
  nothing, and ends with what to run: `./extrae.sh && ./configure-libs.sh`
  when the external libraries are stale, `yunetas init` when
  `YUNETA_VERSION` changed, then `yunetas build`. It exits with `1` when it
  refused or failed a repository.
- **A notice of a newer CLI.** At the end of a command, one line on stderr
  says when the CLI of the SDK checkout or the last release on PyPI is newer
  than the installed one, and what to run (`pipx upgrade yunetas`). PyPI is
  asked at most once a day, with a timeout of 3 s, and the answer is kept in
  `~/.yuneta/cli-version-check.json`. When PyPI does not answer, the notice
  says nothing. `YUNETAS_NO_VERSION_CHECK=1` turns it off. `yunetas version`
  still prints only the version on stdout, then asks PyPI and says on stderr
  what each place has, or why PyPI did not answer.

## 1.1.2 -- 04-Dec-2026
- **Security: the OAuth2 token of a `--node` is no longer on the command
  line of `ycommand`.** The CLI and the agent tools log in once and give the
  access token to each `ycommand` call. It went as `-j <jwt>`, and every
  local user of the operator's machine reads the arguments of a process
  (`ps`, `/proc/<pid>/cmdline`): the token was there for each call of a
  `sync`, a token good for the node until it expires. Now, with a `ycommand`
  that takes `--jwt-env` (the SDK after 7.33.0), the token goes in the
  environment of the call, which only its owner reads, and the arguments
  only name the variable:

  ```
  ycommand -u wss://myhost:1993 --jwt-env YUNETA_YCOMMAND_JWT -c '*list-yunos'
  ```

  `ycommand` takes it out of its own environment at once. With an older
  `ycommand` (its `--help` is read once per run) the call is `-j <jwt>` as
  before: update the SDK of the machine the CLI runs on to close this.
  And a token given in `$YUNETA_OAUTH_JWT` is no longer forwarded to the
  agent tools as `-j <jwt>` on their own command line: they inherit the
  variable and take it when they have no `--jwt`, for a `wss://` url only.
  A node reached through an SSH tunnel (`ws://`) gets no token, as before:
  its agent trusts its loopback, and a token it does not accept would refuse
  the call. `--jwt <token>` still works, for a script that has no other way.
  `$YUNETA_YCOMMAND_JWT` is the CLI's own: it is not given to an agent it
  restarts, nor to a tool.

## 1.1.1 -- 04-Dec-2026
- **Security: the SSH tunnel to a node (`register-node --ssh`, `--tunnel`)
  checks its target and says its bind address.** Two changes, and no command
  or option changes:
    - The SSH target and the agent port are checked, at `register-node` and
      each time a `--node` opens its tunnel (the registry can be edited by
      hand). The target is `host` or `user@host`: one that starts with `-`,
      or has a blank or a control character, is refused with an error, and
      so is a port out of 1-65535. `ssh` also gets `--` before the target.
      Up to 1.1.0 a target such as `-oProxyCommand=...` was read by `ssh` as
      an option, and ran a command.
    - The forward names its bind address, so `GatewayPorts yes` in the
      operator's `ssh_config` cannot open the port to the network:

      ```
      ssh -N -o ConnectTimeout=20 -o ExitOnForwardFailure=yes \
          -L 127.0.0.1:41873:127.0.0.1:1991 -- yuneta@myhost
      ```

  **What stays open.** The agent takes a peer of its loopback for the local
  user `yuneta`, by its address alone, and the tunnel brings that loopback to
  a TCP port of the operator's machine. While a command runs:
    - any local account of that machine can connect to the port (it is in
      the `ssh` line of `ps`) and command the agent of the node as `yuneta`;
    - the port is picked and released before `ssh` binds it, so another
      local account can bind it first, and the CLI then sends it what was
      meant for the node (configs, binaries).

  On a workstation shared with other accounts, register the node with
  `--url wss://...` and log in with OAuth2 instead of `--ssh`. Tests:
  `test_node_tunnel_argv.py`.

## 1.1.0 -- 02-Dec-2026
- **`yunetas package`: its advice for the release configuration keeps the
  copy of `.config` out of the tree.** The advice was `cp .config
  .config.mine && alldefconfig`. That copy is an untracked file in the tree,
  so the next `yunetas package` refused: the tree was not clean. Now it says
  `cp .config ~/yunetas.config.mine && alldefconfig`.

## 1.0.9 -- 30-Nov-2026
- **New command `yunetas package`: the package of this machine.** It makes
  the `.deb` or the `.rpm` of the machine on which it runs, from the tag of
  `YUNETA_VERSION`. It runs only on a machine that builds the SDK from source.
  Before it builds anything, it makes sure that:
    - `HEAD` is the tag.
    - The tree is clean (`git status --porcelain`).
    - `.config` is the release configuration (`alldefconfig`).
    - The external libraries are those of `configure-libs.sh`.
    - The disk has room for the staging tree and the package.

  Then it builds the SDK from scratch (`init --sdk-only` and `build
  --sdk-only`), and runs the builder of `packages/` for the arch. The
  package goes to `packages/<deb|rpm>/dist/` with the `ID` and `VERSION_ID`
  of `os-release` in its name, and its `<package>.sha256` beside it. A
  second package of one version and release is never made, because two
  such packages have different bytes. The staging tree is removed, and the newest `--keep` packages
  of the target stay in `dist/` (2 by default).

  ```bash
  yunetas package -n      # the checks and the plan, nothing built
  yunetas package -y      # -> packages/deb/dist/yuneta-agent-7.32.6-1-amd64-debian-12.deb
  ```

## 1.0.8 -- 21-Nov-2026
- **`sync-configs` and `sync` refuse `--batches-dir` together with
  `--project`.** `--batches-dir` takes the configs instead of the registered
  projects. Up to 1.0.7 the CLI used the `--batches-dir` and ignored the
  `--project`, with no message. Now it says that the two options cannot go
  together, and exits 1.
- **A directory of configs reached two times is synced one time.** Up to 1.0.7
  a `--batches-dir` given two times (or the same directory given as the root
  of a repository and as its `batches/`, or reached by a symlink) was synced
  two times. The same holds for a project named two times with `-p`. The CLI
  says which name it skipped.

  ```bash
  yunetas sync-configs --batches-dir ~/ops --batches-dir ~/ops/batches -n   # synced one time
  yunetas sync-configs --batches-dir ~/ops -p myproject                     # refused
  ```

## 1.0.7 -- 18-Nov-2026
- **`sync-configs` and `sync` take `--batches-dir <dir>`: configs with no
  registered project.** They only looked in the `yunos/batches/` of the
  registered projects, and with none they stopped (*"No projects
  registered"*), while `sync-binaries` needs no project (it pushes the SDK's
  `outputs/yunos`). An operations repository that keeps `batches/<host>/` at
  its root is no project, so its configs could not be pushed with the CLI.
  `--batches-dir` (repeatable) names such a directory: the directory itself,
  or its `batches/` or `yunos/batches/`, so the root of the repository works.
  Its `<host>/` dirs are matched against the agent's realms as a project's
  are, and `--host` still picks one. Without it, the message of a machine
  with no project now names the option.

  ```bash
  yunetas sync-configs --batches-dir /path/to/ops-repo -n
  yunetas sync-configs --batches-dir /path/to/ops-repo --node prod
  ```

## 1.0.6 -- 30-Oct-2026
- **The tests use generic yuno names.** No code change.

## 1.0.5 -- 30-Oct-2026
- **Comments, docstrings and tests name nodes, yunos and applications by
  their role.** No code change.

## 1.0.4 -- 29-Oct-2026
- **`sync-binaries` warns of an old-form version other than `x.y.z.0`.** It
  accepted any `x.y.z.N`, as the agent's `install-binary` did up to SDK
  7.29.1: the fourth number lands where the SDK's major goes, so `1.9.1.8`
  compares NEWER than `1.9.1-7.27.11`. Only `x.y.z.0` (which compares older)
  passes now, as in the agent.

## 1.0.3 -- 27-Oct-2026
- **`upgrade-yunos` and `sync-binaries` no longer say "node-wide bounce".**
  Since SDK 7.28.11 the agent's `deactivate-snap` restarts only the yunos
  whose launch changed; the help of `upgrade-yunos`, its final line (*"new
  releases promoted, their yunos restarted"*) and the reminder of
  `sync-binaries` say so, and that an older agent still restarts every yuno.
  No change in what the commands do.
- **`LICENSE` and `CONTRIBUTING.md`.** `pyproject.toml` said MIT, but the
  repository had no license text: `LICENSE` is the MIT License (ArtGins
  2024-2026), and `pdm-backend` puts it in the sdist and the wheel.
  `CONTRIBUTING.md` says how to contribute and asks for the CLA of the
  Yuneta projects. No change to the CLI.

## 1.0.2 -- 24-Oct-2026
- **The table of `sync-binaries` stays in line with long versions.** Its
  columns had fixed widths, 12 for a version, and a project yuno's version
  carries its SDK since SDK 7.27.11 (`2.17.3-7.27.13`, 14 characters): every
  column after it moved. The role, version and size columns are now as wide
  as their longest value, the old widths as a floor.

## 1.0.1 -- 24-Oct-2026
- **`sync-binaries` warns of a binary version whose releases may not compare
  in order**: anything but `x.y.z` (a yuno of the SDK), `x.y.z-a.b.c` (a
  project yuno with its SDK) or the older `x.y.z.0`. The agent orders the
  releases of a yuno, `<version>-<config>`, as one list of numbers, and the
  count of the yuno's own numbers decides where the SDK's land: with two of
  them, `1.0-7.27.11` compared NEWER than `1.0.1-7.27.11`. The push goes on;
  the agent says the same since SDK 7.27.13.

## 1.0.0 -- 24-Oct-2026
- **The version takes one digit per segment**, rolling over like an
  odometer (x.y.9 -> x.(y+1).0, x.9.9 -> (x+1).0.0). 1.0.0 is the code of
  0.23.6 under the first number above it that keeps the rule. Nothing else
  changes.

## 0.23.6 -- 24-Oct-2026
- **`yuneta_version.h` and `yuneta_config.h` are written when their TEXT
  changes**, not when their source is newer. A `YUNETA_VERSION` put back
  with an older time (`cp -p`, a branch switch) left the header saying the
  old version until a `yunetas init`; a source touched with nothing changed
  rewrote it, and everything that includes it was rebuilt. The headers no
  longer carry the year either, which changed their text every January.
- **Versions are split at '-' as well as '.'** (`version_tuple()`, used by
  `sync-binaries` and `sync-configs`), as `version_cmp()` of the SDK does, and
  a missing segment counts as 0 (`7.11` == `7.11.0`). A yuno's version now
  carries the SDK it was built with after a '-' (`"1.9.1" "-" YUNETA_VERSION`
  -> `1.9.1-7.27.11`): split at '.' alone, `1-7` read as 1, so
  `1.9.1-8.0.0` would have been a DOWNGRADE of `1.9.1-7.27.11`.

## 0.23.5 -- 22-Oct-2026
- **A failed restart tells the old agent from the new one.** 0.23.4 said
  "still runs, on the binary it ran before" whenever any `yuneta_agent`
  process was alive. When the old processes are gone and only new ones run
  (a new binary that falls and its watcher relaunching it, or one slower
  than the wait), the old binary serves nothing and no agent answers; the
  command now compares the pids with those of before and says which.
- **A process whose command line is not UTF-8 no longer breaks the reading
  of the agents.** `restart-agents` and the stale-agent notice of a build
  raised `UnicodeDecodeError`; the argv is now decoded as the filesystem
  does (`os.fsdecode`), so it is kept byte for byte when an agent run by
  hand is started again with it.

## 0.23.4 -- 22-Oct-2026
- **`restart-agents --without-spare` no longer says "this node has NO agent
  now" while the main agent still runs.** A failed restart of the main agent
  was always read as an agent down. When `sudo -n systemctl restart` fails,
  or the agent still runs after `--stop`, it still serves on its old binary;
  the command now looks at the processes again and says that.

## 0.23.3 -- 22-Oct-2026
- **`restart-agents` refuses to restart the main agent when the spare does
  not run.** It restarted it anyway, so a main agent that did not come up
  left the node with no agent at all, against the two-agent rule; and the
  failure said that the spare "is the way into this node" while the spare
  was down. It now exits 1 and says so; `--without-spare` restarts the main
  agent alone, and a failure then says that the node has no agent.
- **An agent restarted outside its systemd unit no longer inherits the
  operator's credentials.** `YUNETA_OAUTH_PASSW`,
  `YUNETA_OAUTH_CLIENT_SECRET` and `YUNETA_OAUTH_JWT` went into the agent's
  environment and into that of every yuno it launched, where they stayed in
  `/proc/<pid>/environ` and in core dumps.
- **`sync-binaries --role R` is an error when R has no local build**
  (exit 2). It said "Everything is up to date" and exited 0, because the
  no-build row is hidden and no candidate was left.
- **`sync-binaries -n` prints the commands that make the new slots
  primary.** Its note ended at "To make them primary, after the push run:",
  with the commands only in the note of a real run.

## 0.23.2 -- 21-Oct-2026
- **A dry run's closing notes say what WOULD happen.** After `-n`,
  `sync-binaries` said *"REBUILD roles were kill-yuno'd, overwritten and
  restored"* and *"install-binary created NEW slot(s)"*, and `sync-configs`
  said *"Restarting affected yuno(s)"* and *"create-config stored a NEW
  version"*, for commands it had not run. They now read *"would be
  kill-yuno'd"*, *"would create"*, *"would be restarted"* and *"would
  store"*.

## 0.23.1 -- 21-Oct-2026
- **`-n` asks nothing** in `sync-binaries`, `sync-configs` and so in `yunetas
  sync`. A dry run listed the candidates and then asked "Apply [a]ll, [s]elect
  one by one, or [q]uit?". With stdin at EOF the question answered itself
  ("Cancelled - no changes made"), so it looked like a plain listing. But
  over ssh from a background job stdin is the open ssh channel, and the dry
  run waited for an answer: 34 minutes on two nodes, with the deploy steps
  after it never run. A dry run now shows the command of every candidate,
  marked "dry-run, not executed", and ends saying none was executed, as
  `set-start-priorities -n` already did.

## 0.23.0 -- 20-Oct-2026
- **New command `restart-agents`.** A build from source installs
  `yuneta_agent` and `yuneta_agent22` straight into `/yuneta/agent` while the
  old processes go on running, and nothing said so: a spare ran a fixed bug
  for five days on four nodes. The command restarts the agents of the node
  that run a replaced binary (`/proc/<pid>/exe` ends in " (deleted)"): it
  keeps the running binary as `<agent>.bak-running-<date>`, restarts the main
  agent and checks that it runs the binary on disk and answers a command,
  and only then restarts the spare. A failure leaves the spare alone: it is
  the way into a node whose main agent does not come up. An agent in its
  systemd unit is restarted with `sudo -n systemctl restart`, one run by
  hand with `--stop` and its own command line (moving it into its unit
  would start a second agent). It refuses agents of another user, root
  included. `-n` shows the plan.
- **`yunetas build` warns when an agent runs a binary it replaced**, and
  names `restart-agents`. The restart is never automatic: the release suite
  builds on a node in a worktree of its own, and an automatic restart would
  load that build into the node's agents.
- **`sync-binaries --role <role>`** (repeatable) pushes only those roles. A
  change to one yuno no longer drags in every binary that differs by a few
  bytes from the node's (the old way round was a directory with one file in
  `--yunos-dir`).
- **The three agent tools share one module** (`yunetas.agent_tools.common`):
  the OAuth2 login, the ycommand connection flags, the reading of ycommand's
  JSON, the version compare and the colours were copied, identical, into each
  of them. The CLI uses the same login.
- `sync-configs -r` waits 60 s for a yuno to stop before starting it again,
  as `sync-binaries` does since 0.20.2 (two gates of a central node took
  longer than 15 s to stop).
- `upgrade-yunos -n` ends with "dry-run: nothing was run" instead of claiming
  that the nodes were restarted.
- Removed: the fallback to the `/yuneta/development` layout and the one-time
  move of `$YUNETAS_BASE/.projects.json` (no node uses that layout since
  2026-07-22). A `YUNETAS_BASE` that is not a directory is said on stderr, and
  not during a shell completion.

## 0.22.0 -- 20-Oct-2026
- **The agent tools exit 1 when a push failed.** `sync-binaries`,
  `sync-configs` and `set-start-priorities` printed `Done: 0 ok, 1 failed`
  and exited 0, so `yunetas sync` pushed the configs after a failed binaries
  pass (the half-deploy it exists to prevent), `sync-binaries` printed its
  "now sync the configs" reminder, and no script could tell. A failed
  restart of a yuno the tool had stopped counts as a failure too: that yuno
  is down.
- **`sync-configs -r` restarts the yunos of an `UPDATE` only.** A yuno runs
  the config version of its own row (`name_version`), which only
  `find-new-yunos create=1` + `deactivate-snap` move. After a `BUMP`
  (`create-config` of a new version) the restart brought the yuno back on
  the old version. Now a `BUMP` is not restarted, and the tool says to run
  `yunetas upgrade-yunos`, as `sync-binaries` does after an `install-binary`.
  A config already installed but not primary gets the same hint.
- **No password or client secret on a command line.** With `--node`, the CLI
  turned `$YUNETA_OAUTH_PASSW` into `-X <password>` on the command line of
  the tool (for the whole run) and of each of its own `ycommand` calls, where
  any local user reads it in `ps`. The tools now take `-X` and
  `--client-secret` from `$YUNETA_OAUTH_PASSW` / `$YUNETA_OAUTH_CLIENT_SECRET`
  by default, and the CLI's own `ycommand` calls (`upgrade-yunos`, the realm
  match of `sync-configs`) log in once and carry the token: `upgrade-yunos`
  made about six password grants, each one a new session in the IdP.
- **`$YUNETA_OAUTH_CLIENT_SECRET` and `$YUNETA_OAUTH_JWT` work for the CLI's
  own `ycommand` calls.** The secret was passed to `ycommand` as
  `--client-secret`, an option it does not have (*"unrecognized option"*),
  so `upgrade-yunos --node` failed and the realm match of `sync-configs` fell
  back to the hostname. A jwt was passed next to the issuer and the user id,
  and `ycommand` runs its own password grant whenever it has those two, so
  the jwt was not used. With a jwt the call now carries the url, the jwt and
  the TLS flags only.
- **New command `set-start-priorities`** (with `--node` / `--tunnel`). The
  tool shipped in the package since 0.17.0 with no command to reach it,
  while the deprecated `tools/agent/set_start_priorities.py` told the
  operator to use this command.
- **`venv` removed.** `venv create` / `venv delete` only printed their
  argument.
- Tests: the exit codes of the three tools (against a fake `ycommand`), the
  restart rule of `sync-configs`, where the credentials of a node go, and
  the new command. The README says to run them with `pytest`, and documents
  `register-node` / `--node` and the build with `pipx run pdm`.

## 0.21.2 -- 05-Oct-2026
- **`yunetas test` runs ctest with `--output-on-failure`**, so the output of
  a failed test is kept in `build/<date>.j<N>.txt`. It was only in
  `Testing/Temporary/LastTest.log`, which the next ctest run truncates (a
  `--show-only` too, as the SDK's `check_test_databases.py` ran): the cloud
  verification lost why `test_yevent_timer_once1` failed that way.

## 0.21.1 -- 05-Oct-2026
- **`yunetas test` runs ctest in parallel from SDK 7.26.3 on, not 7.26.1.**
  7.26.2's suite failed in parallel on two nodes (the groups of
  `test_c_treedb_literal_wins` exhausted the per-user inotify instances,
  fixed in 7.26.3), so a 7.26.2 tree runs its tests one after another.
- **`yunetas build` takes `--jobs/-j`** too (default: the cores this
  process may run on), for the SDK and the registered projects. A full
  build was where `make` without `-j` cost most.
- **The ctest log says its job count**: `build/<date>.j<N>.txt`. The times
  of a run at `-j8` and of a serial one are not comparable, and the release
  trend reads them from these logs. `init` keeps the old and the new names.
- `-j 0` and `-j -3` are refused instead of becoming `-j1`; the default
  counts the cores of the process's affinity (a container's), not the
  host's; the SDK version is not read when ctest runs serially anyway.
- Unit tests of `test` and `build` (the commands they run) and of
  `sdk_version()`.

## 0.21.0 -- 04-Oct-2026
- **`yunetas test` compiles in parallel and no longer runs `make clean`.**
  Each run did `make install` in the root `build/`, then `make clean`, then a
  full rebuild, all without `-j`. On a 4-core machine with no change in the
  sources, that cost ~600 s before ctest started. The clean came from 0.5.1,
  when the tests linked the libraries by `-l` name. Since the SDK links them
  by full path (2026-06-11), a test relinks when an installed library that it
  links changes. Now `make -j<jobs>` runs in the module dirs and in `build/`
  (~200 s on that machine). `--clean` brings back the `make clean`.
- **`yunetas test` runs `ctest -j<jobs>` on an SDK that declares what its
  tests share** (7.26.1 and later: `RESOURCE_LOCK`, `FIXTURES_*`,
  `RUN_SERIAL`). On an older SDK it runs ctest serially and says why,
  because the timeranger2 iterators of that SDK fail in parallel. Options:
  `--jobs/-j N` (default: the number of cores) and `--serial`.
- **The error for an unresolved `YUNETAS_BASE` prints again.** `rich` read
  `[/yunetas]` in the message as a closing tag and raised `MarkupError`, so
  the user got a traceback instead of the message.

## 0.20.4 -- 03-Oct-2026
- **`yunetas build` says when two builds install a yuno of the same role.**
  The SDK and every registered project install their yunos into one
  `outputs/yunos`, so a role two of them build is overwritten by whichever
  builds last, and `sync-binaries` or `update-binary $$()` then ship that
  one -- it sent one project's `gate_meter` to another project's node for
  three hours.
  After the builds, the CLI reads each tree's `install_manifest.txt` and
  ends with a red WARNING per role installed by more than one of them
  (`role 'gate_meter' is installed in outputs/yunos by project_a AND
  project_b`). A warning, not a refusal: a machine that builds projects
  sharing roles on purpose keeps building.

## 0.20.3 -- 01-Oct-2026
- **An access_token that is not a string is refused with a clear error.**
  `sync-binaries`, `sync-configs` and `set-start-priorities` passed whatever
  the token endpoint answered to ycommand's argv, so an IdP that answered a
  number or an object made Python raise `TypeError`. They now stop with
  "token endpoint returned no access_token (or not a string)", exit code 2,
  as for a missing token. A token answer or an OIDC discovery document that
  is not a JSON object (a list, a string), and a discovery that fails, are
  refused the same way instead of raising `AttributeError` or a traceback.

## 0.20.2 -- 28-Sep-2026
- **`sync-binaries` uploads the file it compared.** The table was built from
  `--yunos-dir`, but `install-binary` / `update-binary` sent `$$(<role>)`,
  which ycommand resolves in `outputs/yunos`: on a node with two projects
  that both build a `gate_meter` (a client node, 2026-09-28), the row said
  `REBUILD 1.9.0.0` from the staged file and the upload was the other
  project's 1.6.1.0. The command now carries the file's path (and
  `--yunos-dir` is made absolute).
- The wait for a yuno to stop before a same-version `update-binary` goes from
  15 to 60 s: two gates on a central node were still stopping at 15 s
  and the copy hit text-file-busy.

## 0.20.1 -- 28-Sep-2026
- **`init` keeps the ctest logs.** `yunetas test` leaves one
  `build/<timestamp>.txt` per run, the history a release compares timings
  against, and `init` recreated `build/` with `rm -rf`: the clean rebuild a
  version bump requires wiped it (7.25.12 lost it on two machines). `init` now
  carries the `<timestamp>.txt` logs across; everything else in `build/` goes
  as before.

## 0.20.0 -- 28-Sep-2026
- **Secret overlays removed (BREAKING).** `list-secrets` and the
  `--secrets-dir` option of `sync-configs` are gone, and `sync` /
  `sync-configs --node` no longer read `~/.yuneta/secrets/<node>/`. A
  credential a yuno needs goes in its config file again, like any other
  value, and `sync-configs` pushes the file as it is.

  The overlays (0.16.0) kept an SMTP password out of a private repo as a
  `"__SECRET__"` placeholder, filled only by `sync-configs`. Every other way a
  config reaches an agent registers the file as written: on 2026-09-28 a
  node's reinstall script registered the placeholder itself, the emailsender
  logged in with the literal `__SECRET__`, and the provider banned the node's
  address. Keeping the value out of a private repo was not worth that.

  A config that still carries `"__SECRET__"` is now pushed with it: replace
  the placeholder with the value before the next push.

## 0.19.4 -- 25-Sep-2026
- **`upgrade-yunos` counts the rows that are already registered apart.**
  Since SDK 7.25.5 `find-new-yunos` keeps in its preview a row whose instance
  at the new release already exists (a `create=1` of an earlier run that was
  never promoted), marked `already registered, pending promotion
  (deactivate-snap): create-yuno ...`, and `create=1` does not run it. Step 4
  counted every row of the preview as created (*"Created 2 new yuno
  row(s)"* when one was created and one was already there). The preview now
  lists the two kinds apart, and step 4 prints `N created, M already
  registered`. When every row is already registered, `create=1` is skipped
  and the flow goes on to `deactivate-snap`, which is the step left to do.
- First tests of the CLI: `tests/test_upgrade_yunos.py` (`unittest`, with a
  fake agent).
- README: the order of the `upgrade-yunos` steps (the preview goes first
  since 0.19.2).

## 0.19.3 -- 19-Sep-2026
- **`sync-binaries` reads the build date in its new form.** Since SDK 7.23.x
  a binary reports its `date` as ISO 8601 UTC (`2026-09-18T16:13:49Z`). It
  used to be the raw C `__DATE__ " " __TIME__`, in the build host's local
  time and with no zone. `parse_build_date()` reads both. The date is only
  the fallback compare, used when the agent reports no file `time`. While
  old and new binaries coexist, the size decides.

## 0.19.2 -- 19-Sep-2026
- **`upgrade-yunos` no longer shoots a snap when there is nothing to
  upgrade.** The rollback snap was the FIRST step, before the
  `find-new-yunos` preview. So a run with no new yunos still shot
  `pre-upgrade-<date>` and then answered *"Nothing to do"*. That snap is not
  free: it tags every current record, and it clones every record another snap
  had tagged already. The preview now goes first, then the confirmation, and
  only then the snap. A "no" at the prompt also leaves no snap behind.

## 0.19.1 -- 01-Aug-2026
- **Every `ycommand` call carries the node's identity.** Four calls inside the
  CLI were built with the url alone — no OAuth2 flags, no TLS — while the
  deploy tools already forwarded both. Against a `wss://` node that never
  connects, so `sync-configs` could not read the realms of the agent
  (`*list-realms`) and fell back to a hostname guess that landed on the wrong
  project, and `upgrade-yunos` never returned.

  They now go through `ycmd_conn_flags()`, filled by `set_agent_flags()` at
  each of the four places where a node connection is resolved.

- **A hung `ycommand` can no longer take the terminal.** These calls inherited
  stdin, so a rejected handshake left `ycommand` alive and retrying while it
  read the operator's keystrokes: the session looked frozen and the typing
  went into an interactive prompt nobody asked for. All 17 subprocess calls of
  the CLI and of the three agent tools close stdin.

- Dropped the note of `upgrade-yunos` about not forwarding OAuth2 credentials.
  It does now.

## 0.19.0 -- 31-Jul-2026
- **A node can be reached over `wss://` with the agent's own certificate.**
  `register-node` takes `--ssl-trusted-certificate` and `--ssl-server-name`
  and stores them with the node, and the three agent tools (`sync-binaries`,
  `sync-configs`, `set-start-priorities`) forward them to every `ycommand`
  call.

  Without this, a node whose agent listens on 1993 could only be reached
  through an SSH tunnel. The agent serves one long-life certificate of its
  own on every node (`CN=yuneta_agent.yuneta.io`), so the name never matches
  the host dialed: the chain validates against the pinned PEM, and
  `--ssl-server-name` says which name to check it against. Nothing is
  weakened — the certificate is still verified.

  Needs ycommand 7.9.6 or later, which is where `--ssl-server-name` lives.

## 0.18.0 -- 20-Jul-2026
- **`yunetas --help` is now an extended help.** It printed the identical
  one-line-per-command summary that bare `yunetas` already shows, which made
  the flag pointless — you had just seen it. It now documents every command:
  its full description and every option, grouped by the job it belongs to
  (Build / Projects / Deploy targets / Deploy / Secrets / Misc).

  Bare `yunetas` keeps the compact listing, and `yunetas <command> --help`
  keeps click's own rendering; only the top-level flag changed.

  The listing is built from the commands actually registered, so one missing
  from the grouping map still appears under "Other" instead of silently
  vanishing from the help.

## 0.17.1 -- 20-Jul-2026
- **Fix the dependency declaration.** `typer[all]` was the old way to pull in
  rich/shellingham; typer stopped providing that extra (0.12 folded them into
  the base package), so every install printed
  `typer 0.27.0 does not provide the extra 'all'` and carried on. Now
  `typer>=0.12.0`, plus an explicit `rich` — `main.py` imports rich directly,
  and a dependency you import is yours to declare rather than inherit from
  another package's packaging choices.

## 0.17.0 -- 20-Jul-2026
The agent tools move INTO this package.

- **`sync_binaries.py`, `sync_configs.py` and `set_start_priorities.py` now
  ship here**, as `yunetas.agent_tools.*`, instead of being read from
  `$YUNETAS_BASE/tools/agent/` at run time.

  They were one tool released through two channels: the CLI on PyPI in
  seconds, the scripts inside the .deb/.rpm behind a full SDK release. The
  halves drifted. A live example: a node running CLI 0.14.0 against scripts
  from SDK 7.8.4 — `pipx install --upgrade yunetas` there would have handed
  `--secrets-dir` (CLI 0.16.0) to a script that had never heard of it, and the
  deploy would die with "unrecognized arguments" without anyone touching the
  SDK. That whole class of failure is gone: one version, one release.

  It also unblocks fixes. The empty-overlay rejection sat finished but
  undeliverable, waiting on an SDK release, because it lived in `tools/`.

- **Still launched as a subprocess**, not imported: the tools own their exit
  codes and install their own signal handlers (`sync_configs` wipes its
  plaintext workdir on SIGINT/SIGTERM), and importing them would put both
  under typer's control.

- `$YUNETAS_BASE/tools/agent/*.py` remain for a release or two as forwarding
  shims that print a deprecation notice, because operator runbooks reference
  those paths.

- Note the CLI still shells out to **`ycommand`**, a C binary from the SDK. So
  this does not yet make `pipx install yunetas` self-sufficient on a bare
  machine; it removes the version skew, not that dependency.

## 0.16.0 -- 19-Jul-2026
Secret overlays, so credentials stop living in project repos.

- **`--node` now passes `~/.yuneta/secrets/<node>/` to the config push.** A
  committed config declares a credential with the value `"__SECRET__"`; the
  value itself lives only on the deploy machine, in an overlay holding just
  the secret fields, deep-merged before the push. The *shape* of the config
  stays versioned in git, which is what makes it reconstructable; only the
  value is withheld.

  This exists because an SMTP password was committed in cleartext in a project
  repo. Note that adopting this does NOT fix that one: it is still in git
  history, and the only remedy there is rotating the credential.

- **`list-secrets`** shows which configs have an overlay and which FIELDS each
  supplies — never values — and flags any file whose mode is not 600.

- **There is deliberately no `set-secret`.** A command taking a credential as
  an argument writes it to your shell history and exposes it in the process
  table. Overlays are written with an editor.

- **Rotation bumps `__version__` in the committed config.** The overlay carries
  no version of its own, so a rotated value with an unchanged version would
  never be pushed. Bumping the config version is the existing batches
  convention anyway, and it leaves the *fact* of the rotation auditable in git
  while the value never touches it.

## 0.15.0 -- 19-Jul-2026
A node registry, so a remote deploy is `--node <name>`.

- **`register-node` / `list-nodes` / `unregister-node`**, backed by
  `~/.yuneta/nodes.json` (0600), mirroring the existing project registry.
  `--node/-N` on `sync`, `sync-binaries`, `sync-configs` and `upgrade-yunos`
  resolves the node's url and OAuth2 identity.

  This is the piece the central-deploy model was missing. Everything else
  already worked: the agent tools have accepted `-u wss://` with full OAuth2
  for a while. What did not exist was anywhere to *remember* it, so every
  deploy meant re-deriving the url, the issuer and the client from a config
  file somewhere and retyping four flags.

- **No credential is ever stored.** The registry holds where a node is and
  which identity we present — url, ssh target, issuer, client_id, user_id —
  and nothing you would mind reading out loud. Passwords, client secrets and
  JWTs come from `$YUNETA_OAUTH_PASSW`, `$YUNETA_OAUTH_CLIENT_SECRET` and
  `$YUNETA_OAUTH_JWT` at call time. A file whose whole purpose is to be listed
  is the wrong place for a secret.

- **Tunnel mode.** A node registered with `--ssh user@host` instead of `--url`
  is reached by forwarding a local port to its agent (1991 by default, which
  is bound to loopback and should stay that way). The tunnel is opened on a
  free port, used for the whole command, and torn down afterwards — including
  on failure, so a leaked `ssh -N` cannot keep a port open. With both `--url`
  and `--ssh` registered, the url wins unless `--tunnel` is given.

- **`sync` uses ONE connection for both pushes**, so binaries and configs can
  never end up aimed at different agents. Relatedly, `sync-configs` now runs
  its realm auto-match against the agent it is about to push to; it was
  querying the local one.

## 0.14.0 -- 19-Jul-2026
`init` no longer reports success when cmake failed.

- **`init` now fails when a cmake fails.** Its cmake loop caught
  `CalledProcessError`, printed it, and carried on: the closing recap still
  said `Project <name> initialized` and `init done`, and the exit code was
  still `0`. So a build that could not possibly work looked like a clean run,
  the real reason scrolled past above a recap that contradicted it, and the
  breakage only surfaced later as `make: *** No rule to make target 'install'`.
  `process_directories()` now returns the directories that failed; `init`
  reports `init FAILED`, lists them, and exits `1`.

  This surfaced with the SDK's new `libc_guard.cmake`, which refuses at
  configure time to link prebuilt archives against a different glibc. The
  guard fired correctly on the node and the CLI reported success anyway.

- **`build` exits `1`, not `255`.** Its failure path used the bare `exit()`,
  which is installed by `site` and is missing under `python -S`.

## 0.13.1 -- 18-Jul-2026
Quieter `init`/`build`/`clean` output.
- The whole setup block (`Setup completed successfully`, `YUNETAS_BASE`,
  `YUNETA_VERSION`, `.config`, include dir, `Generated 'yuneta_*.h'`) was both
  printed as it happened **and** replayed in the closing recap, so every command
  showed it twice. These informational lines now live only in the recap, which
  is where they are read; errors still print immediately.
- The `yuneta_config.h ... menuconfig` warning is no longer emitted on a
  runtime-only node: its `.config` comes from the `.deb`/`.rpm` and there is no
  Kconfig tree to re-run `menuconfig` against, so the advice was unactionable.
  Nodes with the framework sources keep it.

## 0.13.0 -- 18-Jul-2026
Make `init`/`build`/`clean` usable on runtime-only nodes.
- On a node installed from the `.deb`/`.rpm` (sparse SDK: `outputs/`,
  `outputs_ext/`, `tools/`, `.config`, but no framework sources and no
  `YUNETA_VERSION`), the bare `yunetas init` / `yunetas build` still selected
  the SDK: `build` skipped every missing SDK directory and then failed on the
  project's absent `yunos/build`, while `init` bailed out with *"refusing to
  reset outputs/"*. The only working form was naming the project explicitly.
- The SDK is now **never** selectable on such a node: with no project names the
  command narrows to the registered projects and says so, so bare
  `yunetas init` + `yunetas build` work exactly as on a development node.
- `--sdk-only` there is now a clear error (it asks for the one thing that node
  cannot do), and a runtime-only node with an empty project registry fails
  pointing at `register-project` instead of silently doing nothing.
- Development nodes (framework sources present) are unaffected.

## 0.12.2 -- 17-Jul-2026
Drop the per-invocation `Using YUNETAS_BASE at ...` banner.
- 0.12.1 moved it to stderr to unbreak completion, but it still printed on every
  single invocation. It is now not printed at import time at all — the base is
  still recapped by `final_messages` at the end of `init`/`build`/`clean`, which
  is the only place it was actually useful. Completion invocations now emit
  nothing but the candidates on either stream.
- **Shell completion without editing your dotfiles:** drop the script into the
  bash-completion user dir, which its dynamic loader picks up on demand — no
  `.bashrc` change (unlike `yunetas --install-completion`):
  `yunetas --show-completion > ~/.local/share/bash-completion/completions/yunetas`,
  then open a new shell.

## 0.12.1 -- 17-Jul-2026
Fix shell completion: keep the startup banner off stdout.
- The `Using YUNETAS_BASE at ...` line printed at import time went to **stdout**,
  which runs on every invocation — including the shell-completion one, whose
  `COMPREPLY` is captured from stdout. So the banner showed up as a bogus
  completion candidate and broke `yunetas <tab>`. It now prints to **stderr**
  (matching the error path just above it); stdout carries only the candidates.
- Get it: reinstall the CLI (`pipx install --force <tui_yunetas path>` or, once
  published, `pipx upgrade yunetas`), then `yunetas --install-completion` and
  restart the shell.

## 0.12.0 -- 08-Jul-2026
- Verify `linux-ext-libs` is up to date before build.

## 0.11.1 -- 15-Jun-2026
Make a resumed upgrade idempotent instead of aborting.
- When a prior update installed binaries and registered the new yuno rows but
  never promoted them (`deactivate-snap` missing), re-running the deploy hit the
  agent's idempotent "... already exists" answers. `sync-binaries` /
  `sync-configs` painted those as red `FAILED`, and `upgrade-yunos` aborted at
  `find-new-yunos create=1` — skipping the one step that mattered,
  `deactivate-snap` (the operator had to run it by hand).
- `sync-binaries` / `sync-configs`: an `install-binary` / `create-config` that
  comes back "... already exists" is now reported as `ALREADY PRESENT`
  (idempotent, yellow) and counts as ok, not a failure.
- `upgrade-yunos`: if `find-new-yunos create=1` fails only because the rows
  already exist, it no longer aborts — it falls through to `deactivate-snap`,
  which performs the promotion. The agent's comments are surfaced (no longer
  suppressed) so a mixed or genuine failure is still visible, and a
  non-idempotent error still fails closed.

## 0.11.0 -- 15-Jun-2026
Couple binary+config deploys, and don't stack snaps in `upgrade-yunos`.
- New `sync` command: pushes binaries AND configs in one step (`sync-binaries`
  then `sync-configs`) so a binary bump never ships without its matching config
  bump — the stale-config failure mode behind verify-by-default OIDC breakage
  (new fail-closed binary vs old no-CA config). Shared extra args are forwarded
  to both tools; use the individual commands for tool-specific flags. If the
  binaries push fails, configs are not synced (no half-deploy).
- `sync-binaries` now prints a one-line reminder to sync the matching configs
  after a successful (non-dry-run) push.
- `upgrade-yunos`: if a snap is already active, reuse it as the rollback point
  instead of shooting a new one (`active_snap_name` via `*snaps`). The by-name
  idempotency check is unchanged when no snap is active.
- Refactor: the `sync-configs` realm-match + push loop moved to a shared
  `push_configs()` helper, reused by both `sync-configs` and `sync`.

## 0.10.1 -- 14-Jun-2026
Quieter `upgrade-yunos` output.
- `run_ycommand` gained an `echo_output` flag; the two `find-new-yunos`
  steps now suppress ycommand's raw stdout. The preview is no longer printed
  twice (raw JSON + formatted list) and `create=1` no longer dumps the verbose
  created-node table — a one-line `Created N new yuno row(s).` summary replaces
  it. Command echo and error/stderr handling are unchanged.

## 0.10.0 -- 13-Jun-2026
Agent-aware deploy: realm auto-match and a one-shot upgrade flow.
- `sync-configs` without `--host` now matches each project's
  `yunos/batches/<host>/` directories against the realm_ids the local agent
  manages (`*list-realms`) and syncs every match — a node running several
  realms deploys all the relevant ones in one go (a batches dir is named after
  its realm_id, the deploy FQDN). `--host` still targets one dir explicitly;
  if the agent can't be reached it falls back to the legacy single-hostname
  guess. New `--url` / `-u` (used for the realm query and forwarded to the
  sync).
- New `upgrade-yunos`: promotes freshly installed binaries/configs to primary
  on the local agent. Optional rollback snapshot (idempotent by name, default
  `pre-upgrade-<YYYYMMDD>`, `--no-snap` to skip) -> `find-new-yunos` preview +
  confirm (`--yes` to skip the prompt) -> `find-new-yunos create=1` ->
  `deactivate-snap` (restart_nodes: SIGKILL + treedb reload, newest release
  wins). `--dry-run` prints the agent commands without running them.

## 0.9.1 -- 13-Jun-2026
Move the project registry out of the source tree:
- The registry now lives in `~/.yuneta/projects.json` (user runtime state),
  not `$YUNETAS_BASE/.projects.json`. It is independent of the checkout: which
  external projects to build alongside the SDK is daily-use state, it has
  nothing to do with the contents of any source tree.
- One-time soft migration: on first run, if the legacy
  `$YUNETAS_BASE/.projects.json` exists and the new file does not, it is moved
  across (a notice is printed). No manual step needed.

## 0.9.0 -- 12-Jun-2026
External projects integration and agent sync wrappers:
- New `register-project` / `unregister-project` / `list-projects`:
  registry in `$YUNETAS_BASE/.projects.json` (machine-local, gitignored).
- `init` / `build` / `clean` now also process each registered project's
  `yunos/` after the SDK. Select with positional project names
  (SDK skipped) or `--sdk-only`.
- New `sync-binaries` / `sync-configs`: wrappers over
  `tools/agent/sync_*.py`, forwarding arguments. `sync-configs` drives
  from each registered project's `yunos/batches/<host>/` (`--host`, with
  hostname auto-match).
- Runtime-only nodes (`.deb`/`.rpm` sparse SDK: no `YUNETA_VERSION`, headers
  shipped in `outputs/include`) are supported: `init <project>` /
  `build <project>` work there; a plain `init` refuses to reset the
  shipped `outputs/`.

## 0.8.0 -- 08-Apr-2026
include performance in build

## 0.7.0 -- 30-Mar-2026
remove musl

## v0.5.7 -- 27-Sep-2025
Get YUNETAS_BASE from:
    1) ENV, 2) /yuneta/development/yunetas, 3) /yuneta/development, else fail

## v0.5.6 -- 09-Sep-2025
Remove full outputs directory on init

## v0.5.5 -- 10-Ago-2025
Remove common directory

## 0.5.8 -- 21-Jan-2026
save the output test in a txt file. To have a history of tests.


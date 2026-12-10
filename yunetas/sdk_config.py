#
#   sdk_config.py
#
#   The .config of the SDK, through kconfiglib (a dependency of this package
#   since 1.3.0): the menus of `menuconfig`, the default configuration that
#   `alldefconfig` writes, and the copy of the .config that the last `init`
#   configured cmake with.
#
#   Nothing is reimplemented: the menus are kconfiglib's menuconfig, and the
#   defaults are what its alldefconfig writes. What this adds is the place:
#   the Kconfig and the .config of YUNETAS_BASE, from any directory. Before
#   1.3.0, `menuconfig` and `alldefconfig` were the separate scripts of
#   `pipx install kconfiglib`, run in the root of the SDK.
#
#   `init` configures cmake with the compiler and the build type of the
#   .config, so a .config changed after it needs a new `init`. `init` keeps a
#   copy of the .config it used in the build directory of gobj-c (rebuilt by
#   every `init`, so the copy lives as long as that cmake configuration), and
#   `build` and `test` compare the .config with it.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import contextlib
import os
import tempfile

INIT_COPY = os.path.join("kernel", "c", "gobj-c", "build", "yunetas-init.config")


class KconfigUnavailable(Exception):
    """kconfiglib cannot be imported, or the Kconfig cannot be read."""


@contextlib.contextmanager
def in_sdk(yunetas_base, config_path):
    """
    Run kconfiglib as its scripts run in the root of the SDK: `source` lines
    relative to it ($srctree), the .config in KCONFIG_CONFIG, and the current
    directory there (menuconfig writes its minimal "defconfig" in it).
    """
    old_cwd = os.getcwd()
    old_env = {k: os.environ.get(k) for k in ("srctree", "KCONFIG_CONFIG")}
    os.environ["srctree"] = yunetas_base
    os.environ["KCONFIG_CONFIG"] = config_path
    os.chdir(yunetas_base)
    try:
        yield
    finally:
        os.chdir(old_cwd)
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def load_kconfig(yunetas_base):
    """The Kconfig of the SDK, parsed (call inside in_sdk())."""
    try:
        import kconfiglib
    except ImportError as e:
        raise KconfigUnavailable(
            f"kconfiglib is not installed with this CLI ({e}): pipx reinstall yunetas"
        )
    try:
        return kconfiglib.Kconfig(os.path.join(yunetas_base, "Kconfig"))
    except (OSError, kconfiglib.KconfigError) as e:
        raise KconfigUnavailable(f"cannot read {yunetas_base}/Kconfig: {e}")


def default_config_text(yunetas_base):
    """
    The .config of the release workflow: what alldefconfig writes, every
    symbol at its default. Raises KconfigUnavailable.
    """
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "release.config")
        with in_sdk(yunetas_base, path):
            kconf = load_kconfig(yunetas_base)
            kconf.load_allconfig("alldef.config")
            kconf.write_config(path)
        with open(path, encoding="utf-8") as f:
            return f.read()


def write_default_config(yunetas_base):
    """
    Write the default configuration in the .config of the SDK (the old one
    is kept as .config.old). Answers kconfiglib's message. Raises
    KconfigUnavailable.
    """
    config_path = os.path.join(yunetas_base, ".config")
    with in_sdk(yunetas_base, config_path):
        kconf = load_kconfig(yunetas_base)
        kconf.load_allconfig("alldef.config")
        return kconf.write_config(config_path)


def run_menuconfig(yunetas_base):
    """The menus of kconfiglib on the .config of the SDK. Raises KconfigUnavailable."""
    config_path = os.path.join(yunetas_base, ".config")
    with in_sdk(yunetas_base, config_path):
        kconf = load_kconfig(yunetas_base)
        try:
            import menuconfig as kconfiglib_menuconfig
        except ImportError as e:
            raise KconfigUnavailable(
                f"kconfiglib's menuconfig is not installed with this CLI ({e}): "
                f"pipx reinstall yunetas"
            )
        kconfiglib_menuconfig.menuconfig(kconf)


def write_default_config_to(yunetas_base, path):
    """
    Write the default configuration in `path` (a file of the caller, not the
    .config). Raises KconfigUnavailable, OSError.
    """
    text = default_config_text(yunetas_base)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def symbol_name(name):
    """The name of a symbol in the Kconfig: CONFIG_X and X are both X."""
    if name.startswith("CONFIG_"):
        return name[len("CONFIG_"):]
    return name


def set_options(yunetas_base, assignments):
    """
    Set options of the .config through kconfiglib, which applies the rules of
    the Kconfig (dependencies, choices, types). `assignments` is a list of
    (name, value). Answers (changes, errors): the .config is written only
    when there is no error, and then changes is [(CONFIG_NAME, old, new)].
    Raises KconfigUnavailable.
    """
    config_path = os.path.join(yunetas_base, ".config")
    errors = []
    with in_sdk(yunetas_base, config_path):
        kconf = load_kconfig(yunetas_base)
        import kconfiglib
        if os.path.exists(config_path):
            kconf.load_config(config_path)
        before = {sym.name: sym.str_value for sym in kconf.unique_defined_syms}
        wanted = []
        for name, value in assignments:
            sym = kconf.syms.get(symbol_name(name))
            if sym is None or not sym.nodes:
                errors.append(f"CONFIG_{symbol_name(name)}: no such option in the Kconfig")
                continue
            if sym.orig_type in (kconfiglib.BOOL, kconfiglib.TRISTATE) and value not in ("y", "n", "m"):
                errors.append(f"CONFIG_{sym.name}: '{value}' is not y, n or m")
                continue
            if not sym.set_value(value):
                errors.append(f"CONFIG_{sym.name}: '{value}' is not a value it takes")
                continue
            wanted.append((sym, value))
        for sym, value in wanted:
            if sym.str_value != value:
                why = ""
                if sym.choice is not None:
                    why = ": it is one of a choice, set the one you want to y"
                elif sym.direct_dep is not kconf.y:
                    why = f": it depends on {kconfiglib.expr_str(sym.direct_dep)}"
                errors.append(f"CONFIG_{sym.name} stays {sym.str_value}, not {value}{why}")
        if errors:
            return [], errors
        changes = [
            (f"CONFIG_{sym.name}", before.get(sym.name, ""), sym.str_value)
            for sym in kconf.unique_defined_syms
            if sym.config_string and before.get(sym.name) != sym.str_value
        ]
        kconf.write_config(config_path)
    return changes, []


def read_text(path):
    """The text of a file, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def keep_init_copy(yunetas_base):
    """
    Keep the .config that `init` used, beside the cmake configuration of
    gobj-c. Answers None, or why it could not.
    """
    text = read_text(os.path.join(yunetas_base, ".config"))
    if text is None:
        return f"cannot read {yunetas_base}/.config"
    path = os.path.join(yunetas_base, INIT_COPY)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        return f"cannot write {path}: {e.strerror}"
    return None


def init_copy_text(yunetas_base):
    """The .config of the last `init`, or None (no init since 1.3.0)."""
    return read_text(os.path.join(yunetas_base, INIT_COPY))

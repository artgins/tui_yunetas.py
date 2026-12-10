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

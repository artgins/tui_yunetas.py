#
#   test_sdk_config.py
#
#   The .config of the SDK through kconfiglib, a dependency of the CLI since
#   1.3.0: the defaults that alldefconfig writes, made in the process and from
#   any directory; `yunetas menuconfig` (its menus are faked: they need a
#   terminal) and `--defaults`; the copy of the .config that `init` keeps,
#   and the warning of `build` when the .config changed after it.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import os
import sys
import types

import pytest
from typer.testing import CliRunner

import yunetas.main as m
import yunetas.sdk_config as sc

runner = CliRunner()

KCONFIG = '''\
mainmenu "Test SDK"

choice
    prompt "Compiler"
    default USE_COMPILER_GCC
config USE_COMPILER_GCC
    bool "gcc"
config USE_COMPILER_CLANG
    bool "clang"
endchoice

config DEBUG_TRACK_MEMORY
    bool "Track memory"
    default n

source "modules/Kconfig"
'''

MODULES_KCONFIG = '''\
config MODULE_MQTT
    bool "MQTT"
    default y
'''


@pytest.fixture
def sdk(tmp_path, monkeypatch):
    """A tree with a Kconfig that sources another one, as the SDK's does."""
    base = tmp_path / "yunetas"
    (base / "modules").mkdir(parents=True)
    (base / "Kconfig").write_text(KCONFIG)
    (base / "modules" / "Kconfig").write_text(MODULES_KCONFIG)
    (base / "YUNETA_VERSION").write_text("YUNETA_VERSION=7.99.0\n")
    (base / "kernel" / "c" / "gobj-c" / "build").mkdir(parents=True)
    monkeypatch.setattr(m, "YUNETAS_BASE", str(base))
    monkeypatch.setattr(m, "final_messages", [])
    monkeypatch.delenv("srctree", raising=False)
    monkeypatch.delenv("KCONFIG_CONFIG", raising=False)
    return base


def test_the_defaults_from_another_directory(sdk, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    text = sc.default_config_text(str(sdk))
    values = m.parse_kconfig(text)
    assert values["CONFIG_USE_COMPILER_GCC"] == "y"
    assert values["CONFIG_DEBUG_TRACK_MEMORY"] == "n"
    assert values["CONFIG_MODULE_MQTT"] == "y"
    assert os.getcwd() == str(elsewhere)
    assert "srctree" not in os.environ and "KCONFIG_CONFIG" not in os.environ
    assert list(elsewhere.iterdir()) == []


def test_the_release_configuration_of_package_is_made_in_the_process(sdk):
    assert m.parse_kconfig(m.release_config_text())["CONFIG_MODULE_MQTT"] == "y"


def test_the_release_configuration_says_why_it_failed(sdk, capsys):
    (sdk / "Kconfig").unlink()
    assert m.release_config_text() is None
    assert "Cannot make the release configuration" in capsys.readouterr().out


def test_defaults_write_the_config_and_keep_the_old_one(sdk):
    (sdk / ".config").write_text("CONFIG_USE_COMPILER_CLANG=y\nCONFIG_DEBUG_TRACK_MEMORY=y\n")
    result = runner.invoke(m.app, ["menuconfig", "--defaults"])
    assert result.exit_code == 0, result.output
    values = m.parse_kconfig((sdk / ".config").read_text())
    assert values["CONFIG_USE_COMPILER_GCC"] == "y"
    assert values["CONFIG_DEBUG_TRACK_MEMORY"] == "n"
    assert "CONFIG_DEBUG_TRACK_MEMORY=y" in (sdk / ".config.old").read_text()
    assert "CONFIG_DEBUG_TRACK_MEMORY: n (was y)" in result.output
    assert "run 'yunetas init'" in result.output


def test_defaults_on_a_default_config_change_nothing(sdk):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    result = runner.invoke(m.app, ["menuconfig", "--defaults"])
    assert result.exit_code == 0, result.output
    assert "did not change" in result.output


def fake_menuconfig(monkeypatch, action):
    """Put a fake `menuconfig` module in place of kconfiglib's: `action(kconf)`."""
    module = types.ModuleType("menuconfig")
    module.menuconfig = action
    monkeypatch.setitem(sys.modules, "menuconfig", module)


def test_the_menus_run_in_the_sdk_on_its_config(sdk, tmp_path, monkeypatch):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    seen = {}

    def menus(kconf):
        seen["cwd"] = os.getcwd()
        seen["srctree"] = os.environ.get("srctree")
        seen["config"] = os.environ.get("KCONFIG_CONFIG")
        kconf.load_config(os.environ["KCONFIG_CONFIG"])
        kconf.syms["DEBUG_TRACK_MEMORY"].set_value("y")
        kconf.write_config(os.environ["KCONFIG_CONFIG"])

    fake_menuconfig(monkeypatch, menus)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    result = runner.invoke(m.app, ["menuconfig"])
    assert result.exit_code == 0, result.output
    assert seen == {"cwd": str(sdk), "srctree": str(sdk), "config": str(sdk / ".config")}
    assert os.getcwd() == str(elsewhere)
    assert "CONFIG_DEBUG_TRACK_MEMORY: y (was n)" in result.output
    assert "run 'yunetas init'" in result.output


def test_the_menus_without_a_terminal_say_so(sdk, monkeypatch):
    import curses

    def menus(kconf):
        raise curses.error("setupterm: could not find terminal")

    fake_menuconfig(monkeypatch, menus)
    result = runner.invoke(m.app, ["menuconfig"])
    assert result.exit_code == 1
    assert "need a terminal" in result.output
    assert "--defaults" in result.output


def test_a_runtime_only_node_has_no_kconfig_to_edit(sdk):
    (sdk / "YUNETA_VERSION").unlink()
    result = runner.invoke(m.app, ["menuconfig"])
    assert result.exit_code == 1
    assert "runtime-only SDK" in result.output


#
#   The .config of the last init
#
def test_no_warning_without_a_copy_of_an_init(sdk):
    (sdk / ".config").write_text("CONFIG_DEBUG_TRACK_MEMORY=y\n")
    assert m.config_changed_since_init() == []


def test_no_warning_when_the_config_is_the_one_of_the_init(sdk):
    (sdk / ".config").write_text("CONFIG_DEBUG_TRACK_MEMORY=y\n")
    assert sc.keep_init_copy(str(sdk)) is None
    assert m.config_changed_since_init() == []


def test_the_warning_names_what_changed(sdk):
    (sdk / ".config").write_text("CONFIG_USE_COMPILER_GCC=y\n")
    assert sc.keep_init_copy(str(sdk)) is None
    (sdk / ".config").write_text("CONFIG_USE_COMPILER_CLANG=y\n")
    text = "\n".join(m.config_changed_since_init())
    assert "changed after the last init" in text
    assert "CONFIG_USE_COMPILER_CLANG: y now, n at the init" in text
    assert "CONFIG_USE_COMPILER_GCC: n now, y at the init" in text
    assert "yunetas init" in text


def test_no_copy_when_the_build_directory_is_missing(sdk):
    (sdk / ".config").write_text("CONFIG_DEBUG_TRACK_MEMORY=y\n")
    (sdk / "kernel" / "c" / "gobj-c" / "build").rmdir()
    assert "cannot write" in sc.keep_init_copy(str(sdk))


#
#   yunetas config
#
def test_show_names_the_options_away_from_their_default(sdk):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    result = runner.invoke(m.app, ["config", "show"])
    assert result.exit_code == 0, result.output
    assert "Every option is at its default" in result.output
    text = (sdk / ".config").read_text().replace(
        "# CONFIG_DEBUG_TRACK_MEMORY is not set", "CONFIG_DEBUG_TRACK_MEMORY=y"
    )
    (sdk / ".config").write_text(text)
    result = runner.invoke(m.app, ["config", "show"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "CONFIG_DEBUG_TRACK_MEMORY=y    (default n)"


def test_show_all_lists_every_option(sdk):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    result = runner.invoke(m.app, ["config", "show", "--all"])
    assert result.exit_code == 0, result.output
    assert "CONFIG_MODULE_MQTT=y" in result.output
    assert "CONFIG_USE_COMPILER_GCC=y" in result.output


def test_set_applies_the_rules_of_the_kconfig(sdk):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    result = runner.invoke(m.app, ["config", "set", "CONFIG_USE_COMPILER_CLANG=y", "DEBUG_TRACK_MEMORY=y"])
    assert result.exit_code == 0, result.output
    values = m.parse_kconfig((sdk / ".config").read_text())
    assert values["CONFIG_USE_COMPILER_CLANG"] == "y"
    assert values["CONFIG_USE_COMPILER_GCC"] == "n"
    assert values["CONFIG_DEBUG_TRACK_MEMORY"] == "y"
    assert "CONFIG_USE_COMPILER_GCC: n (was y)" in result.output
    assert "run 'yunetas init'" in result.output
    assert (sdk / ".config.old").exists()


def test_set_writes_nothing_when_one_option_is_refused(sdk):
    default = sc.default_config_text(str(sdk))
    (sdk / ".config").write_text(default)
    result = runner.invoke(m.app, ["config", "set", "DEBUG_TRACK_MEMORY=y", "NO_SUCH_OPTION=y"])
    assert result.exit_code == 1
    assert "CONFIG_NO_SUCH_OPTION: no such option" in result.output
    assert "Nothing was written" in result.output
    assert (sdk / ".config").read_text() == default


def test_set_says_why_an_option_keeps_its_value(sdk):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    result = runner.invoke(m.app, ["config", "set", "USE_COMPILER_GCC=n"])
    assert result.exit_code == 1
    assert "CONFIG_USE_COMPILER_GCC stays y, not n: it is one of a choice" in result.output


def test_set_refuses_a_value_that_is_not_y_or_n(sdk):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    result = runner.invoke(m.app, ["config", "set", "DEBUG_TRACK_MEMORY=yes"])
    assert result.exit_code == 1
    assert "is not y, n or m" in result.output


def test_set_needs_name_equals_value(sdk):
    result = runner.invoke(m.app, ["config", "set", "DEBUG_TRACK_MEMORY"])
    assert result.exit_code == 2
    assert "is not NAME=VALUE" in result.output


def test_defaults_to_a_file_leave_the_config_alone(sdk, tmp_path):
    (sdk / ".config").write_text("CONFIG_DEBUG_TRACK_MEMORY=y\n")
    out = tmp_path / "release.config"
    result = runner.invoke(m.app, ["config", "defaults", "--output", str(out)])
    assert result.exit_code == 0, result.output
    assert m.parse_kconfig(out.read_text())["CONFIG_DEBUG_TRACK_MEMORY"] == "n"
    assert (sdk / ".config").read_text() == "CONFIG_DEBUG_TRACK_MEMORY=y\n"


def test_defaults_write_the_config(sdk):
    (sdk / ".config").write_text("CONFIG_DEBUG_TRACK_MEMORY=y\n")
    result = runner.invoke(m.app, ["config", "defaults"])
    assert result.exit_code == 0, result.output
    assert m.parse_kconfig((sdk / ".config").read_text())["CONFIG_DEBUG_TRACK_MEMORY"] == "n"
    assert "CONFIG_DEBUG_TRACK_MEMORY: n (was y)" in result.output


def test_diff_answers_0_for_the_release_configuration(sdk):
    (sdk / ".config").write_text(sc.default_config_text(str(sdk)))
    result = runner.invoke(m.app, ["config", "diff"])
    assert result.exit_code == 0, result.output
    assert "is the one of the release" in result.output


def test_diff_answers_1_and_names_each_option(sdk):
    text = sc.default_config_text(str(sdk)).replace(
        "# CONFIG_DEBUG_TRACK_MEMORY is not set", "CONFIG_DEBUG_TRACK_MEMORY=y"
    )
    (sdk / ".config").write_text(text)
    result = runner.invoke(m.app, ["config", "diff"])
    assert result.exit_code == 1
    assert result.output.strip() == "CONFIG_DEBUG_TRACK_MEMORY: y here, n in the release"


def test_diff_answers_2_when_it_cannot_tell(sdk):
    result = runner.invoke(m.app, ["config", "diff"])
    assert result.exit_code == 2
    assert "cannot read" in result.output


def test_diff_against_the_init(sdk):
    (sdk / ".config").write_text("CONFIG_USE_COMPILER_GCC=y\n")
    result = runner.invoke(m.app, ["config", "diff", "--init"])
    assert result.exit_code == 2
    assert sc.keep_init_copy(str(sdk)) is None
    result = runner.invoke(m.app, ["config", "diff", "--init"])
    assert result.exit_code == 0, result.output
    (sdk / ".config").write_text("CONFIG_USE_COMPILER_CLANG=y\n")
    result = runner.invoke(m.app, ["config", "diff", "--init"])
    assert result.exit_code == 1
    assert "CONFIG_USE_COMPILER_CLANG: y here, n at the last init" in result.output


def test_config_refuses_a_runtime_only_node(sdk):
    (sdk / "YUNETA_VERSION").unlink()
    for args in (["config", "show"], ["config", "set", "A=y"], ["config", "defaults"], ["config", "diff"]):
        result = runner.invoke(m.app, args)
        assert result.exit_code == 2, args
        assert "runtime-only SDK" in result.output

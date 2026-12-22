#
#   test_error_answers.py
#
#   What the CLI and the agent tools take as a failure of a ycommand call: an
#   exit code that is not 0, or an error answer ("ERROR <result>: ..." at the
#   start of a line). The word ERROR in the data or in a comment is no
#   failure. An "already exists" is no failure of the tools that push: a run
#   that is made again finds what the first one stored.
#
#   Copyright (c) 2026, ArtGins.
#   All Rights Reserved.
#
import pytest

import yunetas.main as m
from yunetas.agent_tools import common, set_start_priorities, sync_binaries, sync_configs

ERROR = "\033[41m\033[1;37mERROR -1: yuneta_agent^x: Yuno not found\033[0m"
DATA = '[{"id": "1", "comment": "last ERROR: none"}]\nyuneta_agent^x: 1 yuno, no ERROR'


@pytest.mark.parametrize("out, expected", [
    (ERROR, True),
    ("ERROR -1: yuneta_agent^x: Yuno not found", True),
    ("ERROR: Yuno already exists", True),
    ("some line\nERROR 5: x", True),
    ("\n\n" + ERROR, True),
    (DATA, False),
    ("yuneta_agent^x: 3 lines with ERROR -1: in the log", False),
    ("ERRORS: 3", False),
    ("", False),
    (None, False),
])
def test_is_error_answer(out, expected):
    assert common.is_error_answer(out) is expected


@pytest.fixture
def ycommand(tmp_path):
    """make(out, rc) -> the path of a ycommand that prints `out` and exits with `rc`."""
    def make(out, rc=0):
        text = tmp_path / "answer"
        text.write_text(out + "\n")
        path = tmp_path / "ycommand"
        path.write_text("#!/bin/sh\ncat '%s'\nexit %d\n" % (text, rc))
        path.chmod(0o755)
        return str(path)
    return make


def calls(path):
    """The same call through the CLI and through each tool: its `ok`."""
    return {
        "cli": m.run_ycommand(path, None, "x")[0],
        "binaries": sync_binaries.run_ycmd(path, None, None, "x", False)[0],
        "configs": sync_configs.run_ycmd(path, None, None, "x", False)[0],
        "config": sync_configs.run_one(path, None, None, "create-config", "a", "/dev/null", False),
        "priorities": set_start_priorities.set_start_priority(path, None, None, "1", 5, False),
    }


def test_the_word_error_in_an_answer_is_no_failure(ycommand):
    assert set(calls(ycommand(DATA)).values()) == {True}


def test_an_error_answer_is_a_failure(ycommand):
    assert set(calls(ycommand(ERROR, 255)).values()) == {False}
    # an old ycommand exited with 0
    assert set(calls(ycommand(ERROR, 0)).values()) == {False}


def test_an_exit_code_is_a_failure(ycommand):
    assert set(calls(ycommand(DATA, 1)).values()) == {False}


def test_already_exists_is_no_failure_of_a_push_made_again(ycommand):
    """ycommand exits with the result of the agent, -1, for it too."""
    got = calls(ycommand("ERROR -1: yuneta_agent^x: Binary already exists: role gate, version 1.0.0", 255))
    assert got["binaries"] and got["configs"] and got["config"]
    assert not got["cli"] and not got["priorities"]

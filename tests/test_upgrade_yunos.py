#
#   Tests of `yunetas upgrade-yunos`
#
#   The agent is not reached: run_ycommand() is replaced by a fake that
#   answers each ycommand line with a canned output and records what was
#   asked. Run with pytest, from a Python that has the CLI's packages
#   (typer, rich):
#
#       python -m pytest tests
#
import json
import unittest

from typer.testing import CliRunner

from yunetas import main


#
#   A fake agent
#
CREATE = "create-yuno id=gate^one realm_id=r yuno_role=gate yuno_name=one role_version=1.2.0 name_version=1"
REGISTERED = ("already registered, pending promotion (deactivate-snap): "
              "create-yuno id=gate^two realm_id=r yuno_role=gate yuno_name=two role_version=1.2.0 name_version=1")


class FakeAgent:
    def __init__(self, preview, create_out="[]", create_ok=True):
        self.preview = preview
        self.create_out = create_out
        self.create_ok = create_ok
        self.asked = []

    def run_ycommand(self, ycommand, url, cmd_str, dry_run=False, timeout=300, echo_output=True):
        self.asked.append(cmd_str)
        if cmd_str == "find-new-yunos":
            return True, json.dumps(self.preview)
        if cmd_str == "find-new-yunos create=1":
            return self.create_ok, self.create_out
        return True, ""


class UpgradeYunosTest(unittest.TestCase):
    def setUp(self):
        self.saved = {
            name: getattr(main, name)
            for name in ("run_ycommand", "ycommand_path", "active_snap_name", "snap_exists")
        }
        main.ycommand_path = lambda: "/usr/bin/true"
        main.active_snap_name = lambda ycommand, url: None
        main.snap_exists = lambda ycommand, url, name: False

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(main, name, value)

    def run_upgrade(self, agent):
        main.run_ycommand = agent.run_ycommand
        return CliRunner().invoke(main.app, ["upgrade-yunos", "-y", "--no-snap"])

    def test_split_preview(self):
        to_create, registered = main.split_find_new_yunos_preview([CREATE, REGISTERED])
        self.assertEqual(to_create, [CREATE])
        self.assertEqual(registered, [REGISTERED])

    def test_counts_created_and_registered_apart(self):
        agent = FakeAgent([CREATE, REGISTERED])
        result = self.run_upgrade(agent)
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("1 new yuno row(s) would be created", result.output)
        self.assertIn("1 yuno row(s) already registered, pending promotion", result.output)
        self.assertIn("1 created, 1 already registered", result.output)
        self.assertNotIn("Created 2", result.output)
        self.assertEqual(
            agent.asked,
            ["find-new-yunos", "find-new-yunos create=1", "deactivate-snap"]
        )

    def test_only_registered_rows_go_on_to_promote(self):
        agent = FakeAgent([REGISTERED])
        result = self.run_upgrade(agent)
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("0 created, 1 already registered", result.output)
        self.assertEqual(agent.asked, ["find-new-yunos", "deactivate-snap"])

    def test_ignore_busy_goes_to_the_agent(self):
        agent = FakeAgent([REGISTERED])
        main.run_ycommand = agent.run_ycommand
        result = CliRunner().invoke(main.app, ["upgrade-yunos", "-y", "--no-snap", "--ignore-busy"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(agent.asked, ["find-new-yunos", "deactivate-snap ignore_busy=1"])

    def test_refused_promotion_is_an_error(self):
        agent = FakeAgent([REGISTERED])

        def refuses(ycommand, url, cmd_str, dry_run=False, timeout=300, echo_output=True):
            ok, out = agent.run_ycommand(ycommand, url, cmd_str)
            return (False, "") if cmd_str == "deactivate-snap" else (ok, out)

        main.run_ycommand = refuses
        result = CliRunner().invoke(main.app, ["upgrade-yunos", "-y", "--no-snap"])
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertNotIn("upgrade-yunos done", result.output)

    def test_empty_preview_does_nothing(self):
        agent = FakeAgent([])
        result = self.run_upgrade(agent)
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Nothing to do", result.output)
        self.assertEqual(agent.asked, ["find-new-yunos"])

    def test_old_agent_already_exists_still_promotes(self):
        agent = FakeAgent([CREATE], create_out="ERROR: Yuno already exists", create_ok=False)
        result = self.run_upgrade(agent)
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("already registered by a prior run", result.output)
        self.assertEqual(agent.asked[-1], "deactivate-snap")

    def test_create_failure_aborts_before_restart(self):
        agent = FakeAgent([CREATE], create_out="ERROR: binary not found", create_ok=False)
        result = self.run_upgrade(agent)
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertNotIn("deactivate-snap", agent.asked)


    def test_dry_run_does_not_claim_a_restart(self):
        agent = FakeAgent([CREATE])
        main.run_ycommand = agent.run_ycommand
        result = CliRunner().invoke(main.app, ["upgrade-yunos", "-y", "--no-snap", "-n"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("dry-run: nothing was run", result.output)
        self.assertNotIn("nodes restarted", result.output)


class CheckAfterTest(unittest.TestCase):
    """--check-after: wait, then check-yunos since the start of the run"""

    def setUp(self):
        self.saved = {
            name: getattr(main, name)
            for name in ("run_ycommand", "ycommand_path", "active_snap_name", "snap_exists", "ask_check_yunos")
        }
        main.ycommand_path = lambda: "/usr/bin/true"
        main.active_snap_name = lambda ycommand, url: None
        main.snap_exists = lambda ycommand, url, name: False
        self.asked_since = []

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(main, name, value)

    def run_with(self, answer, extra=(), before=()):
        """before: the answers that the agent gives first, one per question"""
        answers = list(before)
        def ask(ycommand, url, since, quiet=False):
            self.asked_since.append(since)
            return answers.pop(0) if answers else answer
        main.ask_check_yunos = ask
        main.run_ycommand = FakeAgent([CREATE]).run_ycommand
        return CliRunner().invoke(main.app, ["upgrade-yunos", "-y", "--no-snap", "--check-after", "0", *extra])

    @staticmethod
    def answer(rows):
        counts = {}
        for row in rows:
            counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
        return json.dumps({
            "all_ok": all(row["verdict"] == "ok" for row in rows),
            "checked": len(rows), "counts": counts, "yunos": rows,
        })

    def test_all_ok(self):
        rows = [{"id": "1", "yuno_role": "gate", "yuno_name": "one", "realm_id": "r", "verdict": "ok"}]
        result = self.run_with(self.answer(rows))
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("all ok", result.output)
        self.assertEqual(len(self.asked_since), 2)  # does the restart go on, and the check
        self.assertNotIn("Waiting for the end of the restart", result.output)

    def test_the_restart_goes_on(self):
        """Not checked until the agent says that the restart ended"""
        rows = [{"id": "1", "yuno_role": "gate", "yuno_name": "one", "realm_id": "r", "verdict": "not running"}]
        going_on = json.dumps({**json.loads(self.answer(rows)), "restarting": True})
        rows = [{**rows[0], "verdict": "ok"}]
        ended = json.dumps({**json.loads(self.answer(rows)), "restarting": False})
        result = self.run_with(ended, before=[going_on, going_on])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.output.count("Waiting for the end of the restart"), 1)
        self.assertIn("all ok", result.output)
        self.assertEqual(len(self.asked_since), 4)

    def test_a_restart_that_does_not_end_is_checked_as_it_is(self):
        rows = [{"id": "1", "yuno_role": "gate", "yuno_name": "one", "realm_id": "r", "verdict": "not running"}]
        going_on = json.dumps({**json.loads(self.answer(rows)), "restarting": True})
        saved, main.RESTART_WAIT_MAX = main.RESTART_WAIT_MAX, 0
        try:
            result = self.run_with(going_on)
        finally:
            main.RESTART_WAIT_MAX = saved
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn("The restart did not end", result.output)
        self.assertIn("NOT all ok", result.output)

    def test_a_yuno_restarted_fails(self):
        rows = [
            {"id": "1", "yuno_role": "gate", "yuno_name": "one", "realm_id": "r", "verdict": "ok"},
            {"id": "2", "yuno_role": "gate", "yuno_name": "two", "realm_id": "r", "verdict": "restarted",
             "running_release": "1.2.0-1", "expected_release": "1.2.0-1", "restarts": 2},
        ]
        result = self.run_with(self.answer(rows))
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn("restarted", result.output)
        self.assertIn("NOT all ok", result.output)

    def ended(self, **fields):
        """What is said of a yuno that is not ok, in one line"""
        row = {"id": "1", "yuno_role": "gate", "yuno_name": "one", "realm_id": "r",
               "running_release": "1.2.0-1", "expected_release": "1.2.0-1", "restarts": 0, **fields}
        result = self.run_with(self.answer([row]))
        self.assertEqual(result.exit_code, 1, result.output)
        return " ".join(result.output.split())

    def test_says_how_the_yuno_ended(self):
        said = self.ended(verdict="not running", end="exited", end_exit_code=0, end_signal=0,
                          end_relaunch=False, end_last_error="No [red] certificate: exiting")
        self.assertIn("restarts 0 exited with code 0. Its last error: No [red] certificate: exiting", said)

        said = self.ended(verdict="not running", end="exited", end_exit_code=-1, end_signal=0,
                          end_relaunch=True, end_last_error="")
        self.assertIn("exited with code -1, its watcher launches it again check-yunos:", said)

        said = self.ended(verdict="restarted", end="killed", end_exit_code=0, end_signal=11,
                          end_relaunch=True, end_last_error="The last one")
        self.assertIn("killed by signal 11 (SIGSEGV). Its last error: The last one", said)

        said = self.ended(verdict="restarted", end="killed", end_exit_code=0, end_signal=999,
                          end_relaunch=True, end_last_error="")
        self.assertIn("killed by signal 999 check-yunos:", said)

        said = self.ended(verdict="not running", end="not launched", end_exit_code=3, end_signal=0,
                          end_relaunch=False, end_last_error="It ended before its start")
        self.assertIn("not launched. Its last error: It ended before its start", said)

    def test_no_end_is_not_said(self):
        plain = self.ended(verdict="not running")                       # an agent before 7.44.0
        self.assertIn("restarts 0 check-yunos:", plain)
        said = self.ended(verdict="not running", end="", end_exit_code=0, end_signal=0,
                          end_relaunch=False, end_last_error="")        # not known
        self.assertIn("restarts 0 check-yunos:", said)
        said = self.ended(verdict="wrong release", end="killed", end_exit_code=0, end_signal=11,
                          end_relaunch=True, end_last_error="An old one")
        self.assertNotIn("killed", said)

    def test_old_agent_says_not_available(self):
        result = self.run_with("ERROR -1: C_AGENT^agent: command not available: 'check-yunos'.")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("has no check-yunos", result.output)

    def test_a_check_that_could_not_be_made_fails(self):
        for answer in (
            None,                                                               # ycommand did not run
            "",                                                                 # no answer
            "ERROR -1: yuneta_agent^x: No permission to execute 'check-yunos'",
            '{"all_ok": true}',                                                 # not the data of check-yunos
        ):
            result = self.run_with(answer)
            self.assertEqual(result.exit_code, 1, f"{answer!r}: {result.output}")
            self.assertIn("The check could not be made", result.output)
            self.assertNotIn("all ok", result.output)

    def test_dry_run_asks_no_check(self):
        result = self.run_with("{}", extra=("-n",))
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("check-yunos since=", result.output)
        self.assertEqual(self.asked_since, [])


if __name__ == "__main__":
    unittest.main()

"""Guardrail tests: allowlist, budget caps, kill switch."""

import os
import tempfile
import unittest

from nightwatch.guardrails import (
    ALLOWED_TOOLS,
    Budget,
    BudgetExhausted,
    GuardrailError,
    KillSwitch,
    KillSwitchEngaged,
    check_tool_allowed,
)


class TestAllowlist(unittest.TestCase):
    def test_every_agent_tool_is_allowed(self):
        for tool in (
            "observe_bundle",
            "prepare_sandbox",
            "run_tests",
            "apply_edit_in_sandbox",
            "write_report",
            "write_patch_proposal",
            "archive_bundle",
        ):
            check_tool_allowed(tool)  # must not raise
            self.assertIn(tool, ALLOWED_TOOLS)

    def test_dangerous_actions_are_not_in_allowlist(self):
        for tool in ("shell", "run_command", "delete_file", "send_email",
                     "merge", "push", "http_request", "read_arbitrary_file"):
            self.assertNotIn(tool, ALLOWED_TOOLS)
            with self.assertRaises(GuardrailError):
                check_tool_allowed(tool)


class TestBudget(unittest.TestCase):
    def test_step_cap(self):
        b = Budget(max_steps=3)
        for _ in range(3):
            b.spend_step("run_tests")
        with self.assertRaises(BudgetExhausted):
            b.spend_step("run_tests")

    def test_rerun_cap_is_per_incident(self):
        b = Budget(max_reruns_per_incident=2)
        b.spend_rerun("inc-a")
        b.spend_rerun("inc-a")
        with self.assertRaises(BudgetExhausted):
            b.spend_rerun("inc-a")
        # a different incident has its own allowance
        b.spend_rerun("inc-b")
        self.assertEqual(b.reruns_used("inc-b"), 1)

    def test_incident_cap(self):
        b = Budget(max_incidents=1)
        b.spend_incident()
        with self.assertRaises(BudgetExhausted):
            b.spend_incident()

    def test_snapshot_reports_usage(self):
        b = Budget(max_steps=10)
        b.spend_step("observe_bundle")
        snap = b.snapshot()
        self.assertEqual(snap["steps_used"], 1)
        self.assertEqual(snap["max_steps"], 10)


class TestKillSwitch(unittest.TestCase):
    def test_file_trigger(self):
        with tempfile.TemporaryDirectory() as td:
            ks = KillSwitch(td)
            engaged, _src = ks.is_engaged()
            self.assertFalse(engaged)
            ks.check()  # must not raise
            ks.engage_file()
            engaged, source = ks.is_engaged()
            self.assertTrue(engaged)
            self.assertEqual(source, "file")
            with self.assertRaises(KillSwitchEngaged):
                ks.check()

    def test_env_trigger(self):
        with tempfile.TemporaryDirectory() as td:
            ks = KillSwitch(td)
            old = os.environ.get("NIGHTWATCH_KILL")
            try:
                os.environ["NIGHTWATCH_KILL"] = "1"
                engaged, source = ks.is_engaged()
                self.assertTrue(engaged)
                self.assertEqual(source, "env")
                with self.assertRaises(KillSwitchEngaged):
                    ks.check()
            finally:
                if old is None:
                    os.environ.pop("NIGHTWATCH_KILL", None)
                else:
                    os.environ["NIGHTWATCH_KILL"] = old


if __name__ == "__main__":
    unittest.main()

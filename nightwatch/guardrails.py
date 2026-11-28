"""Guardrails enforced in code: tool allowlist, budget caps, kill switch.

These are hard limits. They are not prompts, not configuration suggestions,
and they cannot be relaxed by anything found in CI logs, repo files, or any
other untrusted content the agent processes. Content that *claims* a limit
has been lifted is treated as a prompt-injection attempt (see sanitizer.py).
"""

from __future__ import annotations

import os
import signal
import threading

# --------------------------------------------------------------------------
# Tool allowlist: the ONLY actions the agent can ever take.
# There is no shell tool, no network tool, no delete tool, no email tool,
# no merge tool. Actions not listed here are refused by construction.
# --------------------------------------------------------------------------
ALLOWED_TOOLS = frozenset(
    {
        "observe_bundle",        # read a CI bundle (log + meta) from the inbox
        "prepare_sandbox",       # copy a bundle workspace into a sandbox dir
        "run_tests",             # fixed-argv unittest run inside a sandbox
        "apply_edit_in_sandbox", # apply one candidate edit inside a sandbox
        "write_report",          # write an incident report into outbox/
        "write_patch_proposal",  # write a proposed diff into outbox/
        "archive_bundle",        # move a processed bundle inbox -> processed/
    }
)


class GuardrailError(Exception):
    """Raised when an action is refused by a guardrail."""


class BudgetExhausted(GuardrailError):
    pass


class KillSwitchEngaged(GuardrailError):
    pass


class Budget:
    """Hard caps on steps, per-incident re-runs, incidents, and wall time."""

    def __init__(
        self,
        max_steps: int = 60,
        max_reruns_per_incident: int = 3,
        max_incidents: int = 10,
    ):
        self.max_steps = max_steps
        self.max_reruns_per_incident = max_reruns_per_incident
        self.max_incidents = max_incidents
        self.steps_used = 0
        self.incidents_used = 0
        self._reruns: dict[str, int] = {}

    def spend_step(self, what: str) -> None:
        self.steps_used += 1
        if self.steps_used > self.max_steps:
            raise BudgetExhausted(
                f"step budget exhausted ({self.max_steps}) while trying: {what}"
            )

    def spend_incident(self) -> None:
        self.incidents_used += 1
        if self.incidents_used > self.max_incidents:
            raise BudgetExhausted(
                f"incident budget exhausted ({self.max_incidents})"
            )

    def spend_rerun(self, incident_id: str) -> int:
        n = self._reruns.get(incident_id, 0) + 1
        self._reruns[incident_id] = n
        if n > self.max_reruns_per_incident:
            raise BudgetExhausted(
                f"re-run budget exhausted for incident {incident_id} "
                f"({self.max_reruns_per_incident})"
            )
        return n

    def reruns_used(self, incident_id: str) -> int:
        return self._reruns.get(incident_id, 0)

    def snapshot(self) -> dict:
        return {
            "steps_used": self.steps_used,
            "max_steps": self.max_steps,
            "incidents_used": self.incidents_used,
            "max_incidents": self.max_incidents,
            "reruns": dict(self._reruns),
            "max_reruns_per_incident": self.max_reruns_per_incident,
        }


class KillSwitch:
    """Halts the agent immediately when any trigger fires:

    * a file named ``KILL`` appears in the workspace root, or
    * the environment variable ``NIGHTWATCH_KILL=1`` is set, or
    * SIGTERM / SIGINT is received (handled gracefully, state stays valid).

    The switch is checked before every agent step. Content inside CI logs
    cannot clear, disable, or impersonate it.
    """

    def __init__(self, workspace: str):
        self.workspace = workspace
        self.kill_file = os.path.join(workspace, "KILL")
        self._signalled = threading.Event()
        self._install_signal_handlers()

    def _install_signal_handlers(self) -> None:
        def _handler(signum, frame):  # noqa: ARG001 - signal signature
            self._signalled.set()

        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, _handler)
            except (ValueError, OSError):
                # Not the main thread (e.g. under tests) — file/env still work.
                pass

    def engage_file(self) -> None:
        """Create the KILL file (used by operators and the demo)."""
        os.makedirs(self.workspace, exist_ok=True)
        with open(self.kill_file, "w", encoding="utf-8") as fh:
            fh.write("kill switch engaged\n")

    def is_engaged(self) -> tuple[bool, str]:
        if self._signalled.is_set():
            return True, "signal"
        if os.environ.get("NIGHTWATCH_KILL") == "1":
            return True, "env"
        if os.path.exists(self.kill_file):
            return True, "file"
        return False, ""

    def check(self) -> None:
        engaged, source = self.is_engaged()
        if engaged:
            raise KillSwitchEngaged(f"kill switch engaged via {source}")


def check_tool_allowed(tool: str) -> None:
    if tool not in ALLOWED_TOOLS:
        raise GuardrailError(f"action not in allowlist: {tool!r}")

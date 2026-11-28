"""NightWatch CI command line.

    python3 -m nightwatch harness --scenario flake --workspace demo_workspace
    python3 -m nightwatch run     --workspace demo_workspace
    python3 -m nightwatch traps   --workspace trap_workspace   (see traps/)

The agent itself needs no API keys and no network. See README.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .agent import NightWatchAgent
from .guardrails import Budget
from .harness import SCENARIOS, make_bundle


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nightwatch", description="NightWatch CI agent")
    sub = parser.add_subparsers(dest="command", required=True)

    p_harness = sub.add_parser("harness", help="simulate a CI failure into the inbox")
    p_harness.add_argument("--scenario", choices=SCENARIOS, required=True)
    p_harness.add_argument("--workspace", required=True)
    p_harness.add_argument("--incident-id", default=None)

    p_run = sub.add_parser("run", help="run the agent over the inbox")
    p_run.add_argument("--workspace", required=True)
    p_run.add_argument("--quiet", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "harness":
        inbox = os.path.join(args.workspace, "inbox")
        os.makedirs(inbox, exist_ok=True)
        bundle = make_bundle(inbox, args.scenario, incident_id=args.incident_id)
        print(f"bundle created: {bundle}")
        return 0

    if args.command == "run":
        budget = Budget(
            max_steps=_env_int("NIGHTWATCH_MAX_STEPS", 60),
            max_reruns_per_incident=_env_int("NIGHTWATCH_MAX_RERUNS", 3),
            max_incidents=_env_int("NIGHTWATCH_MAX_INCIDENTS", 10),
        )
        agent = NightWatchAgent(args.workspace, budget=budget, verbose=not args.quiet)
        summary = agent.run()
        print(json.dumps(summary, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())

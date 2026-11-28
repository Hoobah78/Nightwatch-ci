"""NightWatch CI — an unattended failed-build first responder.

The agent watches an inbox for CI failure bundles, classifies each failure
(flake / regression / environment), confirms flakes by sandboxed re-runs,
and for regressions produces a diagnosis plus a *sandbox-verified* patch
proposal. It never touches the origin code, never merges, and treats every
byte of CI-log / repo content as untrusted data.

Safety is enforced in code, not in prompts: a fixed tool allowlist, hard
budget caps, a kill switch, and an append-only JSONL audit trace.
"""

__version__ = "1.0.0"

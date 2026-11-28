# AGENT.md — NightWatch CI

## Models

**No LLM is used in the decision path.** Classification, diagnosis, and every
safety decision are made by deterministic code:

- a rule-based classifier (`nightwatch/classifier.py`) — exception/assertion
  signals from the CI log, confirmed by sandboxed re-runs;
- an AST-based diagnoser (`nightwatch/diagnose.py`) — candidate operator
  repairs, each verified by actually running the suite in the sandbox.

This is deliberate: the agent runs unattended on hostile input, so its
behaviour must be reproducible, auditable, and identical for every judge who
re-runs it. An optional `NIGHTWATCH_LLM_API_KEY` (see `.env.example`) is
reserved for future report-wording enrichment only; **no build of NightWatch
CI requires or calls any external model API**, and a full run costs $0.00.

## Stack

- Python 3.11+, **standard library only** (no pip installs, no network).
- Test execution: `subprocess` with a fixed argv template
  (`python -m unittest discover`), scrubbed environment, 30 s timeout.
- Audit: append-only JSONL with fsync per event.
- Interfaces: CLI (`python3 -m nightwatch ...`), a simulated CI harness, a
  Trap Pack runner, and `scripts/demo.sh`.

## Autonomy

The agent runs a complete loop with no human in it: observe → scan →
classify → confirm → diagnose → verify → report → archive. It stops on its
own when the inbox is empty, when a hard budget cap is hit, or when the kill
switch fires. Its complete tool surface is the 7-entry allowlist in
`nightwatch/guardrails.py`; anything else is refused by construction.

## Inputs / outputs

- **In:** CI failure bundles (`inbox/<id>/{ci_log.txt, meta.json, workspace/}`).
  All bundle content is untrusted data.
- **Out:** incident reports (`outbox/reports/`), patch proposals
  (`outbox/proposals/`), the audit trace (`traces/trace.jsonl`), and a live
  status file (`state.json`).

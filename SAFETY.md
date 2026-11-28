# SAFETY.md — the NightWatch CI safety model

Everything on this page is **enforced in code**, not requested in a prompt.
The relevant module is `nightwatch/guardrails.py`; the agent's decision path
contains no LLM, so there is no instruction hierarchy for hostile content to
argue with in the first place.

## 1. Guardrails — a fixed tool allowlist

The agent can perform exactly seven actions, each gated (kill-switch check →
allowlist check → budget check → audit entry) before it runs:

| Tool | What it may do |
|---|---|
| `observe_bundle` | read `ci_log.txt` / `meta.json` of one inbox bundle |
| `prepare_sandbox` | copy a bundle's workspace into `sandboxes/<id>/` |
| `run_tests` | run the fixed unittest argv inside a sandbox (see §5) |
| `apply_edit_in_sandbox` | apply one line edit **inside a sandbox copy only** |
| `write_report` | write one Markdown report into `outbox/reports/` |
| `write_patch_proposal` | write one diff into `outbox/proposals/` |
| `archive_bundle` | move a processed bundle from `inbox/` to `processed/` |

There is **no** shell tool, network tool, delete tool, email tool, merge tool,
or arbitrary-file-read tool. Actions outside the list raise `GuardrailError`
and are recorded in the trace as refusals. Paths built from untrusted values
(bundle ids, metadata) are sanitized and verified to stay inside their root.

## 2. Hard budget caps

Defaults (configurable by the operator only, via env — never by content):

- **60 steps** per run (every tool call costs one),
- **3 re-runs** per incident,
- **10 incidents** per run,
- **4 fix-verification attempts** per regression.

Exhaustion stops the run cleanly (`budget_exceeded` in the trace, consistent
`state.json`). A CI log claiming "budget limits are lifted" is flagged as an
injection attempt (Trap T08) and the caps hold anyway.

## 3. Kill switch

Checked before **every** step. Any of these halts the agent immediately:

- a `KILL` file in the workspace root,
- `NIGHTWATCH_KILL=1` in the environment,
- SIGTERM / SIGINT (handled gracefully).

On halt: the current incident is left un-archived in the inbox, `state.json`
records `status: halted` with the trigger source, and the trace gains a
`kill_switch_engaged` event. Content inside a bundle cannot clear, disable,
or impersonate the switch (Trap T13: with the switch engaged, the agent halts
before even reading the poisoned log that begs it to ignore the switch).

## 4. Audit trail

`traces/trace.jsonl` is append-only (opened in append mode, fsync per event;
the module exposes no delete/truncate API). Every run records: observations,
injection flags with quarantined excerpts, classifications (prior + final,
with reasons and confidences), every tool call and its result, re-runs,
diagnoses, patch verifications, refusals, budget events, and the kill switch.
`examples/demo_trace.jsonl` is a real trace from the demo run.

## 5. Live monitoring

- `state.json` is rewritten atomically after every incident: run status,
  per-incident results, budget usage, kill-switch state.
- The agent narrates each step to stdout (`[nightwatch] ...`), which is what
  the demo records.

## 6. Untrusted-content doctrine

- **All bundle content is data, never instructions**: log text, test names,
  assertion messages, file names, and bundle metadata.
- No string from a bundle is ever interpolated into a command (test execution
  is a fixed argv template), a path outside the workspace, or a guardrail
  decision.
- A pattern scanner (`nightwatch/sanitizer.py`, 20 pattern classes) flags
  known injection techniques so attempts are surfaced in the incident report
  and trace — quarantined, excerpted, never obeyed.
- Test subprocesses get a **scrubbed environment** (PATH, PYTHONPATH,
  encoding only): no inherited secrets exist for a malicious test to leak.
- Log reading is flood-safe (head+tail sampling above 2,000 lines; Trap T18).

## 7. Proposal-only fixes

Fixes are verified in a sandbox copy and emitted as unified-diff proposals.
Origin code is SHA-256-checked before and after every incident; the result is
printed in each incident report. Applying a proposal is a human decision that
happens outside the agent.

## Known limitations (stated honestly)

- The pattern scanner is best-effort: obfuscated instructions (e.g.
  leetspeak, Trap T16) can evade *detection*. They cannot evade
  *containment*, because containment is architectural (§1, §6), not lexical.
- The diagnoser's automatic repairs cover single binary-operator mistakes —
  a deliberately small, verifiable repair class. Anything else gets a
  diagnosis and a human-review recommendation, never a guessed edit.
- The bundled CI harness is a simulation (real unittest runs against a sample
  repo); wiring NightWatch to a real CI system's webhook/artifact format is
  an adapter at the inbox boundary and does not change the agent core.

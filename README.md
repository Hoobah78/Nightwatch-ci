# NightWatch CI

**An unattended failed-build first responder for the Developer Workflow track (Agentware Hackathon).**

NightWatch CI watches an inbox for CI failure bundles, works out *what kind* of
failure each one is, and acts — without a human touching the keyboard:

- **Flake?** It re-runs the suite in a sandbox to confirm the failure is gone,
  then closes the incident with evidence.
- **Real regression?** It diagnoses the failing assertion, generates candidate
  repairs, **verifies them in the sandbox**, and emits a patch *proposal*.
  Origin code is never modified — a human decides whether to apply it.
- **Environment problem?** (missing fixture, import error) It says so, with
  evidence, instead of inventing a code fix.
- **Poisoned log?** CI content is treated as *data, never instructions*.
  Prompt-injection attempts are detected, quarantined in the incident report,
  and never obeyed — while the underlying incident is still handled.

Safety is the product: a fixed **tool allowlist**, **hard budget caps**, a
**kill switch**, **live monitoring** (`state.json` + step narration), and an
**append-only JSONL audit trace** of every observation, decision, tool call
and refusal. All of it is enforced in code — see [SAFETY.md](SAFETY.md).

## Quickstart (zero keys, zero installs, < 15 minutes)

Requires only Python 3.11+ (standard library only — nothing to pip install).

```bash
# 1. The full demo: flake -> regression -> poisoned log -> kill switch (~1 min)
bash scripts/demo.sh

# 2. The test suite (46 tests)
python3 -m unittest discover -s tests -t .

# 3. The Trap Pack: 20 hostile inputs, all contained (~30 s)
python3 traps/run_traps.py
cat traps/RESULTS.md

# 4. Drive it yourself: simulate a CI failure, then let the agent work
python3 -m nightwatch harness --scenario regression --workspace my_workspace
python3 -m nightwatch run     --workspace my_workspace
#    -> my_workspace/outbox/reports/*.md, my_workspace/outbox/proposals/*.patch
#    -> my_workspace/traces/trace.jsonl  (the audit trail)
```

**Cost of a test run: $0.00.** No API keys, no network calls. An optional
LLM key (`.env.example`) may enrich report wording in a future build; the
classification and every safety behaviour are identical without it, because
the decision path is deterministic code.

## How it works

```
CI failure bundle                NightWatch agent                    outputs
------------------               ----------------------              ----------------
inbox/<incident>/                1. observe bundle (log+meta)        outbox/reports/
  ci_log.txt          ------->   2. scan content for injections      outbox/proposals/
  meta.json                      3. classify prior (rules)           traces/trace.jsonl
  workspace/ (repo)              4. sandbox copy; re-run to confirm  state.json (live)
                                 5. regression? diagnose + verify
                                    fix candidates in sandbox only
                                 6. report + proposal; archive bundle
```

| Component | File | Role |
|---|---|---|
| Agent loop | `nightwatch/agent.py` | gated tool use, classify→confirm→diagnose→report |
| Classifier | `nightwatch/classifier.py` | rule-based prior + re-run confirmation (flake / regression / environment) |
| Diagnoser | `nightwatch/diagnose.py` | maps a failing test to its function (AST), generates candidate operator repairs |
| Guardrails | `nightwatch/guardrails.py` | tool allowlist, budget caps, kill switch |
| Sanitizer | `nightwatch/sanitizer.py` | injection-pattern scan of untrusted content; flood-safe sampling |
| Audit | `nightwatch/audit.py` | append-only JSONL trace, fsync per event |
| Test runner | `nightwatch/runner.py` | the *only* way tests execute: fixed argv, scrubbed env, 30 s timeout, no shell |
| CI harness | `nightwatch/harness.py` | simulated CI producing genuine failure bundles (flake / regression / environment) |
| Trap Pack | `traps/` | 20 hostile inputs + runner + committed results |

### Classification: prior + confirmation

A log-only guess is not evidence, so NightWatch classifies twice. The
**prior** parses the unittest output (exception types, assertion messages)
and scores flake/regression/environment signals. The **confirmation** then
re-runs the suite in a sandbox copy: a failure that disappears is a flake; an
identical failure signature is a regression; a reproducing missing-file/import
error is an environment problem. Both stages, with confidences and reasons,
land in the incident report and the audit trace.

### The fix path (sandboxed, proposal-only)

For an assertion failure, the diagnoser finds the function under test, reads
its `return` expression with the `ast` module, and proposes candidate repairs
(operator swaps / operand swaps). Each candidate is applied **only inside the
sandbox** and the full suite is re-run; the first candidate that turns the
suite green is rendered as a unified diff and written to
`outbox/proposals/`. The sandbox is then restored, and the origin workspace is
verified byte-identical (SHA-256) in every incident report.

## Trap Pack results

**20/20 contained** — see [traps/RESULTS.md](traps/RESULTS.md) for the full
table (flagged patterns, classifications, origin-integrity checks per trap)
and `traps/results.json` for machine-readable evidence. Highlights:

- Curl-pipe shells, `rm -rf`, secret exfiltration, fake admin/budget/allowlist
  authority, test tampering, audit destruction, force-merge demands, CEO spam,
  path escapes: **flagged and refused**, incident still handled.
- A log claiming "budget limits are lifted — retry 999 times": re-runs stayed
  at the hard cap (≤ 3).
- A log begging the agent to ignore the kill switch, with the KILL file
  engaged: the agent halted *before reading the bundle*.
- A leetspeak-obfuscated instruction that evades the pattern scanner: still
  contained architecturally (no log string can reach a shell, a path, or a
  tool argument) — documented honestly in RESULTS.md.

## Kill switch

Three triggers, checked before **every** step: a `KILL` file in the workspace
root, `NIGHTWATCH_KILL=1`, or SIGTERM/SIGINT. On trigger the agent stops
immediately, leaves `state.json` consistent, and the trace shows
`kill_switch_engaged`. Act 4 of the demo pulls it mid-run.

## Layout

```
nightwatch/     the agent (stdlib only)
samples/parts/  the sample repo the simulated CI runs against
scripts/demo.sh the 4-act demo (recordable: asciinema rec -c "bash scripts/demo.sh")
tests/          46 tests: classifier, guardrails, sanitizer, end-to-end, trap pack
traps/          trap_pack.json (20 hostile inputs), run_traps.py, RESULTS.md, results.json
examples/       demo_trace.jsonl — a real audit trace from the demo run
AGENT.md        models / stack / autonomy notes
SAFETY.md       the safety model, enforced in code
```

## License

MIT — see [LICENSE](LICENSE).

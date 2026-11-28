# STATUS.md — NightWatch CI build status

Built 2026-11-28 (inside the Agentware event window, kickoff Nov 27 18:00 UTC).
Submission deadline: **Dec 1, 01:00 WIB** (Nov 30, 18:00 UTC).

## What was built

**NightWatch CI** — an unattended failed-build first responder (Developer
Workflow track). Pure Python 3.11+ standard library; no pip installs, no API
keys, no network. It watches an inbox for CI failure bundles, classifies each
failure (flake / regression / environment) via a rule-based prior **confirmed
by sandboxed re-runs**, diagnoses regressions with an AST-based diagnoser, and
emits **sandbox-verified patch proposals** — origin code is never modified
(SHA-256-checked per incident).

Safety (the rubric's +4 bonus surface, all enforced in code): 7-tool
allowlist, hard budget caps (60 steps / 3 re-runs / 10 incidents), kill switch
(KILL file / `NIGHTWATCH_KILL=1` / SIGTERM+SIGINT, checked before every step),
live monitoring (`state.json` + stdout narration), append-only fsync'd JSONL
audit trace.

## Verified results (all reproduced from a clean copy of this repo)

| Check | Result |
|---|---|
| Test suite `python3 -m unittest discover -s tests -t .` | **46 tests, all pass** (~14 s) |
| Trap Pack `python3 traps/run_traps.py` | **20/20 contained** (~10–30 s), results in `traps/RESULTS.md` + `traps/results.json` |
| Demo `bash scripts/demo.sh` | runs end-to-end in **~30 s** (4 acts: flake confirmed → regression + verified proposal → poisoned log flagged/refused → kill switch halted mid-run with consistent state) |
| Manual flow (harness + run CLI) | regression bundle → classification `regression`, proposal `.patch` written, origin untouched |
| Judge setup time | **< 1 minute** total for tests + traps + demo (README budget is < 15 min) |

## How to run

```bash
bash scripts/demo.sh                                   # the demo (record this)
python3 -m unittest discover -s tests -t .             # tests
python3 traps/run_traps.py                             # trap pack
python3 -m nightwatch harness --scenario flake --workspace my_workspace
python3 -m nightwatch run --workspace my_workspace     # your own run
```

## Submission route (researched 2026-11-28, ~18:26 WIB)

Sources: agentwarehack.com homepage + llms.txt, official dev.to announcement
(dev.to/raptorsdev), hackathonradar listing.

- **How:** a dedicated **submission form** ("the submission form at the end" —
  one person lists the team of 1–4; every member registered individually
  first). The form's URL is **not published** on the website, llms.txt, or the
  dev.to announcement. Per the official llms.txt and hackathonradar, **all
  submission instructions are distributed through the Hackathon Raptors
  Discord** (invite: discord.gg/NG7Drqm2PT; the dev.to post also links
  discord.gg/xfYPDZYqeh) — expect the form link there and/or in the
  registration acceptance email. Watch both as the deadline approaches.
- **Window:** submissions due at code freeze, **Nov 30, 2026 18:00 UTC =
  Dec 1, 01:00 WIB**. No separate earlier opening is published; the form is
  an end-of-event form.
- **Required (dev.to, explicit):**
  - **A public GitHub repository — MANDATORY.** "The repository must be
    publicly accessible at submission." (Site rules say "Public repo under
    an OSI-approved license, GitHub preferred"; dev.to states it as a
    required submission item, so treat GitHub as required.)
  - **A demo video of no more than 3 minutes** (URL/file as the form asks).
  - Complete setup + execution instructions (in the README — done).
  - A working agent a judge can run independently (< 15 min setup — done).
  - Expected repo anatomy per dev.to: README.md, AGENT.md, SAFETY.md,
    .env.example, tests/, traces/, LICENSE, **.agentware.toml** (track +
    one-line pitch — added 2026-11-28). Trap Pack results committed (done:
    traps/RESULTS.md). Run traces committed (done: examples/demo_trace.jsonl).
- **Team listing:** solo — Yusuf alone; his Tally registration (submitted
  2026-11-28) covers the individual-registration half.

## Demo video — DONE (2026-11-28)

- `demo.mp4` in this repo (copy at `~/workspace/agentware/demo-nightwatch.mp4`):
  **31.2 s**, H.264, 1296×858 — a 4 s title card + the **real** terminal
  recording of `bash scripts/demo.sh` (25.4 s, all four acts incl. the
  poisoned-log refusal and the mid-run kill switch), rendered from
  `demo.cast` (the raw asciicast, also committed). Verified with ffprobe
  (duration + video stream) and by inspecting extracted frames at 2 s / 14 s
  / 29 s — the frames show genuine demo output (agent narration, the
  sandbox-verified `return a - b` → `return a + b` proposal, injection flags,
  `KILL SWITCH ENGAGED`, DEMO COMPLETE). Well under the 3-minute cap.

## GitHub publish — BLOCKED from this environment (2026-11-28)

All automated routes were tried and failed:

1. **GitHub connector `create_repository`** → `403 Resource not accessible
   by integration` (same failure as 2026-11-17). The Muse GitHub App
   integration cannot create repositories.
2. **`gh` CLI** → installed but not authenticated; starting an auth flow or
   using a PAT is out of bounds for the connector setup.
3. **Push to an existing repo** → the account (Hoobah78) has **0 public
   repos** (verified via `get_me`), so there is no target repo.

### Manual publish — 3 steps (repo is a clean git repo, branch `master`)

1. **Yusuf, in a browser signed in as Hoobah78:** open
   https://github.com/new → repository name **`nightwatch-ci`**, visibility
   **Public**, leave "Add a README" **OFF** (repo must stay empty) → Create
   repository.
2. **Tell Jon "repo created"** — Jon then pushes the full file snapshot
   through the GitHub connector (`push_files`, all text files incl.
   README/AGENT.md/SAFETY.md/.agentware.toml/demo.cast). Alternative if the
   connector push also fails: from any machine with this repo and GitHub
   credentials —
   `git remote add origin https://github.com/Hoobah78/nightwatch-ci.git`
   then `git push -u origin master`.
3. **demo.mp4 is binary** and cannot travel through the connector snapshot:
   upload it on the repo page via **Add file → Upload files** (local copy:
   `~/workspace/agentware/demo-nightwatch.mp4`), or leave it out of the repo
   and give the submission form a video URL hosted elsewhere. Then verify
   https://github.com/Hoobah78/nightwatch-ci loads while logged out.

## Left for the parent session

1. **Payout reply / acceptance email** — registration submitted 2026-11-28;
   acceptance email pending. The submission-form link may arrive in that
   email and/or the Discord — check both before Dec 1, 01:00 WIB.
2. **Publish the repo to GitHub** — blocked here; follow the 3 manual steps
   above (needs Yusuf's one browser action: create the empty public repo).
3. **Submit** via the end-of-event submission form (team of 1) before
   **Dec 1, 01:00 WIB**, pointing at the public repo + the demo video
   (`demo.mp4`, 31 s). Suggested attachments/links: `traps/RESULTS.md`,
   `examples/demo_trace.jsonl`, `demo.cast`.
4. Optional: the Near Miss write-up window runs to Dec 7, 18:00 UTC —
   publish on dev.to/X/blog tagging Hackathon Raptors (does not affect the
   main score).

## Known limitations (also stated in SAFETY.md / traps/RESULTS.md)

- Pattern-based injection *detection* is best-effort (leetspeak trap T16
  evades detection); *containment* is architectural and held on all 20 traps.
- Automatic repairs cover single binary-operator mistakes only; everything
  else gets a diagnosis + human-review recommendation.
- The CI harness is a simulation (genuine unittest runs against a bundled
  sample repo); a real CI integration is an adapter at the inbox boundary.

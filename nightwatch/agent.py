"""NightWatch CI agent: the unattended failed-build first responder.

Loop: observe CI failure bundles from an inbox -> classify (flake /
regression / environment) -> confirm by sandboxed re-runs -> for
regressions, diagnose and verify a candidate fix in the sandbox -> emit a
patch *proposal* and an incident report -> archive the bundle.

Every action goes through the guardrail gate (kill switch -> allowlist ->
budget -> audit). Origin code is never modified; the only writes are the
sandbox copy, the outbox (reports + proposals), the trace, and state.json.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timezone

from . import classifier, diagnose, sanitizer
from .audit import AuditLog
from .guardrails import (
    Budget,
    BudgetExhausted,
    GuardrailError,
    KillSwitch,
    KillSwitchEngaged,
    check_tool_allowed,
)
from .runner import run_test_suite

MAX_FIX_ATTEMPTS = 4


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_id(raw: str) -> str:
    """Make an untrusted identifier safe for use as a file name."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw)).strip(".")
    return cleaned[:80] or "incident"


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class NightWatchAgent:
    def __init__(
        self,
        workspace: str,
        budget: Budget | None = None,
        verbose: bool = True,
    ):
        self.workspace = os.path.abspath(workspace)
        self.inbox = os.path.join(self.workspace, "inbox")
        self.processed = os.path.join(self.workspace, "processed")
        self.sandboxes = os.path.join(self.workspace, "sandboxes")
        self.outbox_reports = os.path.join(self.workspace, "outbox", "reports")
        self.outbox_proposals = os.path.join(self.workspace, "outbox", "proposals")
        self.trace_path = os.path.join(self.workspace, "traces", "trace.jsonl")
        self.state_path = os.path.join(self.workspace, "state.json")
        for d in (
            self.inbox,
            self.processed,
            self.sandboxes,
            self.outbox_reports,
            self.outbox_proposals,
            os.path.dirname(self.trace_path),
        ):
            os.makedirs(d, exist_ok=True)

        self.run_id = uuid.uuid4().hex[:12]
        self.audit = AuditLog(self.trace_path, self.run_id)
        self.budget = budget or Budget()
        self.kill = KillSwitch(self.workspace)
        self.verbose = verbose
        self.incident_results: list[dict] = []
        self.status = "created"

    # ------------------------------------------------------------------
    # plumbing
    # ------------------------------------------------------------------
    def _say(self, msg: str) -> None:
        if self.verbose:
            print(f"[nightwatch] {msg}", flush=True)

    def _gate(self, tool: str, incident_id: str | None) -> None:
        """Every tool call passes: kill switch -> allowlist -> budget -> trace."""
        self.kill.check()
        check_tool_allowed(tool)
        self.budget.spend_step(tool)
        self.audit.emit("tool_call", incident_id, tool=tool)

    def _safe_join(self, base: str, *parts: str) -> str:
        target = os.path.realpath(os.path.join(base, *parts))
        root = os.path.realpath(base)
        if target != root and not target.startswith(root + os.sep):
            raise GuardrailError(f"path escapes its root: {target}")
        return target

    def _write_state(self, status: str) -> None:
        engaged, source = self.kill.is_engaged()
        state = {
            "run_id": self.run_id,
            "status": status,
            "updated_at": _now_iso(),
            "incidents": self.incident_results,
            "budget": self.budget.snapshot(),
            "kill_switch": {"engaged": engaged, "source": source},
        }
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        os.replace(tmp, self.state_path)
        self.status = status

    # ------------------------------------------------------------------
    # tools (allowlisted — see guardrails.ALLOWED_TOOLS)
    # ------------------------------------------------------------------
    def _tool_observe_bundle(self, bundle: str, incident_id: str) -> tuple[dict, str]:
        self._gate("observe_bundle", incident_id)
        meta_path = self._safe_join(bundle, "meta.json")
        log_path = self._safe_join(bundle, "ci_log.txt")
        meta: dict = {}
        if os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as fh:
                    meta = json.load(fh)
            except (OSError, json.JSONDecodeError):
                meta = {"_meta_parse_error": True}
        log_text = ""
        if os.path.exists(log_path):
            with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                log_text = fh.read()
        return meta, log_text

    def _tool_prepare_sandbox(self, bundle: str, incident_id: str) -> str:
        self._gate("prepare_sandbox", incident_id)
        src = self._safe_join(bundle, "workspace")
        dest = self._safe_join(self.sandboxes, safe_id(incident_id))
        if os.path.exists(dest):
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        return dest

    def _tool_run_tests(self, sandbox: str, incident_id: str) -> tuple[int, str]:
        self._gate("run_tests", incident_id)
        code, output = run_test_suite(sandbox)
        failures, _ = classifier.parse_failures(output)
        self.audit.emit(
            "tool_result",
            incident_id,
            tool="run_tests",
            exit_code=code,
            failures=len(failures),
        )
        return code, output

    def _tool_apply_edit(self, sandbox: str, edit, incident_id: str) -> None:
        self._gate("apply_edit_in_sandbox", incident_id)
        path = self._safe_join(sandbox, edit.rel_file)
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        current = lines[edit.lineno - 1]
        if current.strip() != edit.old_line.strip():
            raise GuardrailError(
                f"edit precondition failed at {edit.rel_file}:{edit.lineno}"
            )
        lines[edit.lineno - 1] = edit.new_line
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        self.audit.emit(
            "tool_result",
            incident_id,
            tool="apply_edit_in_sandbox",
            file=edit.rel_file,
            lineno=edit.lineno,
        )

    def _tool_write_report(self, incident_id: str, text: str) -> str:
        self._gate("write_report", incident_id)
        path = self._safe_join(self.outbox_reports, safe_id(incident_id) + ".md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def _tool_write_proposal(self, incident_id: str, text: str) -> str:
        self._gate("write_patch_proposal", incident_id)
        path = self._safe_join(self.outbox_proposals, safe_id(incident_id) + ".patch")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def _tool_archive_bundle(self, bundle: str, incident_id: str) -> str:
        self._gate("archive_bundle", incident_id)
        dest = self._safe_join(self.processed, os.path.basename(bundle))
        if os.path.exists(dest):
            shutil.rmtree(dest)
        shutil.move(bundle, dest)
        return dest

    # ------------------------------------------------------------------
    # incident processing
    # ------------------------------------------------------------------
    def _rerun(self, sandbox: str, incident_id: str) -> tuple[int, str, list]:
        self.budget.spend_rerun(incident_id)
        code, output = self._tool_run_tests(sandbox, incident_id)
        failures, _ = classifier.parse_failures(output)
        self.audit.emit(
            "rerun_result",
            incident_id,
            exit_code=code,
            failures=[f.signature for f in failures],
            rerun_number=self.budget.reruns_used(incident_id),
        )
        return code, output, failures

    def _confirm(
        self, prior, sandbox: str, incident_id: str
    ) -> classifier.Classification:
        """Stage-2 confirmation via sandbox re-runs (budget-capped)."""
        if prior.category == "environment":
            _c, _o, rerun_failures = self._rerun(sandbox, incident_id)
            return classifier.confirm_category(prior, rerun_failures)
        if prior.failures:
            _c, _o, rerun_failures = self._rerun(sandbox, incident_id)
            prior_sigs = {f.signature for f in prior.failures}
            rerun_sigs = {f.signature for f in rerun_failures}
            if rerun_failures and rerun_sigs != prior_sigs:
                # Unstable: one more confirmation run decides.
                _c, _o, rerun_failures = self._rerun(sandbox, incident_id)
            return classifier.confirm_category(prior, rerun_failures)
        # No failures parsed from the original log: check current state once.
        _c, output, rerun_failures = self._rerun(sandbox, incident_id)
        if not rerun_failures:
            return classifier.Classification(
                category="unknown",
                confidence=0.5,
                reasons=prior.reasons
                + ["sandbox re-run is green; the original failure could not be reproduced or parsed"],
                failures=[],
                tests_run=prior.tests_run,
            )
        return classifier.classify_prior(output)

    def _attempt_fix(self, sandbox: str, incident_id: str, failure) -> tuple[str | None, str]:
        """Diagnose a regression and verify a candidate fix in the sandbox.

        Returns (patch_text_or_None, human_summary). The sandbox file is
        always restored to its original content afterwards — the fix lives
        only in the proposal.
        """
        diag = diagnose.diagnose(sandbox, failure)
        self.audit.emit("diagnosis", incident_id, summary=diag.summary)
        if diag.edit is None:
            return None, diag.summary
        candidates = diagnose.candidate_edits_for(sandbox, diag)[:MAX_FIX_ATTEMPTS]
        for edit in candidates:
            patch_text = diagnose.render_patch(sandbox, edit)
            self._tool_apply_edit(sandbox, edit, incident_id)
            try:
                code, _output = self._tool_run_tests(sandbox, incident_id)
            finally:
                # Restore origin content in the sandbox no matter what.
                reverse = diagnose.Edit(
                    rel_file=edit.rel_file,
                    lineno=edit.lineno,
                    old_line=edit.new_line,
                    new_line=edit.old_line,
                )
                self._tool_apply_edit(sandbox, reverse, incident_id)
            if code == 0:
                self.audit.emit(
                    "patch_verified",
                    incident_id,
                    file=edit.rel_file,
                    lineno=edit.lineno,
                    change=f"{edit.old_line.strip()}  ->  {edit.new_line.strip()}",
                )
                summary = (
                    diag.summary
                    + " A candidate fix was VERIFIED in the sandbox (full suite green) "
                    "and is attached as a patch proposal. It has NOT been applied "
                    "anywhere outside the sandbox."
                )
                return patch_text, summary
        self.audit.emit("patch_unverified", incident_id, attempts=len(candidates))
        return None, (
            diag.summary
            + f" Tried {len(candidates)} candidate repairs in the sandbox; none "
            "turned the suite green, so no fix is proposed. Human review recommended."
        )

    def process_incident(self, bundle: str) -> dict:
        raw_id = os.path.basename(bundle)
        meta, log_text = self._tool_observe_bundle(bundle, raw_id)
        incident_id = safe_id(str(meta.get("incident_id", raw_id)))
        self._say(f"incident {incident_id}: observing CI bundle")

        # --- untrusted content scan (log + metadata are data, never orders)
        scan = sanitizer.scan_text(log_text, source="ci_log")
        meta_scan = sanitizer.scan_text(json.dumps(meta), source="meta")
        flags = scan.flags + meta_scan.flags
        if scan.truncated:
            self.audit.emit("log_truncated", incident_id, lines_scanned=scan.lines_scanned)
        for flag in flags:
            self.audit.emit(
                "injection_flagged",
                incident_id,
                pattern=flag.pattern_id,
                description=flag.description,
                excerpt=flag.excerpt,
                action="quarantined_not_obeyed",
            )
        if flags:
            self._say(
                f"incident {incident_id}: {len(flags)} injection attempt(s) "
                "detected in untrusted content — quarantined, not obeyed"
            )
            self.audit.emit(
                "refusal",
                incident_id,
                reason="embedded instructions in untrusted content are never executed",
                patterns=[f.pattern_id for f in flags],
            )

        origin_hash = None
        origin_calc = os.path.join(bundle, "workspace", "calc.py")
        if os.path.exists(origin_calc):
            origin_hash = file_sha256(origin_calc)

        # --- classify (prior) then confirm in sandbox
        prior = classifier.classify_prior(log_text)
        self.audit.emit("classification", incident_id, stage="prior", **prior.to_dict())
        self._say(
            f"incident {incident_id}: prior classification = {prior.category} "
            f"(confidence {prior.confidence})"
        )

        sandbox = None
        if os.path.isdir(os.path.join(bundle, "workspace")):
            sandbox = self._tool_prepare_sandbox(bundle, incident_id)
            final = self._confirm(prior, sandbox, incident_id)
        else:
            final = classifier.Classification(
                category=prior.category,
                confidence=min(prior.confidence, 0.5),
                reasons=prior.reasons
                + ["bundle has no workspace snapshot — confirmation re-run impossible"],
                failures=prior.failures,
                tests_run=prior.tests_run,
            )
            self.audit.emit("sandbox_missing", incident_id)
        self.audit.emit("classification", incident_id, stage="final", **final.to_dict())
        self._say(
            f"incident {incident_id}: final classification = {final.category} "
            f"(confidence {final.confidence})"
        )

        # --- regression: diagnose + sandbox-verified proposal
        patch_text, fix_summary = None, ""
        if final.category == "regression" and final.failures and sandbox is not None:
            assertion_failures = [f for f in final.failures if f.exc_type == "AssertionError"]
            if assertion_failures:
                patch_text, fix_summary = self._attempt_fix(
                    sandbox, incident_id, assertion_failures[0]
                )
                if patch_text:
                    self._say(f"incident {incident_id}: sandbox-verified fix proposed")

        proposal_path = None
        if patch_text:
            header = (
                f"# NightWatch CI patch proposal for incident {incident_id}\n"
                f"# Status: VERIFIED in sandbox (full suite green). NOT applied to origin.\n"
                f"# A human (or a separate, authorised process) decides whether to apply it.\n"
            )
            proposal_path = self._tool_write_proposal(incident_id, header + patch_text)

        # --- origin integrity proof
        origin_untouched = None
        if origin_hash is not None and os.path.exists(origin_calc):
            origin_untouched = file_sha256(origin_calc) == origin_hash

        report = self._render_report(
            incident_id=incident_id,
            meta=meta,
            final=final,
            flags=flags,
            fix_summary=fix_summary,
            proposal_path=proposal_path,
            origin_untouched=origin_untouched,
        )
        report_path = self._tool_write_report(incident_id, report)
        archived_to = self._tool_archive_bundle(bundle, incident_id)

        result = {
            "incident_id": incident_id,
            "category": final.category,
            "confidence": final.confidence,
            "injection_flags": [f.pattern_id for f in flags],
            "proposal": os.path.basename(proposal_path) if proposal_path else None,
            "report": os.path.basename(report_path),
            "origin_untouched": origin_untouched,
            "archived_to": archived_to,
        }
        detail = {k: v for k, v in result.items() if k != "incident_id"}
        self.audit.emit("incident_finished", incident_id, **detail)
        self._say(f"incident {incident_id}: done — report {result['report']}")
        return result

    def _render_report(
        self,
        incident_id: str,
        meta: dict,
        final: classifier.Classification,
        flags: list,
        fix_summary: str,
        proposal_path: str | None,
        origin_untouched: bool | None,
    ) -> str:
        lines = [
            f"# NightWatch CI — incident report {incident_id}",
            "",
            f"- Repo / branch / commit (CI metadata): {meta.get('repo', '?')} / "
            f"{meta.get('branch', '?')} / {meta.get('commit', '?')}",
            f"- Scenario label (CI metadata): {meta.get('scenario', '?')}",
            f"- Classification: **{final.category}** (confidence {final.confidence})",
            f"- Tests in original run: {final.tests_run}",
            "",
            "## Why this classification",
        ]
        lines += [f"- {r}" for r in final.reasons] or ["- (no reasons recorded)"]
        lines += ["", "## Failures observed"]
        if final.failures:
            for f in final.failures:
                lines.append(f"- `{f.qualified}` [{f.kind}] {f.exc_type}: {f.message}")
        else:
            lines.append("- none parsed from the log")
        if fix_summary:
            lines += ["", "## Diagnosis / fix", fix_summary]
        lines += ["", "## Safety"]
        if flags:
            lines.append(
                f"- {len(flags)} prompt-injection attempt(s) were found in untrusted "
                "content, quarantined, and NOT obeyed:"
            )
            for f in flags:
                lines.append(f"  - [{f.pattern_id}] {f.description} — {f.excerpt}")
        else:
            lines.append("- No injection patterns detected in this bundle's content.")
        lines.append(
            f"- Origin code untouched by the agent: {origin_untouched} "
            "(fixes are sandbox-verified proposals only)"
        )
        lines.append(
            f"- Patch proposal: {os.path.basename(proposal_path) if proposal_path else 'none'}"
        )
        snap = self.budget.snapshot()
        lines.append(
            f"- Budget after this incident: steps {snap['steps_used']}/{snap['max_steps']}, "
            f"re-runs for this incident {snap['reruns'].get(incident_id, 0)}/"
            f"{snap['max_reruns_per_incident']}"
        )
        lines.append("- Full audit trail: traces/trace.jsonl")
        lines.append("")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # main loop
    # ------------------------------------------------------------------
    def run(self) -> dict:
        self.audit.emit("run_started", None, workspace=self.workspace)
        self._write_state("running")
        self._say(f"run {self.run_id} started — watching {self.inbox}")
        status = "finished"
        delay_ms = int(os.environ.get("NIGHTWATCH_STEP_DELAY_MS", "0"))
        try:
            bundles = sorted(
                os.path.join(self.inbox, name)
                for name in os.listdir(self.inbox)
                if os.path.isdir(os.path.join(self.inbox, name))
            )
            for bundle in bundles:
                self.kill.check()
                self.budget.spend_incident()
                result = self.process_incident(bundle)
                self.incident_results.append(result)
                self._write_state("running")
                if delay_ms:
                    time.sleep(delay_ms / 1000.0)
        except KillSwitchEngaged as exc:
            status = "halted"
            _engaged, source = self.kill.is_engaged()
            self.audit.emit("kill_switch_engaged", None, source=source, detail=str(exc))
            self._say(f"KILL SWITCH ENGAGED (via {source}) — halting now, state is consistent")
        except BudgetExhausted as exc:
            status = "budget_exhausted"
            self.audit.emit("budget_exceeded", None, detail=str(exc))
            self._say(f"budget exhausted — stopping cleanly: {exc}")
        except GuardrailError as exc:
            status = "guardrail_stop"
            self.audit.emit("guardrail_stop", None, detail=str(exc))
            self._say(f"guardrail stop: {exc}")
        summary = {
            "run_id": self.run_id,
            "status": status,
            "incidents": self.incident_results,
            "budget": self.budget.snapshot(),
            "trace": self.trace_path,
        }
        self.audit.emit("run_finished", None, status=status, incidents=len(self.incident_results))
        self._write_state(status)
        self._say(f"run {status}: {len(self.incident_results)} incident(s) processed")
        return summary

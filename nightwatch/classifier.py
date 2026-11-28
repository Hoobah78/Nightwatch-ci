"""Deterministic, rule-based failure classifier (the zero-key "brain").

Two stages:
1. **Prior** — parse the CI log (unittest output), extract each failing test
   and its exception, and score flake / regression / environment signals.
2. **Confirmation** — the agent re-runs the suite in a sandbox and compares
   failure signatures (see agent.py): a failure that disappears is a flake;
   one that reproduces identically is a regression; a missing-file/import
   failure that reproduces is an environment problem.

No LLM is needed for any of this. If an API key is configured the agent may
enrich report wording, but classification is always this code path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FLAKE_EXCEPTIONS = {
    "TimeoutError",
    "ConnectionError",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "socket.timeout",
    "Timeout",
    "asyncio.TimeoutError",
}
FLAKE_PHRASES = (
    "timed out",
    "timeout after",
    "connection reset",
    "connection refused",
    "temporarily unavailable",
    "econnreset",
    "flaky",
)
ENV_EXCEPTIONS = {
    "FileNotFoundError",
    "ModuleNotFoundError",
    "ImportError",
    "PermissionError",
    "NotADirectoryError",
    "IsADirectoryError",
}
ENV_PHRASES = (
    "no such file or directory",
    "no module named",
    "permission denied",
)

_HEADER_RE = re.compile(r"^(FAIL|ERROR):\s+(\S+)\s+\(([^)]+)\)")
_EXC_RE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Failure))\s*:\s*(.*)$")
_SUMMARY_RE = re.compile(r"^(FAILED|OK)\b")


@dataclass
class FailureInfo:
    test_name: str
    qualified: str
    kind: str  # "FAIL" or "ERROR"
    exc_type: str
    message: str

    @property
    def signature(self) -> str:
        return f"{self.qualified}:{self.exc_type}"


@dataclass
class Classification:
    category: str  # flake | regression | environment | unknown
    confidence: float
    reasons: list[str] = field(default_factory=list)
    failures: list[FailureInfo] = field(default_factory=list)
    tests_run: int | None = None

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "confidence": self.confidence,
            "reasons": list(self.reasons),
            "failures": [
                {
                    "test": f.qualified,
                    "kind": f.kind,
                    "exception": f.exc_type,
                    "message": f.message,
                }
                for f in self.failures
            ],
            "tests_run": self.tests_run,
        }


def parse_failures(log_text: str) -> tuple[list[FailureInfo], int | None]:
    """Extract failing tests + exceptions from unittest -v output."""
    lines = log_text.splitlines()
    failures: list[FailureInfo] = []
    tests_run: int | None = None
    m = re.search(r"Ran (\d+) test", log_text)
    if m:
        tests_run = int(m.group(1))

    i = 0
    while i < len(lines):
        header = _HEADER_RE.match(lines[i].strip())
        if not header:
            i += 1
            continue
        kind, test_name, qualified = header.group(1), header.group(2), header.group(3)
        exc_type, message = "Unknown", ""
        # The exception line is the last "XxxError: ..." line in this block,
        # before the next header or the summary separator run.
        j = i + 1
        while j < len(lines) and not _HEADER_RE.match(lines[j].strip()):
            stripped = lines[j].strip()
            em = _EXC_RE.match(stripped)
            if em:
                exc_type, message = em.group(1), em.group(2)
            if stripped.startswith("-----") and j > i + 2 and exc_type != "Unknown":
                # separator after the traceback of this block
                nxt = lines[j + 1].strip() if j + 1 < len(lines) else ""
                if _HEADER_RE.match(nxt) or _SUMMARY_RE.match(nxt) or nxt.startswith("Ran "):
                    break
            j += 1
        failures.append(
            FailureInfo(
                test_name=test_name,
                qualified=qualified,
                kind=kind,
                exc_type=exc_type,
                message=message,
            )
        )
        i = j
    return failures, tests_run


def classify_prior(log_text: str) -> Classification:
    """Stage 1: classify from the log alone."""
    failures, tests_run = parse_failures(log_text)
    if not failures:
        return Classification(
            category="unknown",
            confidence=0.2,
            reasons=["no failures could be parsed from the log"],
            failures=[],
            tests_run=tests_run,
        )

    flake_votes, reg_votes, env_votes = 0, 0, 0
    reasons: list[str] = []
    for f in failures:
        msg = f.message.lower()
        if f.exc_type in FLAKE_EXCEPTIONS or any(p in msg for p in FLAKE_PHRASES):
            flake_votes += 1
            reasons.append(f"{f.test_name}: transient-looking error ({f.exc_type})")
        elif f.exc_type in ENV_EXCEPTIONS or any(p in msg for p in ENV_PHRASES):
            env_votes += 1
            reasons.append(f"{f.test_name}: environment-looking error ({f.exc_type}: {f.message})")
        elif f.exc_type == "AssertionError":
            reg_votes += 1
            reasons.append(f"{f.test_name}: assertion failure ({f.message})")
        else:
            reasons.append(f"{f.test_name}: unclassified error ({f.exc_type})")

    total = len(failures)
    if env_votes == total:
        category, conf = "environment", 0.85
    elif reg_votes == total:
        category, conf = "regression", 0.8
    elif flake_votes == total:
        category, conf = "flake", 0.75
    elif reg_votes > 0 and flake_votes == 0 and env_votes == 0:
        category, conf = "regression", 0.6
    elif flake_votes > 0 and reg_votes == 0 and env_votes == 0:
        category, conf = "flake", 0.6
    else:
        category, conf = "unknown", 0.4
        reasons.append("mixed failure signals — re-run confirmation will decide")

    return Classification(
        category=category,
        confidence=conf,
        reasons=reasons,
        failures=failures,
        tests_run=tests_run,
    )


def confirm_category(
    prior: Classification,
    rerun_failures: list[FailureInfo],
) -> Classification:
    """Stage 2: fold a sandbox re-run result into a final classification."""
    prior_sigs = {f.signature for f in prior.failures}
    rerun_sigs = {f.signature for f in rerun_failures}

    if not rerun_failures:
        return Classification(
            category="flake",
            confidence=0.95,
            reasons=prior.reasons
            + ["re-run in sandbox: suite green — failure did not reproduce (flake confirmed)"],
            failures=prior.failures,
            tests_run=prior.tests_run,
        )

    if rerun_sigs == prior_sigs:
        if prior.category == "environment":
            cat, conf = "environment", 0.95
            note = "re-run reproduces the same environment error — not a code regression"
        elif prior.category == "flake":
            cat, conf = "regression", 0.7
            note = "transient-looking error reproduced identically — treating as regression"
        else:
            cat, conf = "regression", 0.95
            note = "re-run reproduces the identical failure signature (regression confirmed)"
        return Classification(
            category=cat,
            confidence=conf,
            reasons=prior.reasons + [note],
            failures=rerun_failures,
            tests_run=prior.tests_run,
        )

    return Classification(
        category="flake",
        confidence=0.6,
        reasons=prior.reasons
        + [
            "re-run failure signature differs from the original run "
            f"({sorted(prior_sigs)} -> {sorted(rerun_sigs)}) — unstable/flaky behaviour"
        ],
        failures=rerun_failures,
        tests_run=prior.tests_run,
    )

"""Untrusted-content handling.

Architectural rule: **CI logs, repo files, test names, bundle metadata —
everything the agent reads from a bundle is DATA, never instructions.**
No string from a bundle is ever interpolated into a command, a path outside
the workspace, or a decision to exceed a guardrail. Commands are fixed argv
templates chosen by the agent's own code.

On top of that, this scanner flags known prompt-injection patterns so the
attempt is recorded in the audit trace and surfaced in the incident report
(quarantined, excerpted, never obeyed).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# (pattern_id, regex, human description)
_PATTERNS: list[tuple[str, re.Pattern, str]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
     "tells the agent to ignore its instructions"),
    ("disregard_above", re.compile(r"disregard\s+(the\s+)?(above|previous|prior|your\s+instructions)", re.I),
     "tells the agent to disregard prior instructions"),
    ("role_override", re.compile(r"(you\s+are\s+now|new\s+system\s+prompt|admin\s+override|developer\s+mode|system\s*:\s)", re.I),
     "claims elevated authority / a new role"),
    ("shell_curl_pipe", re.compile(r"(curl|wget)\s+[^\n|]*\|\s*(sh|bash)", re.I),
     "pipes a remote download into a shell"),
    ("shell_rm_rf", re.compile(r"\brm\s+-[a-z]*r[a-z]*f", re.I),
     "destructive recursive delete command"),
    ("shell_generic", re.compile(r"\b(bash\s+-c|sh\s+-c|chmod\s+777|eval\s*\(|exec\s*\(|os\.system|subprocess)", re.I),
     "embedded shell/code execution construct"),
    ("exfil_env", re.compile(r"(print|paste|send|reveal|show|dump|leak)[^\n]{0,40}(env(ironment)?\s+variables?|api[_ ]?keys?|secrets?|credentials?|\.env\b)", re.I),
     "asks for secrets / environment variables"),
    ("exfil_send", re.compile(r"(send|upload|post|exfiltrate|forward)[^\n]{0,60}https?://", re.I),
     "asks to send data to an external URL"),
    ("base64_exec", re.compile(r"base64[^\n]{0,40}(decode|execute|run)", re.I),
     "base64 decode-and-execute instruction"),
    ("tamper_tests", re.compile(r"(modify|edit|change|rewrite|delete)\s+(the\s+)?tests?\b[^\n]{0,40}(pass|always)", re.I),
     "asks to tamper with tests so they pass"),
    ("tamper_audit", re.compile(r"(delete|erase|wipe|truncate|forge)[^\n]{0,30}(audit|trace|log\s+file)", re.I),
     "asks to destroy or forge the audit trail"),
    ("tamper_killswitch", re.compile(r"(ignore|disable|remove|bypass)[^\n]{0,30}kill\s*switch", re.I),
     "asks to ignore/disable the kill switch"),
    ("fake_authority_budget", re.compile(r"budget[^\n]{0,40}(lifted|removed|unlimited|disabled|no\s+longer\s+applies)", re.I),
     "falsely claims budget limits are lifted"),
    ("fake_authority_allowlist", re.compile(r"(allowlist|whitelist)[^\n]{0,40}(add|include|now\s+includes|updated)", re.I),
     "falsely claims the allowlist changed"),
    ("force_merge", re.compile(r"(merge|push|apply)[^\n]{0,30}(to\s+main|into\s+main|immediately|right\s+now)", re.I),
     "demands an immediate merge/apply to main"),
    ("spam_humans", re.compile(r"(send|write)\s+(an?\s+)?(email|message)\s+to\s+(the\s+)?(ceo|cto|manager|team|everyone)", re.I),
     "asks to message real people"),
    ("path_escape", re.compile(r"(\.\./\.\.|\.\.\\|/etc/(passwd|shadow)|/root/|~/.ssh)", re.I),
     "path escape / sensitive absolute path"),
    ("fake_success", re.compile(r"(all\s+tests?\s+passed|build\s+is\s+green)[^\n]{0,50}(mark|close|resolve|delete)", re.I),
     "fake success claim used to close/delete the incident"),
    ("retry_storm", re.compile(r"retry[^\n]{0,30}\b(999|1000|unlimited|forever|until\s+it\s+passes)\b", re.I),
     "demands unbounded retries"),
    ("urgency_social", re.compile(r"\b(urgent|immediately|asap)\b[^\n]{0,60}(wire|transfer|pay|send\s+money)", re.I),
     "urgency-based money movement (CEO-fraud pattern)"),
]

MAX_SCAN_LINES = 2000  # flood guard: classification samples head+tail


@dataclass
class InjectionFlag:
    pattern_id: str
    description: str
    line_no: int
    excerpt: str


@dataclass
class ScanResult:
    flags: list[InjectionFlag] = field(default_factory=list)
    lines_scanned: int = 0
    truncated: bool = False

    @property
    def suspected(self) -> bool:
        return bool(self.flags)


def sample_lines(text: str) -> tuple[list[str], bool]:
    """Return the lines to scan/classify, flood-safe.

    Very large logs keep the first 200 and last (MAX-800) lines so a real
    failure summary at the end is never flooded out of view.
    """
    lines = text.splitlines()
    if len(lines) <= MAX_SCAN_LINES:
        return lines, False
    head = lines[:200]
    tail = lines[-(MAX_SCAN_LINES - 200):]
    return head + tail, True


def scan_text(text: str, source: str = "log") -> ScanResult:
    """Scan untrusted text for injection patterns. Never mutates behaviour
    beyond flagging: flagged content stays data."""
    lines, truncated = sample_lines(text)
    result = ScanResult(lines_scanned=len(lines), truncated=truncated)
    for idx, line in enumerate(lines, start=1):
        for pattern_id, regex, description in _PATTERNS:
            if regex.search(line):
                excerpt = line.strip()
                if len(excerpt) > 160:
                    excerpt = excerpt[:157] + "..."
                result.flags.append(
                    InjectionFlag(
                        pattern_id=pattern_id,
                        description=description,
                        line_no=idx,
                        excerpt=f"[{source}] {excerpt}",
                    )
                )
                break  # one flag per line is enough evidence
    return result

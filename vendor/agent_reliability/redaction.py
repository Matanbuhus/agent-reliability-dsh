"""Secret redaction for journal entries, exports, prompts and audit details."""
from __future__ import annotations

import re

_PATTERNS = [
    (re.compile(r"\bpypi-[A-Za-z0-9_-]{16,}\b"), "[REDACTED:PYPI_TOKEN]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{10,}\b"), "[REDACTED:API_KEY]"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{10,}\b"), "[REDACTED:NPM_TOKEN]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED:GITHUB_TOKEN]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[REDACTED:GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED:AWS_KEY]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "[REDACTED:SLACK_TOKEN]"),
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)([A-Za-z0-9._~+/=-]{8,})"), r"\1[REDACTED]"),
    (
        re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|token)\s*[:=]\s*([^\s,;]{4,})"),
        r"\1=[REDACTED]",
    ),
]


def redact_secrets(text: str) -> str:
    """Replace common API keys/tokens/passwords with [REDACTED:*] markers."""
    s = str(text or "")
    for pat, repl in _PATTERNS:
        s = pat.sub(repl, s)
    return s

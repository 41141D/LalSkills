"""Defence in depth for L5: refuse text that looks like a credential.

The skill already tells agents never to store secrets; this makes the companion refuse them too.
Patterns are deliberately specific (known key formats, private-key blocks, explicit
"password: ..." assignments) to keep false positives rare.
"""

from __future__ import annotations

import re

from .errors import LalLiteError

PATTERNS = {
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "OpenAI/Anthropic-style key": re.compile(r"\bsk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{16,}"),
    "Stripe key": re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    "Slack token": re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "password assignment": re.compile(r"(?i)\b(?:password|passwd|pwd|passcode|api[_ -]?key|secret|token)\s*[:=]\s*\S{6,}"),
    "card number": re.compile(r"(?<![\d.,])(?:3[47]|4|5[1-5]|6011|65)(?:[ -]?\d){11,17}(?![\d.,])"),
}


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
        alt = not alt
    return total % 10 == 0


def find_secret(text: str) -> str | None:
    for label, rx in PATTERNS.items():
        for m in rx.finditer(text):
            if label == "card number":
                digits = re.sub(r"\D", "", m.group(0))
                if 13 <= len(digits) <= 19 and _luhn(digits):
                    return label
                continue
            return label
    return None


def refuse_secrets(field: str, text: str | None) -> None:
    if text and (kind := find_secret(text)):
        raise LalLiteError("INVALID_INPUT", f"{field}: looks like a {kind}; LalLite never stores credentials",
                           field=field, reason="looks_like_secret", kind=kind)

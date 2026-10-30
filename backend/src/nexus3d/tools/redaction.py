"""Remove credentials from untrusted text before it is stored or shown."""

import bisect
import re
from typing import Any

REDACTED = "[REDACTED]"

# Private key blocks are found by their two lines, not by one pattern across them: a
# lazy ".*?" from every BEGIN to its END takes quadratic time on a log full of BEGIN
# lines without an END (seconds for 200 KB; logs are read up to 1 MiB).
_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")
_KEY_END = re.compile(r"-----END [A-Z ]{0,40}PRIVATE KEY-----")

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Credentials in URLs: scheme://user:password@host
    (re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"), REDACTED),
    # Authorization headers / bearer tokens.
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 " + REDACTED),
    # key=value, key: value and "key": "value" for names that contain a secret word,
    # also with prefixes and suffixes (DB_PASSWORD, access_token, x-api-key).
    (
        re.compile(
            r"(?i)(?<![A-Za-z0-9])([A-Za-z0-9_.-]{0,40}?"
            r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
            r"authorization|credentials?)"
            r"[A-Za-z0-9_.-]{0,40}[\"']?)(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;}]+)"
        ),
        r"\1\2" + REDACTED,
    ),
    # Well-known token formats.
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), REDACTED),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"), REDACTED),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), REDACTED),
]


def _redact_keys(text: str) -> tuple[str, int]:
    """Each block from a BEGIN line to the next END line, or to the end of the text (a
    cut-off key is still a secret). Linear: every END is looked up once."""
    ends = [m.end() for m in _KEY_END.finditer(text)]
    parts: list[str] = []
    count = pos = 0
    while (begin := _KEY_BEGIN.search(text, pos)) is not None:
        after = bisect.bisect_right(ends, begin.end())
        end = ends[after] if after < len(ends) else len(text)
        parts += (text[pos : begin.start()], REDACTED)
        count += 1
        pos = end
    return "".join((*parts, text[pos:])), count


def redact_text(text: str) -> tuple[str, int]:
    text, count = _redact_keys(text)
    for pattern, replacement in _PATTERNS:
        text, n = pattern.subn(replacement, text)
        count += n
    return text, count


def redact(value: Any) -> tuple[Any, int]:
    """Redact all strings in a JSON-like structure. Returns (copy, number of redactions)."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        total = 0
        items = []
        for item in value:
            clean, n = redact(item)
            items.append(clean)
            total += n
        return items, total
    if isinstance(value, dict):
        total = 0
        result = {}
        for key, item in value.items():
            clean, n = redact(item)
            result[key] = clean
            total += n
        return result, total
    return value, 0

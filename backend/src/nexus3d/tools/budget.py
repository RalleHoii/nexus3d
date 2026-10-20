"""Hard limits for one diagnosis run (ADR 0004). Configuration may lower them,
never raise them."""

MAX_TOOL_CALLS = 20
MAX_RUN_SECONDS = 90.0
PER_CALL_SECONDS = 10.0
MAX_RESULT_BYTES = 32 * 1024
MAX_SCOPE = 40
"""Resources a run may look at."""


def capped(value: float, hard_limit: float) -> float:
    return min(value, hard_limit)

"""UUIDv7 identifiers (RFC 9562): time-ordered, so they sort by creation time."""

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_counter = 0
_COUNTER_MAX = 0xFFF


def uuid7(unix_ms: int | None = None) -> uuid.UUID:
    """Monotonic within this process (RFC 9562, method 1): ids created in the same
    millisecond use an incrementing 12-bit counter, so their order matches creation
    order. Passing ``unix_ms`` bypasses the counter (for tests)."""
    global _last_ms, _counter
    if unix_ms is not None:
        ms, counter = unix_ms, int.from_bytes(os.urandom(2)) & _COUNTER_MAX
    else:
        with _lock:
            ms = time.time_ns() // 1_000_000
            if ms <= _last_ms:
                ms = _last_ms
                _counter += 1
                if _counter > _COUNTER_MAX:  # counter exhausted: borrow the next millisecond
                    ms += 1
                    _counter = 0
            else:
                _counter = int.from_bytes(os.urandom(2)) & 0x3FF  # random start, room to grow
            _last_ms = ms
            counter = _counter
    rand_b = int.from_bytes(os.urandom(8)) & ((1 << 62) - 1)
    value = (ms & ((1 << 48) - 1)) << 80 | 0x7 << 76 | counter << 64 | 0b10 << 62 | rand_b
    return uuid.UUID(int=value)

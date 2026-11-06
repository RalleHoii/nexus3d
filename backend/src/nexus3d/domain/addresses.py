"""The console's own address as given by a person (``NEXUS3D_PUBLIC_URL``, the address
servers reach it at): http(s), a host, optionally a port, nothing else."""

from urllib.parse import urlsplit


def console_address(value: str, *, path: bool = False) -> str:
    """``value`` stripped of a final slash; ``ValueError`` unless it is an http(s)
    address without credentials, query or fragment (and without a path unless
    ``path``: the agents' endpoint is always at the root)."""
    text = value.strip()
    parts = urlsplit(text)
    try:
        parts.port  # noqa: B018 - raises for a port that is not a number
    except ValueError:
        raise ValueError("not a valid port") from None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
        or (not path and parts.path not in ("", "/"))
        or parts.query
        or parts.fragment
        or any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in text)
    ):
        what = "query or fragment" if path else "path, query or fragment"
        raise ValueError(
            f"must be an http(s) address without credentials, {what}, e.g. https://nexus.example"
        )
    return text.rstrip("/")

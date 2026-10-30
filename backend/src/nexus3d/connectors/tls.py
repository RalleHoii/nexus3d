"""Why a TLS connection failed, as text fit to show: OpenSSL's reason for refusing a
certificate is a fixed string of the library; addresses it quotes are left out."""

import re
import ssl

_QUOTED = re.compile(r"'[^']*'")
_PRINTABLE = re.compile(r"[^ -~]")


def tls_failure(exc: BaseException) -> str | None:
    """The reason when ``exc`` (or what caused it) is a TLS failure, else None."""
    chain: list[BaseException] = []
    seen: BaseException | None = exc
    while seen is not None and len(chain) < 10:  # the TLS error sits somewhere in the chain
        chain.append(seen)
        seen = seen.__cause__ or seen.__context__
    for error in chain:
        if isinstance(error, ssl.SSLCertVerificationError):
            reason = _QUOTED.sub("the address", str(error.verify_message or ""))
            reason = _PRINTABLE.sub("", reason).strip()[:120]
            return f"certificate rejected: {reason}" if reason else "certificate rejected"
    if any(isinstance(e, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(e) for e in chain):
        return "TLS handshake failed"
    return None

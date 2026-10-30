"""The push message format (RFC 8291, RFC 8292) and the push services allowed."""

import json

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from nexus3d.push.webpush import (
    PushError,
    Vapid,
    b64,
    check_endpoint,
    check_keys,
    decrypt,
    encrypt,
    unb64,
)


def _browser() -> tuple[ec.EllipticCurvePrivateKey, bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return key, public, b"0123456789abcdef"


def test_a_browser_reads_what_is_sent_and_nobody_else() -> None:
    key, public, auth = _browser()
    body = encrypt(b'{"title":"postgres down"}', public, auth)
    assert decrypt(body, key, auth) == b'{"title":"postgres down"}'
    other, _, _ = _browser()
    with pytest.raises(InvalidTag):
        decrypt(body, other, auth)
    with pytest.raises(InvalidTag):
        decrypt(body, key, b"fedcba9876543210")
    assert body[16:20] == (4096).to_bytes(4, "big") and body[20] == 65  # RFC 8188 header


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://updates.push.services.mozilla.com/wpush/v2/abc", True),
        ("https://web.push.apple.com/QGx", True),
        ("https://wns2-db5p.notify.windows.com/w/?token=x", True),
        ("http://fcm.googleapis.com/fcm/send/abc", False),
        ("https://fcm.googleapis.com:8443/x", False),
        ("https://evil.example/fcm.googleapis.com", False),
        ("https://fcm.googleapis.com.evil.example/x", False),
        ("https://user@fcm.googleapis.com/x", False),
        ("https://169.254.169.254/latest", False),
        ("https://localhost/x", False),
        ("https://fcm.googleapis.com:abc/x", False),  # review: was a 500, not a refusal
        ("https://fcm.googleapis.com:99999/x", False),
    ],
)
def test_only_known_push_services(url: str, ok: bool) -> None:
    if ok:
        assert check_endpoint(url) == url
    else:
        with pytest.raises(PushError):
            check_endpoint(url)


def test_keys_are_checked() -> None:
    _, public, auth = _browser()
    assert check_keys(b64(public), b64(auth)) == (public, auth)
    with pytest.raises(PushError):
        check_keys(b64(public[:-1]), b64(auth))
    with pytest.raises(PushError):
        check_keys(b64(b"\x04" + b"\x01" * 64), b64(auth))  # not on the curve
    with pytest.raises(PushError):
        check_keys(b64(public), b64(auth[:8]))


def test_the_vapid_header_is_a_valid_es256_token_for_the_service() -> None:
    vapid = Vapid.from_pem(Vapid.generate().pem())
    header = vapid.header(
        "https://fcm.googleapis.com/fcm/send/abc", "https://nexus.example", now=1000
    )
    token = header.split("t=")[1].split(",")[0]
    head, body, sig = token.split(".")
    claims = json.loads(unb64(body))
    assert claims == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1000 + 12 * 3600,
        "sub": "https://nexus.example",
    }
    raw = unb64(sig)
    vapid.key.public_key().verify(
        encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
        f"{head}.{body}".encode(),
        ec.ECDSA(hashes.SHA256()),
    )
    assert header.endswith(f"k={vapid.public}") and len(unb64(vapid.public)) == 65


def test_the_encryption_matches_the_rfc_test_vector() -> None:
    """RFC 8291, Appendix A: the same keys and salt give the same message, byte for
    byte, so browsers can read what the console sends."""

    def key(text: str) -> ec.EllipticCurvePrivateKey:
        return ec.derive_private_key(int.from_bytes(unb64(text), "big"), ec.SECP256R1())

    as_private = key("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")
    ua_private = key("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94")
    ua_public = unb64(
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
    )
    auth = unb64("BTBZMqHH6r4Tts7J_aSIgg")
    expected = (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocIn"
        "mYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNW"
        "QexSgSxsj_Qulcy4a-fN"
    )
    body = encrypt(b"When I grow up, I want to be a watermelon", ua_public, auth,
                   salt=unb64("DGv6ra1nlYgDCS1FRnbzlw"), server_key=as_private)  # fmt: skip
    assert b64(body) == expected
    assert decrypt(body, ua_private, auth) == b"When I grow up, I want to be a watermelon"

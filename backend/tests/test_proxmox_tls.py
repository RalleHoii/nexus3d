"""Proxmox's own certificate authority (ADR 0031 addendum): its root, made by
``pvecm``, has no keyUsage extension, which Python 3.13 refuses by default
(``VERIFY_X509_STRICT``). With the CA pasted in the console the connector must trust
it, still check chain and host name, and name a refused certificate as such."""

import asyncio
import datetime
import http.server
import ipaddress
import json
import ssl
import tempfile
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx2
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, ExtensionOID, NameOID

from nexus3d.connectors.proxmox import ProxmoxConnector
from nexus3d.connectors.tls import tls_failure
from nexus3d.db import SessionFactory
from nexus3d.domain import Capability, ResourceType, SyncErrorCode
from nexus3d.domain.clock import FixedClock
from nexus3d.inventory.queries import list_sources
from nexus3d.sources import ConfiguredSource, classify_error, sync_source
from tests.test_proxmox import RESOURCES, SECRET, TOKEN_ID


@dataclass
class Authority:
    key: rsa.RSAPrivateKey
    cert: x509.Certificate

    @property
    def pem(self) -> str:
        return self.cert.public_bytes(serialization.Encoding.PEM).decode()


def _key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def proxmox_ca() -> Authority:
    """Like ``/etc/pve/pve-root-ca.pem`` (OpenSSL's ``v3_ca``): critical CA:TRUE, key
    identifiers, no keyUsage."""
    key = _key()
    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "Proxmox Virtual Environment"),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "cluster test"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PVE Cluster Manager CA"),
    ])  # fmt: skip
    now = datetime.datetime.now(datetime.UTC)
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(ski, critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ski), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    assert not any(e.oid == ExtensionOID.KEY_USAGE for e in cert.extensions)
    return Authority(key, cert)


def node_certificate(ca: Authority, host: str = "127.0.0.1") -> tuple[bytes, bytes]:
    """Like ``pve-ssl.pem``: the node's certificate, signed by the cluster's CA."""
    key = _key()
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
        .issuer_name(ca.cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=700))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=True,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.key.public_key()),
            critical=False,
        )
        .sign(ca.key, hashes.SHA256())
    )
    pem_key = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    return cert.public_bytes(serialization.Encoding.PEM), pem_key


@pytest.fixture
def pve() -> Iterator[tuple[str, Authority]]:
    """A local HTTPS server shaped like a Proxmox VE node, with the cluster's own CA."""
    ca = proxmox_ca()
    cert, key = node_certificate(ca)
    answers = {
        "/api2/json/version": {"data": {"version": "9.0.10"}},
        "/api2/json/cluster/resources": {"data": RESOURCES[:5]},
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = json.dumps(answers.get(self.path, {"data": None})).encode()
            self.send_response(200 if self.path in answers else 404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    with tempfile.NamedTemporaryFile("wb") as c, tempfile.NamedTemporaryFile("wb") as k:
        c.write(cert)
        k.write(key)
        c.flush()
        k.flush()
        context.load_cert_chain(c.name, k.name)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"https://127.0.0.1:{server.server_port}", ca
    finally:
        server.shutdown()


def _read(url: str, ca: str | None, clock: FixedClock) -> list[ResourceType]:
    async def run() -> list[ResourceType]:
        connector = ProxmoxConnector(url, TOKEN_ID, SECRET, clock, ca=ca)
        try:
            await connector.get_status()
            return [r.type for r in (await connector.sync_resources()).resources]
        finally:
            await connector.close()

    return asyncio.run(run())


def _refusal(url: str, ca: str | None, clock: FixedClock) -> BaseException:
    with pytest.raises(httpx2.ConnectError) as refused:
        _read(url, ca, clock)
    return refused.value


def test_proxmox_own_ca_without_key_usage_is_trusted(
    pve: tuple[str, Authority], clock: FixedClock
) -> None:
    url, ca = pve
    # Nodes, a container and virtual machines arrive (RESOURCES: two nodes, three guests).
    types = _read(url, ca.pem, clock)
    assert sorted(types) == sorted(
        [
            ResourceType.HOST,
            ResourceType.HOST,
            ResourceType.VM,
            ResourceType.CONTAINER,
            ResourceType.VM,
        ]
    )


def test_python_alone_refuses_that_ca(pve: tuple[str, Authority]) -> None:
    """Why the connector relaxes one rule: Python's default refuses Proxmox's CA."""
    url, ca = pve

    async def get() -> None:
        context = ssl.create_default_context(cadata=ca.pem)
        async with httpx2.AsyncClient(verify=context) as http:
            await http.get(f"{url}/api2/json/version")

    with pytest.raises(httpx2.ConnectError) as refused:
        asyncio.run(get())
    assert tls_failure(refused.value) == (
        "certificate rejected: CA cert does not include key usage extension"
    )


def test_another_ca_is_still_refused_and_named_tls(
    pve: tuple[str, Authority], clock: FixedClock
) -> None:
    url, _ = pve
    refused = _refusal(url, proxmox_ca().pem, clock)
    assert classify_error(refused) is SyncErrorCode.TLS  # not "unreachable"
    reason = tls_failure(refused)
    assert reason is not None and reason.startswith("certificate rejected: ")


def test_the_host_name_is_still_checked(pve: tuple[str, Authority], clock: FixedClock) -> None:
    url, ca = pve
    # The certificate is for 127.0.0.1; "localhost" reaches the same server.
    refused = _refusal(url.replace("127.0.0.1", "localhost"), ca.pem, clock)
    assert classify_error(refused) is SyncErrorCode.TLS
    reason = tls_failure(refused)
    assert reason is not None and "Hostname mismatch" in reason
    assert "localhost" not in reason and "127.0.0.1" not in reason  # no address shown


def test_without_a_pasted_ca_the_system_decides(
    pve: tuple[str, Authority], clock: FixedClock
) -> None:
    url, _ = pve
    refused = _refusal(url, None, clock)  # the system's CAs do not know this one
    assert classify_error(refused) is SyncErrorCode.TLS


def test_a_refused_certificate_is_stored_and_shown_as_tls(
    pve: tuple[str, Authority], clock: FixedClock, session_factory: SessionFactory
) -> None:
    url, _ = pve
    connector = ProxmoxConnector(url, TOKEN_ID, SECRET, clock, ca=proxmox_ca().pem)
    asyncio.run(sync_source(ConfiguredSource("pve", connector), session_factory, clock))
    asyncio.run(connector.close())
    with session_factory() as session:
        (view,) = list_sources(session, {"pve": frozenset({Capability.SYNC_RESOURCES})})
    assert view.last_sync_error is SyncErrorCode.TLS
    assert view.last_sync_detail is not None
    assert view.last_sync_detail.startswith("certificate rejected: ")

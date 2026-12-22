"""This computer's client identity: an RSA key and a self-signed certificate.

The TV remembers this certificate after pairing, so it is made once and kept.
"""
from __future__ import annotations

import asyncio
import datetime
import os
import socket
import ssl
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


class Identity:
    def __init__(self, directory: Path):
        self._file = directory / "client.pem"
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if not self._file.exists():
                self._create()

    def _create(self) -> None:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CastRemote")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder()
                .subject_name(name)
                .issuer_name(name)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=20 * 365))
                .sign(key, hashes.SHA256()))
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM)
        self._file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        partial = self._file.with_suffix(".new")
        partial.unlink(missing_ok=True)
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(pem)
        partial.replace(self._file)

    def public_numbers(self) -> rsa.RSAPublicNumbers:
        self.load()
        return x509.load_pem_x509_certificate(self._file.read_bytes()).public_key().public_numbers()

    def ssl_context(self) -> ssl.SSLContext:
        self.load()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        # The TV presents its own self-signed certificate; identity is established by pairing.
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.load_cert_chain(self._file)
        return context


async def open_tcp(host: str, port: int, timeout: float = 5) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setblocking(False)
    try:
        await asyncio.wait_for(asyncio.get_running_loop().sock_connect(sock, (host, port)), timeout)
    except BaseException:
        sock.close()
        raise
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


async def start_tls(sock: socket.socket, identity: Identity, timeout: float = 10):
    try:
        context = await asyncio.get_running_loop().run_in_executor(None, identity.ssl_context)
        return await asyncio.wait_for(
            asyncio.open_connection(sock=sock, ssl=context, server_hostname=""), timeout)
    except BaseException:
        sock.close()
        raise

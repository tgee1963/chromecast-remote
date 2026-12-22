"""Pairing with a Google TV over port 6467 (Android TV Remote protocol v2).

start() makes the TV show a 6-character code, then finish(code) completes the pairing.
"""
from __future__ import annotations

import asyncio
import hashlib
import re

from cryptography import x509

from . import proto
from .identity import Identity, open_tcp, start_tls
from .proto import field

PORT = 6467
STATUS_OK = 200
STATUS_BAD_SECRET = 402
ENCODING_HEX = 3
ROLE_INPUT = 1
REPLY_TIMEOUT = 15


class WrongCode(Exception):
    """The typed code can't be right. The session is still open, so it can be typed again."""


class PairingError(Exception):
    pass


def _unsigned(value: int) -> bytes:
    return value.to_bytes((value.bit_length() + 7) // 8, "big")


def secret(client, server, code: str) -> bytes:
    """The hash both sides compute from the two public keys and the code's last four digits."""
    sha = hashlib.sha256()
    for key in (client, server):
        sha.update(_unsigned(key.n))
        sha.update(_unsigned(key.e))
    sha.update(bytes.fromhex(code[2:]))
    return sha.digest()


class PairingClient:
    def __init__(self, host: str, identity: Identity, client_name: str, port: int = PORT):
        self._host = host
        self._port = port
        self._identity = identity
        self._client_name = client_name
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def start(self) -> None:
        sock = await open_tcp(self._host, self._port)
        self._reader, self._writer = await start_tls(sock, self._identity)
        self._send(10, field(1, "atvremote") + field(2, self._client_name))
        await self._expect(11)
        encoding = field(1, ENCODING_HEX) + field(2, 6)
        self._send(20, field(1, encoding) + field(3, ROLE_INPUT))
        await self._expect(20)
        self._send(30, field(1, encoding) + field(2, ROLE_INPUT))
        await self._expect(31)

    async def finish(self, code: str) -> None:
        code = code.strip().upper()
        if not re.fullmatch("[0-9A-F]{6}", code):
            raise WrongCode("The code is 6 characters, 0-9 and A-F")
        der = self._writer.get_extra_info("ssl_object").getpeercert(True)
        server = x509.load_der_x509_certificate(der).public_key().public_numbers()
        digest = secret(self._identity.public_numbers(), server, code)
        if digest[0] != int(code[:2], 16):
            raise WrongCode("That code doesn't match the one on the TV")
        self._send(40, field(1, digest))
        await self._expect(41)

    def _send(self, number: int, body: bytes) -> None:
        self._writer.write(proto.delimited(field(1, 2) + field(2, STATUS_OK) + field(number, body)))

    async def _expect(self, number: int) -> None:
        try:
            reply = await asyncio.wait_for(proto.read_delimited(self._reader), REPLY_TIMEOUT)
        except asyncio.IncompleteReadError:
            raise PairingError("The TV closed the pairing screen") from None
        status = reply.int(2)
        if status == STATUS_BAD_SECRET:
            raise PairingError("The TV rejected the code")
        if status != STATUS_OK:
            raise PairingError(f"The TV refused pairing (status {status})")
        if number not in reply:
            raise PairingError("Unexpected reply from the TV")

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()

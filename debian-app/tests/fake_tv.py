"""A stand-in Google TV: pairing on one port, remote control on another.

Run it by hand to try the app without a TV:  python3 tests/fake_tv.py
then connect the app to 127.0.0.1. The pairing code is printed.
"""
from __future__ import annotations

import asyncio
import ssl
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cryptography import x509  # noqa: E402

from castremote import pairing, proto, remote  # noqa: E402
from castremote.identity import Identity  # noqa: E402
from castremote.proto import field  # noqa: E402

CODE_TAIL = "A1B2"


class FakeTv:
    def __init__(self, directory: Path, verbose=False):
        self.identity = Identity(directory)
        self.directory = directory
        self.verbose = verbose
        self.trusted = None       # the paired client's certificate
        self.code = None
        self.keys = []            # (key, direction)
        self.links = []
        self.audio = bytearray()
        self.features = 0
        self.voice_ended = False
        self.answer_voice = True
        self.level = 10
        self.connections = []

    async def start(self, pairing_port=0, remote_port=0):
        self.identity.load()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.directory / "client.pem")
        # Ask for the client's certificate and accept any: trust is checked after the handshake.
        context.verify_mode = ssl.CERT_OPTIONAL
        self._context = context
        self._pairing = await self._serve(self._pair, pairing_port)
        self._remote = await self._serve(self._control, remote_port)
        self.pairing_port = self._pairing.sockets[0].getsockname()[1]
        self.remote_port = self._remote.sockets[0].getsockname()[1]

    async def _serve(self, handler, port):
        # OpenSSL can't be told from Python to accept an unknown client certificate, so the
        # client's certificate is trusted as soon as its owner's file is handed over.
        return await asyncio.start_server(handler, "127.0.0.1", port, ssl=self._context)

    def know_client(self, identity: Identity):
        identity.load()
        self._context.load_verify_locations(cadata=_certificate(identity))

    def stop(self):
        self._pairing.close()
        self._remote.close()

    def note(self, text):
        if self.verbose:
            print(text, flush=True)

    async def _pair(self, reader, writer):
        def send(number, body=b"", status=200):
            writer.write(proto.delimited(field(1, 2) + field(2, status) + field(number, body)))

        client = writer.get_extra_info("ssl_object").getpeercert(True)
        try:
            while True:
                m = await proto.read_delimited(reader)
                if 10 in m:
                    self.client_name = m.message(10).str(2)
                    send(11)
                elif 20 in m:
                    send(20)
                elif 30 in m:
                    keys = [_public(client), self.identity.public_numbers()]
                    first = pairing.secret(*keys, "00" + CODE_TAIL)[0]
                    self.code = f"{first:02X}{CODE_TAIL}"
                    self.note(f"PAIRING CODE {self.code}")
                    send(31)
                elif 40 in m:
                    expected = pairing.secret(_public(client), self.identity.public_numbers(), self.code)
                    if m.message(40).fields[1] == expected:
                        self.trusted = client
                        send(41)
                    else:
                        send(41, status=402)
        except (asyncio.IncompleteReadError, OSError):
            pass
        finally:
            writer.close()

    async def _control(self, reader, writer):
        if writer.get_extra_info("ssl_object").getpeercert(True) != self.trusted or not self.trusted:
            writer.close()
            return
        self.connections.append(writer)

        def send(body):
            writer.write(proto.delimited(body))

        def send_volume():
            send(field(50, field(6, 25) + field(7, self.level) + field(8, 0)))

        send(field(1, field(1, 0x26F) + field(2, field(1, "Fake") + field(2, "Google"))))
        try:
            while True:
                m = await proto.read_delimited(reader)
                if 1 in m:
                    self.features = m.message(1).int(1)
                    send(field(2, b""))
                elif 2 in m:
                    send(field(8, field(1, 42)))
                    send_volume()
                elif 9 in m:
                    self.pong = m.message(9).int(1)
                elif 10 in m:
                    key, direction = m.message(10).int(1), m.message(10).int(2)
                    self.keys.append((key, direction))
                    self.note(f"key {key} {direction}")
                    if key == remote.KEY_SEARCH and self.answer_voice:
                        send(field(30, field(1, 7)))
                    if key in (24, 25) and direction != remote.UP:
                        self.level += 1 if key == 24 else -1
                        send_volume()
                elif 31 in m:
                    self.audio += m.fields[31]
                elif 32 in m:
                    self.voice_ended = True
                    self.note(f"voice ended after {len(self.audio)} bytes")
                elif 90 in m:
                    self.links.append(m.message(90).str(1))
                    self.note(f"link {self.links[-1]}")
        except (asyncio.IncompleteReadError, OSError):
            pass
        finally:
            writer.close()


def _public(der):
    return x509.load_der_x509_certificate(der).public_key().public_numbers()


def _certificate(identity):
    text = identity._file.read_text()
    return text[text.index("-----BEGIN CERTIFICATE"):]


async def _main():
    from castremote.settings import DATA_DIR
    tv = FakeTv(Path(tempfile.mkdtemp()), verbose=True)
    await tv.start(pairing.PORT, remote.PORT)
    tv.know_client(Identity(DATA_DIR))
    print("Fake TV on 127.0.0.1", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(_main())

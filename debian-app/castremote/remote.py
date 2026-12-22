"""Control connection to a paired Google TV on port 6466.

Everything here runs on one asyncio loop, so writes from the reader, the buttons and voice
search never overlap on the TLS connection.
"""
from __future__ import annotations

import asyncio
import socket
import ssl

from . import log, proto
from .identity import Identity, open_tcp, start_tls
from .proto import Message, field

PORT = 6466

DOWN = 1
UP = 2
PRESS = 3

KEY_HOME = 3
KEY_BACK = 4
KEY_DPAD_UP = 19
KEY_DPAD_DOWN = 20
KEY_DPAD_LEFT = 21
KEY_DPAD_RIGHT = 22
KEY_DPAD_CENTER = 23
KEY_VOLUME_UP = 24
KEY_VOLUME_DOWN = 25
KEY_POWER = 26
KEY_SEARCH = 84
KEY_PLAY_PAUSE = 85
KEY_VOLUME_MUTE = 164
KEY_TV_INPUT = 178

# Feature bits negotiated with the TV (same values Google's remote uses).
FEATURE_PING = 1
FEATURE_KEY = 1 << 1
FEATURE_VOICE = 1 << 3
FEATURE_POWER = 1 << 5
FEATURE_VOLUME = 1 << 6
FEATURE_APP_LINK = 1 << 9
WANTED_FEATURES = (FEATURE_PING | FEATURE_KEY | FEATURE_VOICE | FEATURE_POWER
                   | FEATURE_VOLUME | FEATURE_APP_LINK)

# The TV pings every few seconds. Longer silence means the connection is dead, for example
# after this computer slept.
SILENCE_TIMEOUT = 20


class Listener:
    """Called on the asyncio thread."""

    def on_connected(self): ...
    def on_features(self, supported: int): ...
    def on_volume(self, level: int, maximum: int, muted: bool): ...
    def on_disconnected(self, error: Exception, rejected: bool, dropped_early: bool):
        """rejected: the TV refused our certificate. dropped_early: it hung up before going active."""


class RemoteClient:
    def __init__(self, host: str, identity: Identity, listener: Listener, port: int = PORT):
        self.host = host
        self._port = port
        self._identity = identity
        self._listener = listener
        self._writer: asyncio.StreamWriter | None = None
        self._voice = None
        self._closed = False
        self.active = False

    async def run(self) -> None:
        reached = was_active = False
        features = WANTED_FEATURES
        try:
            sock = await open_tcp(self.host, self._port)
            reached = True
            reader, self._writer = await start_tls(sock, self._identity)
            while not self._closed:
                m = await asyncio.wait_for(proto.read_delimited(reader), SILENCE_TIMEOUT)
                if 8 not in m:
                    log.add("TV -> " + _describe(m))
                if 1 in m:
                    # remote_configure: the TV lists what it supports; answer with what we'll use.
                    supported = m.message(1).int(1, WANTED_FEATURES)
                    features = WANTED_FEATURES & supported
                    self._listener.on_features(supported)
                    device = (field(1, socket.gethostname()) + field(2, "Debian") + field(3, 1)
                              + field(4, "1") + field(5, "atvremote") + field(6, "1.0.0"))
                    self._send(field(1, field(1, features) + field(2, device)))
                elif 2 in m:
                    self._send(field(2, field(1, features)))
                    if not self.active:
                        self.active = was_active = True
                        log.add(f"connected to {self.host}")
                        self._listener.on_connected()
                elif 8 in m:
                    self._send(field(9, field(1, m.message(8).int(1))))
                elif 30 in m:
                    # remote_voice_begin: the TV opened a voice session after our search key.
                    if self._voice is not None:
                        session = m.message(30).int(1)
                        self._send(field(30, field(1, session)))
                        self._voice.on_tv_ready(session)
                elif 31 in m:
                    if self._voice is not None:
                        self._voice.on_tv_heard()
                elif 32 in m:
                    if self._voice is not None:
                        self._voice.on_tv_ended()
                elif 50 in m:
                    v = m.message(50)
                    self._listener.on_volume(v.int(7), v.int(6), v.int(8) != 0)
        except Exception as e:
            log.add(f"disconnected: {e!r}")
            if not self._closed:
                self.close()
                early = reached and not was_active and not isinstance(e, asyncio.TimeoutError)
                self._listener.on_disconnected(e, early and isinstance(e, ssl.SSLError), early)
        finally:
            self.close()

    def send_key(self, key: int, direction: int = PRESS) -> None:
        log.add(f"app -> key {key} " + {DOWN: "down", UP: "up"}.get(direction, "press"))
        self._send(field(10, field(1, key) + field(2, direction)))

    def launch_app(self, link: str) -> None:
        self._send(field(90, field(1, link)))

    def start_voice(self, session) -> None:
        """Ask the TV to listen. It answers with a session id, passed to the session."""
        self._voice = session
        self.send_key(KEY_SEARCH)

    def send_voice(self, pcm: bytes) -> None:
        # The TV reads everything in field 31 as audio, so the samples go in as they are. Older
        # public message definitions wrap them with a session id, which can shift the 16-bit
        # samples by a byte and turn speech into noise.
        self._send(field(31, pcm))

    def end_voice(self, session, session_id: int | None) -> None:
        if self._voice is session:
            self._voice = None
        log.add(f"app -> voice end session={session_id}")
        if session_id is not None:
            self._send(field(32, field(1, session_id)))

    def _send(self, message: bytes) -> None:
        if self._writer is not None and not self._closed:
            self._writer.write(proto.delimited(message))

    def close(self) -> None:
        self._closed = True
        self.active = False
        if self._writer is not None:
            self._writer.close()


def _describe(m: Message) -> str:
    if 1 in m:
        c = m.message(1)
        d = c.message(2)
        return f"configure features={c.int(1):#x} {d.str(2)} {d.str(1)} v{d.str(6)}"
    if 2 in m:
        return "set active"
    if 3 in m:
        return f"error {m.message(3).fields}"
    if 30 in m:
        return f"voice begin session={m.message(30).int(1)}"
    if 31 in m:
        return "voice heard"
    if 32 in m:
        return f"voice end session={m.message(32).int(1)}"
    if 40 in m:
        return "power " + ("on" if m.message(40).int(1) else "off")
    if 50 in m:
        v = m.message(50)
        return f"volume level={v.int(7, -1)} max={v.int(6, -1)} muted={v.int(8) != 0} player={v.str(3)}"
    return f"message fields {sorted(m.fields)}"

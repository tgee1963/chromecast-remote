"""Voice search: streams microphone audio to the TV, which does the listening and searching.

The app sends the search key, the TV answers with a session id, and the audio follows.
Recording starts right away, so words spoken before the TV answers aren't lost.
"""
from __future__ import annotations

import array
import asyncio
import enum
import shutil
import sys
import time

from . import log
from .remote import RemoteClient

SAMPLE_RATE = 8000  # the TV expects 16-bit mono PCM at this rate
CHUNK_SECONDS = 0.1
CHUNK_BYTES = int(SAMPLE_RATE * 2 * CHUNK_SECONDS)
TV_TIMEOUT = 4
MAX_LENGTH = 15
MAX_SILENCE = 4
RESULT_TIME = 3


class End(enum.Enum):
    DONE = enum.auto()
    CANCELLED = enum.auto()
    MIC_FAILED = enum.auto()
    TV_DID_NOT_ANSWER = enum.auto()


class MicrophoneError(Exception):
    pass


class Microphone:
    """The default microphone, recorded with PulseAudio/PipeWire's or ALSA's own tool."""

    COMMANDS = (
        ["parec", "--raw", "--format=s16le", f"--rate={SAMPLE_RATE}", "--channels=1",
         "--latency-msec=50", "--client-name=Cast Remote", "--stream-name=Voice search"],
        ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1"],
    )

    def __init__(self):
        self._process: asyncio.subprocess.Process | None = None

    async def start(self) -> None:
        command = next((c for c in self.COMMANDS if shutil.which(c[0])), None)
        if command is None:
            raise MicrophoneError("Install pulseaudio-utils or alsa-utils to use the microphone")
        self._process = await asyncio.create_subprocess_exec(
            *command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)

    async def read(self) -> bytes:
        try:
            return await asyncio.wait_for(self._process.stdout.readexactly(CHUNK_BYTES), 3)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError):
            raise MicrophoneError("The recorder gave no sound") from None

    async def stop(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        try:
            process.kill()
        except ProcessLookupError:
            pass
        await process.wait()


class VoiceSession:
    """on_listening, on_sent and on_ended(End) are called on the asyncio thread."""

    def __init__(self, remote: RemoteClient, microphone, on_listening, on_sent, on_ended):
        self._remote = remote
        self._mic = microphone
        self._on_listening = on_listening
        self._on_sent = on_sent
        self._on_ended = on_ended
        self._session_id: int | None = None
        self._finishing = False
        self._cancelled = False
        self._ended_by_tv = False
        self._heard_by_tv = False
        self._recorded = 0
        self._loudest = 0

    def finish(self) -> None:
        """The user is done talking: send what was recorded and let the TV act on it."""
        self._finishing = True

    def cancel(self) -> None:
        """Stop listening. A search that was already spoken carries on."""
        if not self._finishing:
            self._cancelled = True

    async def run(self) -> None:
        end = End.CANCELLED
        try:
            await self._mic.start()
            self._remote.start_voice(self)
            end = await self._stream()
        except (MicrophoneError, OSError) as e:
            log.add(f"microphone failed: {e}")
            end = End.MIC_FAILED
        finally:
            await self._mic.stop()
            self._remote.end_voice(self, self._session_id)
            self._on_ended(end)

    async def _stream(self) -> End:
        started = time.monotonic()
        pending = bytearray()
        announced = False
        while True:
            if self._cancelled or not self._remote.active:
                return End.CANCELLED
            if self._ended_by_tv:
                return End.DONE
            elapsed = time.monotonic() - started
            if self._session_id is None and elapsed > TV_TIMEOUT:
                return End.TV_DID_NOT_ANSWER
            if self._session_id is not None and not announced:
                announced = True
                self._on_listening()
            if elapsed > MAX_LENGTH or self._heard_by_tv:
                self._finishing = True
            if not self._finishing:
                chunk = await self._mic.read()
                pending += chunk
                self._measure(chunk)
            elif self._session_id is None:
                await asyncio.sleep(0.02)  # released early: hold the audio until the TV answers
            if self._session_id is None:
                continue
            for at in range(0, len(pending), CHUNK_BYTES):
                self._remote.send_voice(bytes(pending[at:at + CHUNK_BYTES]))
            pending.clear()
            if self._finishing:
                await self._mic.stop()
                log.add(f"app -> voice audio {self._recorded * 1000 // (2 * SAMPLE_RATE)} ms, "
                        f"loudest {self._loudest * 100 // 32768}%")
                self._on_sent()
                return await self._wait_for_tv()

    async def _wait_for_tv(self) -> End:
        """Ending the session straight after the last word makes the TV drop the search. Send
        silence, so it notices the end of speech, and give it time to act before closing."""
        started = time.monotonic()
        while not self._heard_by_tv and time.monotonic() - started < MAX_SILENCE:
            if self._ended_by_tv or not self._remote.active:
                return End.DONE
            self._remote.send_voice(bytes(CHUNK_BYTES))
            await asyncio.sleep(CHUNK_SECONDS)
        started = time.monotonic()
        while self._heard_by_tv and time.monotonic() - started < RESULT_TIME:
            if self._ended_by_tv or not self._remote.active:
                return End.DONE
            await asyncio.sleep(CHUNK_SECONDS)
        return End.DONE

    def _measure(self, pcm: bytes) -> None:
        self._recorded += len(pcm)
        samples = array.array("h", pcm)
        if sys.byteorder == "big":
            samples.byteswap()
        self._loudest = max(self._loudest, max(map(abs, samples), default=0))

    # Called by RemoteClient.

    def on_tv_ready(self, session_id: int) -> None:
        self._session_id = session_id

    def on_tv_heard(self) -> None:
        self._heard_by_tv = True

    def on_tv_ended(self) -> None:
        self._ended_by_tv = True

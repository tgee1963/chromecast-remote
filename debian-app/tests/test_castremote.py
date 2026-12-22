"""Run with:  python3 -m unittest discover -s tests"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_tv import FakeTv  # noqa: E402

from castremote import remote, updates, voice  # noqa: E402
from castremote.identity import Identity  # noqa: E402
from castremote.pairing import PairingClient, PairingError, WrongCode  # noqa: E402
from castremote.proto import Message, field  # noqa: E402


class Events(remote.Listener):
    def __init__(self):
        self.seen = asyncio.Queue()

    def on_connected(self):
        self.seen.put_nowait(("connected",))

    def on_volume(self, *v):
        self.seen.put_nowait(("volume", *v))

    def on_disconnected(self, error, rejected, dropped_early):
        self.seen.put_nowait(("disconnected", rejected, dropped_early))


class FakeMicrophone:
    def __init__(self, fail=False):
        self.fail = fail

    async def start(self):
        if self.fail:
            raise voice.MicrophoneError("none")

    async def read(self):
        await asyncio.sleep(0.01)
        return b"\x01\x02" * (voice.CHUNK_BYTES // 2)

    async def stop(self):
        pass


async def until(condition):
    for _ in range(300):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


class ProtoTest(unittest.TestCase):
    def test_round_trip(self):
        m = Message(field(1, 300) + field(2, "héllo") + field(31, field(1, 7)))
        self.assertEqual((m.int(1), m.str(2), m.message(31).int(1)), (300, "héllo", 7))

    def test_known_bytes(self):
        self.assertEqual(field(10, field(1, 24) + field(2, 1)).hex(), "520408181001")

    def test_cut_short(self):
        with self.assertRaises(ValueError):
            Message(b"\x0a\x05ab")


class UpdatesTest(unittest.TestCase):
    @staticmethod
    def release(tag, *assets, **extra):
        return {"tag_name": tag, "assets": [{"name": a, "browser_download_url": a} for a in assets], **extra}

    def test_only_debian_releases_count(self):
        releases = [self.release("v9.0.0", "CastRemote-9.0.0.apk"),
                    self.release("debian-v1.2.0", "a.deb"),
                    self.release("debian-v1.10.0", "b.deb"),
                    self.release("debian-v3.0.0", "c.deb", draft=True)]
        self.assertEqual(updates.newest(releases, "1.0.0"), ("1.10.0", "b.deb"))
        self.assertIsNone(updates.newest(releases, "1.10.0"))


class TvTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        folder = Path(self._temporary.name)
        self.identity = Identity(folder / "client")
        self.tv = FakeTv(folder / "tv")
        await self.tv.start()
        self.tv.know_client(self.identity)
        self.events = Events()
        self.client = None

    async def asyncTearDown(self):
        if self.client:
            self.client.close()
        self.tv.stop()

    async def pair(self):
        p = PairingClient("127.0.0.1", self.identity, "test", self.tv.pairing_port)
        await p.start()
        await p.finish(self.tv.code.lower())
        await p.close()

    async def connect(self):
        self.client = remote.RemoteClient("127.0.0.1", self.identity, self.events, self.tv.remote_port)
        self.task = asyncio.create_task(self.client.run())
        return await asyncio.wait_for(self.events.seen.get(), 5)

    async def test_private_key_is_private(self):
        self.assertEqual(self.identity._file.stat().st_mode & 0o777, 0o600)

    async def test_wrong_code_can_be_retyped(self):
        p = PairingClient("127.0.0.1", self.identity, "test", self.tv.pairing_port)
        await p.start()
        wrong = f"{int(self.tv.code[:2], 16) ^ 1:02X}{self.tv.code[2:]}"
        for code in ("12", "ZZZZZZ", wrong):
            with self.assertRaises(WrongCode):
                await p.finish(code)
        await p.finish(self.tv.code)
        self.assertIsNotNone(self.tv.trusted)
        await p.close()

    async def test_pairing_closed_by_tv(self):
        async def hang_up(_reader, writer):
            writer.close()
        server = await asyncio.start_server(hang_up, "127.0.0.1", 0, ssl=self.tv._context)
        p = PairingClient("127.0.0.1", self.identity, "test", server.sockets[0].getsockname()[1])
        with self.assertRaises((PairingError, OSError)):
            await p.start()
        server.close()

    async def test_unpaired_is_dropped_early(self):
        self.assertEqual((await self.connect())[::2], ("disconnected", True))

    async def test_nothing_listening(self):
        self.tv.stop()
        self.assertEqual(await self.connect(), ("disconnected", False, False))

    async def test_keys_links_and_volume(self):
        await self.pair()
        self.assertEqual(await self.connect(), ("connected",))
        self.assertEqual(await self.events.seen.get(), ("volume", 10, 25, False))
        self.client.send_key(remote.KEY_VOLUME_UP, remote.DOWN)
        self.client.send_key(remote.KEY_VOLUME_UP, remote.UP)
        self.client.launch_app("https://www.youtube.com")
        await until(lambda: self.tv.links)
        self.assertEqual(self.tv.keys, [(24, 1), (24, 2)])
        self.assertEqual(self.tv.pong, 42)
        self.assertEqual(self.tv.features, 0x26F & remote.WANTED_FEATURES)
        self.assertEqual(await self.events.seen.get(), ("volume", 11, 25, False))

    async def test_connection_lost(self):
        await self.pair()
        await self.connect()
        await self.events.seen.get()
        self.tv.connections[0].transport.abort()
        self.assertEqual((await asyncio.wait_for(self.events.seen.get(), 5))[::2], ("disconnected", False))

    async def talk(self, microphone, act):
        await self.pair()
        await self.connect()
        news = []
        session = voice.VoiceSession(self.client, microphone, lambda: news.append("listening"),
                                     lambda: news.append("sent"), news.append)
        task = asyncio.create_task(session.run())
        await act(session, news)
        await asyncio.wait_for(task, 10)
        return news

    async def test_voice(self):
        async def speak(session, news):
            await until(lambda: "listening" in news and len(self.tv.audio) > 5000)
            session.finish()
            await until(lambda: "sent" in news)
            session.on_tv_heard()
            session.on_tv_ended()
        news = await self.talk(FakeMicrophone(), speak)
        self.assertEqual(news, ["listening", "sent", voice.End.DONE])
        self.assertEqual(self.tv.keys, [(remote.KEY_SEARCH, remote.PRESS)])
        self.assertTrue(self.tv.audio.startswith(b"\x01\x02\x01\x02"))
        await until(lambda: self.tv.voice_ended)

    async def test_voice_without_microphone(self):
        async def nothing(_session, _news):
            pass
        self.assertEqual(await self.talk(FakeMicrophone(fail=True), nothing), [voice.End.MIC_FAILED])

    async def test_voice_cancelled(self):
        async def cancel(session, news):
            await until(lambda: "listening" in news)
            session.cancel()
        self.assertEqual((await self.talk(FakeMicrophone(), cancel))[-1], voice.End.CANCELLED)


if __name__ == "__main__":
    unittest.main()

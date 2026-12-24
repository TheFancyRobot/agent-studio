import asyncio
import os
import wave
from contextlib import asynccontextmanager

import pytest

from agent_studio.adapters import speech_profiles
from agent_studio.providers import synthesize, transcribe

pytest.importorskip("wyoming")
from wyoming.asr import Transcript, TranscriptChunk, TranscriptStart, TranscriptStop
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import Event, async_read_event, async_write_event

from agent_studio.wyoming import recognizer_available


@pytest.fixture(autouse=True)
def clear_speech_env(monkeypatch):
    for key in os.environ.copy():
        if key.startswith(("STUDIO_TTS_", "STUDIO_STT_")):
            monkeypatch.delenv(key)


@pytest.mark.parametrize(
    "address",
    [
        "server:1234",
        "localhost",
        "localhost:0",
        "127.0.0.1:1234/x",
        "user@localhost:3",
        "[::1]:1?secret",
    ],
)
def test_only_local_wyoming_ports(monkeypatch, address):
    monkeypatch.setenv("STUDIO_TTS_URL", f"wyoming://{address}")
    with pytest.raises(ValueError, match="loopback"):
        speech_profiles("TTS")


def test_local_defaults_and_no_keys(monkeypatch):
    monkeypatch.setenv("STUDIO_STT_PROFILES", "speech")
    url = "wyoming://[::1]:10300"
    monkeypatch.setenv("STUDIO_STT_SPEECH_URL", url)
    profile = speech_profiles("STT")["speech"]
    assert profile.environment("stt") == {"STUDIO_STT_URL": url}
    assert profile.identity()["provider"] == url
    monkeypatch.setenv("STUDIO_STT_SPEECH_KEY", "unused")
    with pytest.raises(ValueError, match="Wyoming"):
        speech_profiles("STT")


@asynccontextmanager
async def service(monkeypatch, handler):
    async def accept(reader, writer):
        try:
            await handler(reader, writer)
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(accept, "127.0.0.1", 0) as server:
        url = f"wyoming://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        for role in ("TTS", "STT"):
            monkeypatch.setenv(f"STUDIO_{role}_URL", url)
        async with asyncio.timeout(5):
            yield


@pytest.mark.parametrize(
    "reply",
    [
        b"HTTP/1.0 200 OK\r\n",
        b"[]\n",
        b"{}\n",
        b'{"type":"info","data_length":999999999}\n',
        b'{"type":"info","data":null}\n',
        Event(type="info", data={"tts": [{"name": "voice"}]}),
        Event(type="info", data={"asr": "whisper"}),
        Event(type="info", data={"asr": [None]}),
        Event(type="info", data={"asr": [{"name": "whisper", "installed": True, "models": []}]}),
        Event(
            type="info",
            data={
                "asr": [
                    {
                        "name": "whisper",
                        "installed": True,
                        "models": [{"name": "base", "installed": False}],
                    }
                ]
            },
        ),
    ],
)
async def test_describe_rejects_unusable_recognizers(monkeypatch, reply):
    requests = []

    async def respond(reader, writer):
        requests.append((await async_read_event(reader)).type)
        if isinstance(reply, bytes):
            writer.write(reply)
            await writer.drain()
        else:
            await async_write_event(reply, writer)
        await reader.read()

    async with service(monkeypatch, respond):
        assert not await recognizer_available(os.environ["STUDIO_STT_URL"])
    assert requests == ["describe"]


async def test_describe_times_out_on_silent_listener(monkeypatch):
    async def silent(reader, writer):
        await reader.read()

    async with service(monkeypatch, silent), asyncio.timeout(3):
        assert not await recognizer_available(os.environ["STUDIO_STT_URL"])


async def test_speech_round_trip(monkeypatch):
    requests = []
    frames = []
    pcm = b"\x01\x02" * 5000

    async def respond(reader, writer):
        request = await async_read_event(reader)
        requests.append((request.type, request.data))
        if request.type == "synthesize":
            for part in (
                AudioStart(22050, 2, 1),
                AudioChunk(22050, 2, 1, pcm[:5000]),
                AudioChunk(22050, 2, 1, pcm[5000:]),
                AudioStop(),
            ):
                await async_write_event(part.event(), writer)
        else:
            while (part := await async_read_event(reader)) is not None:
                frames.append(part)
                if part.type == "audio-stop":
                    break
            await async_write_event(TranscriptChunk("Thursday").event(), writer)
            await async_write_event(Transcript("Friday").event(), writer)

    monkeypatch.setenv("STUDIO_TTS_VOICE", "speaker")
    monkeypatch.setenv("STUDIO_STT_MODEL", "base")
    async with service(monkeypatch, respond):
        audio = await synthesize("Friday")
        with wave.open(audio) as wav:
            assert wav.getframerate() == 22050
            assert wav.readframes(wav.getnframes()) == pcm
        assert await transcribe(audio.getvalue()) == "Friday"
    assert requests == [
        ("synthesize", {"text": "Friday", "voice": {"name": "speaker"}}),
        ("transcribe", {"name": "base"}),
    ]
    assert [p.type for p in frames] == ["audio-start", "audio-chunk", "audio-chunk", "audio-stop"]
    assert frames[0].data["rate"] == 22050
    assert b"".join(p.payload or b"" for p in frames) == pcm


@pytest.mark.parametrize(
    "reply",
    [
        None,
        Event(type="error"),
        AudioStop().event(),
        AudioChunk(8000, 2, 1, b"ab").event(),
        b'{"type":"audio-chunk","payload_length":999999999}\n',
    ],
)
async def test_invalid_synthesis_never_plays_partial_audio(monkeypatch, reply):
    async def respond(reader, writer):
        await async_read_event(reader)
        await async_write_event(AudioStart(16000, 2, 1).event(), writer)
        if isinstance(reply, bytes):
            writer.write(reply)
            await writer.drain()
            await reader.read()
        elif reply:
            await async_write_event(reply, writer)

    async with service(monkeypatch, respond):
        with pytest.raises(ValueError, match="Wyoming"):
            await synthesize("Friday")


@pytest.mark.parametrize(
    "final",
    [None, b'{"type":"transcript","data":null}\n', "", "  ", "a" * 64001],
    ids=["missing", "malformed", "empty", "blank", "oversized"],
)
async def test_unusable_final_cannot_promote_partial(monkeypatch, tmp_path, final):
    async def respond(reader, writer):
        while (part := await async_read_event(reader)) is not None:
            if part.type == "audio-stop":
                await async_write_event(TranscriptStart().event(), writer)
                await async_write_event(TranscriptChunk("Thursday").event(), writer)
                if isinstance(final, bytes):
                    writer.write(final)
                    await writer.drain()
                elif final is not None:
                    await async_write_event(Transcript(final).event(), writer)
                    await async_write_event(TranscriptStop().event(), writer)
                return

    path = tmp_path / "reply.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "none"))
        wav.writeframes(b"\x00\x01" * 500)
    async with service(monkeypatch, respond):
        with pytest.raises(ValueError, match="Wyoming"):
            await transcribe(path.read_bytes())


async def test_cancellation_does_not_flush_a_stalled_upload(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from agent_studio.wyoming import exchange

    writer = Mock()
    writer.wait_closed = AsyncMock(side_effect=AssertionError("Flushing would block"))
    monkeypatch.setattr(asyncio, "open_connection", AsyncMock(return_value=(None, writer)))
    with pytest.raises(asyncio.CancelledError):
        async with exchange("wyoming://localhost:10300"):
            raise asyncio.CancelledError
    writer.transport.abort.assert_called_once()

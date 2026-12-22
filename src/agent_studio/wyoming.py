"""One local Wyoming TCP exchange per caller utterance or bot speech segment."""

import asyncio
import wave
from contextlib import asynccontextmanager
from io import BytesIO
from urllib.parse import urlsplit

from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop, wav_to_chunks
from wyoming.event import async_read_event, async_write_event
from wyoming.info import Describe, Info
from wyoming.tts import Synthesize, SynthesizeVoice


class _Response:
    """Bound the SDK's length-prefixed reads before it buffers the payload."""

    def __init__(self, reader):
        self.reader = reader
        self.remaining = 16 * 1024 * 1024

    async def readline(self):
        line = await self.reader.readline()
        self.remaining -= len(line)
        if self.remaining < 0:
            raise ValueError("Wyoming response too large")
        return line

    async def readexactly(self, size):
        if size > self.remaining:
            raise ValueError("Wyoming response too large")
        self.remaining -= size
        return await self.reader.readexactly(size)

    async def event(self):
        event = await async_read_event(self)
        if event is None or event.type == "error":
            raise ValueError("Wyoming speech request failed")
        return event


@asynccontextmanager
async def exchange(url):
    endpoint = urlsplit(url)
    async with asyncio.timeout(45):
        reader, writer = await asyncio.open_connection(endpoint.hostname, endpoint.port)
        try:
            yield _Response(reader), writer
            writer.close()
            await writer.wait_closed()
        except BaseException:
            # Flushing a stalled upload can outlive the timeout or mask cancellation.
            writer.transport.abort()
            raise


async def recognizer_available(url: str) -> bool:
    """Probe the default recognizer without sending any audio or requesting a model."""
    try:
        async with asyncio.timeout(2), exchange(url) as (response, writer):
            response.remaining = 256 * 1024
            await async_write_event(Describe().event(), writer)
            event = await response.event()
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        return False
    if not Info.is_type(event.type) or event.payload or not isinstance(event.data, dict):
        return False

    def installed(item):
        return (
            isinstance(item, dict)
            and item.get("installed") is True
            and isinstance(item.get("name"), str)
            and bool(item["name"].strip())
        )

    # Studio doesn't send select-program, so Wyoming uses the first ASR program.
    programs = event.data.get("asr")
    if not isinstance(programs, list) or not programs or not installed(programs[0]):
        return False
    models = programs[0].get("models")
    return isinstance(models, list) and any(map(installed, models))


async def synthesize(url, text, voice):
    request = Synthesize(text, voice=SynthesizeVoice(name=voice) if voice else None)
    async with exchange(url) as (response, writer):
        await async_write_event(request.event(), writer)
        start = await response.event()
        if not AudioStart.is_type(start.type):
            raise ValueError("Expected Wyoming audio-start")
        fmt = AudioStart.from_event(start)
        if fmt.width != 2 or fmt.channels != 1 or not 8000 <= fmt.rate <= 96000:
            raise ValueError("Expected 16-bit mono Wyoming audio at 8–96 kHz")
        audio = BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((1, 2, fmt.rate, 0, "NONE", "none"))
            while True:
                event = await response.event()
                if AudioStop.is_type(event.type) and wav.getnframes():
                    break
                if not AudioChunk.is_type(event.type):
                    raise ValueError("Expected Wyoming audio-chunk")
                chunk = AudioChunk.from_event(event)
                format_matches = (chunk.rate, chunk.width, chunk.channels) == (fmt.rate, 2, 1)
                if not format_matches or len(chunk.audio) % 2:
                    raise ValueError("Invalid Wyoming audio chunk")
                wav.writeframesraw(chunk.audio)
        audio.seek(0)
        return audio


async def transcribe(url, audio, model):
    async with exchange(url) as (response, writer):
        await async_write_event(Transcribe(name=model or None).event(), writer)
        with wave.open(BytesIO(audio)) as wav:
            for part in wav_to_chunks(wav, 4096, start_event=True, stop_event=True):
                await async_write_event(part.event(), writer)
        event = await response.event()
        while event.type in {"transcript-start", "transcript-chunk", "transcript-stop"}:
            event = await response.event()
        text = event.data.get("text") if isinstance(event.data, dict) else None
        if not Transcript.is_type(event.type) or not isinstance(text, str):
            raise ValueError("Expected final Wyoming transcript")
        # A bridge can report a failed recognition as an empty final transcript.
        if not text.strip() or len(text) > 64000:
            raise ValueError("Missing or oversized Wyoming transcript")
        return text

"""Vapi raw 24 kHz PCM transport, isolated in the voice worker."""

import asyncio
import base64
import json
import time
import wave
from uuid import uuid4

from pipecat.audio.utils import create_file_resampler, is_silence, mix_channels, pcm_to_wav
from pipecat.evals.client_transport import EvalClientRecorder
from websockets.asyncio.client import connect

from .providers import VAPI_RATE as RATE
from .providers import synthesize, transcribe
from .sdk import Event

FRAME = RATE * 2 // 50  # 20 ms mono PCM16.
QUIET = 0.8


class DirectSocket(connect):
    def process_redirect(self, exc):
        # Keep caller audio on the verified call endpoint.
        return exc


async def caller_audio(text):
    if isinstance(text, dict):
        pcm = base64.b64decode(text["pcm"], validate=True)
        return await create_file_resampler().resample(pcm, 16000, RATE)
    with wave.open(await synthesize(text), "rb") as wav:
        channels, width, rate, frames, *_ = wav.getparams()
        if width != 2 or not 8000 <= rate <= 96000 or not 0 < frames <= 60 * rate:
            raise ValueError("Expected up to 60 seconds of PCM16")
        pcm = wav.readframes(frames)
        if len(pcm) != frames * channels * width:
            raise ValueError("Truncated caller audio")
        audio = mix_channels(pcm, channels)
        return await create_file_resampler().resample(audio, rate, RATE)


class VapiSocket:
    def __init__(self, url, live, record_path):
        self.url, self.live, self.record_path = url, live, record_path
        self.recorder = EvalClientRecorder(RATE) if record_path else None
        self.socket = self.reader = None
        self.window = self.clip = None
        self.segment = self.started = None
        self.last_voice = 0
        self.changed = asyncio.Event()

    async def start(self):
        self.socket = await DirectSocket(
            self.url, proxy=None, compression=None, open_timeout=10, close_timeout=2, max_size=64000
        )
        self.reader = asyncio.create_task(self.receive())
        async for event in self.listen(greeting=True):
            return {"greeting": event.text if event else None}
        return None

    async def receive(self):
        total = 0
        try:
            async for packet in self.socket:
                if isinstance(packet, str):
                    if json.loads(packet).get("type") in {"error", "end-call", "hangup"}:
                        break
                    continue
                if not packet:
                    continue
                total += len(packet)
                if len(packet) % 2 or total > 2 * RATE * 1800:
                    raise ValueError("Invalid or excessive audio")
                if self.recorder:
                    self.recorder.add_bot(packet, RATE)
                if not is_silence(packet):
                    self.last_voice = time.monotonic()
                    if self.segment is not None:
                        self.started = self.started or self.last_voice
                        self.changed.set()
                if self.segment is not None and self.started:
                    if len(self.segment) + len(packet) > RATE * 2 * 60:
                        raise ValueError("Reply exceeds one minute")
                    self.segment.extend(packet)
            raise ConnectionError("Vapi call ended")
        finally:
            self.changed.set()

    async def close(self):
        if self.socket:
            # GPT-Live accepts binary frames only. Closing the socket ends the call.
            try:
                await self.socket.close()
            finally:
                self.reader.cancel()
                await asyncio.gather(self.reader, return_exceptions=True)
            if self.recorder:
                await self.recorder.write(self.record_path)

    async def interrupt(self, clip):
        if self.window and clip["window"] == self.window and self.clip is None:
            self.clip = clip
            self.changed.set()

    async def send(self, pcm):
        self.segment = self.started = None
        for offset in range(0, len(pcm), FRAME):
            if self.reader.done():
                self.reader.result()
            chunk = pcm[offset : offset + FRAME]
            await self.socket.send(chunk)
            if self.recorder:
                self.recorder.add_user(chunk, RATE)
            if offset + FRAME < len(pcm):
                await asyncio.sleep(0.02)

    async def turn(self, text):
        followup = None
        if isinstance(text, dict) and "interrupt" in text:
            followup = (await caller_audio(text["interrupt"]), text["after_ms"] / 1000)
            text = text["text"]
        pcm = await caller_audio(text)
        # Don't count a greeting or a delayed prompt as an answer.
        while (delay := self.last_voice + QUIET - time.monotonic()) > 0:
            if self.reader.done():
                self.reader.result()
            await asyncio.sleep(delay)
        await self.send(pcm)
        async for event in self.listen(followup=followup):
            yield event

    async def listen(self, *, greeting=False, followup=None):
        self.started, self.segment = None, bytearray()
        deadline = time.monotonic() + (3 if greeting else 60)
        silence_until = 0 if greeting else time.monotonic() + 1.2
        while True:
            self.changed.clear()
            if self.reader.done():
                self.reader.result()
            now = time.monotonic()
            if greeting and self.started:
                deadline = self.started + 30
            if now >= deadline:
                if greeting and not self.started:
                    self.segment = None
                    return
                raise TimeoutError("No complete spoken reply")
            wake = deadline
            # Send trailing silence so the remote detector can close the caller turn.
            if not self.started and now < silence_until:
                await self.socket.send(bytes(FRAME))
                wake = now + 0.02
            if self.started:
                gap = now - self.last_voice
                speaking = gap < 0.15
                if self.live and not greeting and speaking and not self.window:
                    self.window = uuid4().hex
                    yield {"window": self.window}
                if self.window and not speaking:
                    self.window = self.clip = None
                    yield {"window": None}
                if speaking:
                    wake = min(wake, self.last_voice + 0.15)
                    if followup:
                        wake = min(wake, self.started + followup[1])
                if speaking and (self.clip or (followup and now >= self.started + followup[1])):
                    data = {"status": "sent", "elapsed_ms": round((now - self.started) * 1000)}
                    if self.clip:
                        pcm = await caller_audio(self.clip)
                        data["duration_ms"] = self.clip["duration_ms"]
                    else:
                        pcm = followup[0]
                    self.window = self.clip = followup = None
                    await self.send(pcm[:FRAME])
                    yield Event(
                        kind="interruption", text="Caller interrupted during audio.", data=data
                    )
                    await asyncio.sleep(0.02)
                    await self.send(pcm[FRAME:])
                    # The interrupted speaker's tail is not a reply to the new turn.
                    while (delay := self.last_voice + 0.2 - time.monotonic()) > 0:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("No break after interruption")
                        await self.socket.send(bytes(FRAME))
                        await asyncio.sleep(min(delay, 0.02))
                    deadline = time.monotonic() + 60
                    silence_until = time.monotonic() + 1.2
                    self.segment = bytearray()
                    continue
                if gap >= QUIET:
                    audio, self.segment = self.segment, None
                    # Extended trailing silence can produce an empty macOS final transcript.
                    while len(audio) > FRAME and is_silence(audio[-FRAME:]):
                        del audio[-FRAME:]
                    try:
                        text = (await transcribe(pcm_to_wav(audio, RATE))).strip()
                        if not text:
                            raise ValueError("Missing final transcript")
                        reply = Event(kind="agent", text=text, data={"source": "audio"})
                    except Exception:
                        if not greeting:
                            raise
                        # An ungraded greeting must never consume the caller's turn.
                        yield None
                        return
                    yield reply
                    if not followup:
                        return
                    await self.send(followup[0])
                    yield Event(
                        kind="interruption",
                        text="Sent as a regular turn.",
                        data={"status": "missed"},
                    )
                    followup = None
                    deadline = time.monotonic() + 60
                    silence_until = time.monotonic() + 1.2
                    self.segment = bytearray()
                    continue
                wake = min(wake, self.last_voice + QUIET)
            try:
                await asyncio.wait_for(self.changed.wait(), wake - time.monotonic())
            except TimeoutError:
                pass

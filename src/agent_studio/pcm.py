"""PCM audio transports, isolated in the voice worker."""

import asyncio
import base64
import json
import math
import random
import sys
import time
import wave
from array import array
from importlib.metadata import version
from uuid import uuid4

from pipecat.audio.utils import create_file_resampler, is_silence, mix_channels, pcm_to_wav
from pipecat.evals.client_transport import EvalClientRecorder
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedOK

from . import deepgram, elevenlabs
from .providers import synthesize, transcribe
from .realtime import Realtime
from .schema import AcousticCondition
from .sdk import Event
from .verification import VOICE_TIMING_CLOCK, VOICE_TIMING_DEFINITION

QUIET = 0.8


class DirectSocket(connect):
    def process_redirect(self, exc):
        # Keep caller audio on the verified call endpoint.
        return exc


async def caller_audio(text, output_rate):
    if isinstance(text, dict):
        pcm = base64.b64decode(text["pcm"], validate=True)
        return await create_file_resampler().resample(pcm, 16000, output_rate)
    with wave.open(await synthesize(text), "rb") as wav:
        channels, width, rate, frames, *_ = wav.getparams()
        if width != 2 or not 8000 <= rate <= 96000 or not 0 < frames <= 60 * rate:
            raise ValueError("Expected up to 60 seconds of PCM16")
        pcm = wav.readframes(frames)
        if len(pcm) != frames * channels * width:
            raise ValueError("Truncated caller audio")
        audio = mix_channels(pcm, channels)
        return await create_file_resampler().resample(audio, rate, output_rate)


def apply_acoustics(pcm, rate, condition):
    if condition is None or condition.fixture == "quiet":
        return pcm
    samples = array("h", pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    if condition.fixture == "noise":
        rng = random.Random(condition.seed)
        for i, sample in enumerate(samples):
            noise = int(rng.random() * 2401) - 1200
            samples[i] = max(-32768, min(32767, sample + noise))
    else:
        high = math.exp(-2 * math.pi * 300 / rate)
        low = 1 - math.exp(-2 * math.pi * 3400 / rate)
        previous = filtered = output = 0
        for i, sample in enumerate(samples):
            filtered = high * (filtered + sample - previous)
            output += low * (filtered - output)
            samples[i] = max(-32768, min(32767, round(output)))
            previous = sample
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()


class PcmSocket:
    def __init__(
        self,
        url,
        live,
        record_path,
        rate,
        expect_greeting=False,
        key="",
        settings=None,
        *,
        eleven=False,
        acoustics=None,
    ):
        self.rate = rate
        self.acoustics = AcousticCondition.model_validate(acoustics) if acoustics else None
        self.frame = rate * 2 // 50  # 20 ms of mono PCM16.
        self.key = key
        self.livekit = settings if settings and settings["type"] == "livekit" else None
        self.retell = settings if settings and settings["type"] == "retell" else None
        vapi = settings and settings["type"] == "vapi"
        self.settings = None if self.livekit or self.retell or vapi else settings
        # Vapi can wait for more quiet audio after a spoken number.
        self.trailing_silence = 3.5 if vapi else 1.2
        self.realtime = (
            Realtime(self) if settings and settings["type"] == "session.update" else None
        )
        self.eleven = eleven
        self.close_window = False
        self.eleven_first = None
        self.eleven_pending = None
        self.url, self.live, self.record_path = url, live, record_path
        self.expect_greeting = expect_greeting
        self.recorder = EvalClientRecorder(self.rate) if record_path else None
        self.recorded_bot_end = self.reply_audio_offset = None
        self.chapter_tracks = None
        self.chapter_gap = None
        if self.recorder and version("pipecat-ai") == "1.19.0":
            bot = getattr(getattr(self.recorder, "_bot", None), "_chunks", None)
            user = getattr(getattr(self.recorder, "_user", None), "_chunks", None)
            gap = getattr(self.recorder, "GAP_S", None)
            if isinstance(bot, list) and isinstance(user, list) and isinstance(gap, (int, float)):
                self.chapter_tracks = bot, user
                self.chapter_gap = gap
        self.recorded_bot_frames = 0
        self.socket = self.reader = None
        self.window = self.clip = None
        self.segment = self.started = None
        self.caller_end = self.caller_prepare_ms = None
        self.last_voice = 0
        self.settling = self.ambiguous = False
        self.audio_done = self.awaiting_old_end = False
        self.overlap_until = None
        self.changed = asyncio.Event()

    async def start_websocket(self):
        scheme = "Token " if self.settings and not self.realtime else "Bearer "
        self.socket = await DirectSocket(
            self.url,
            additional_headers={"Authorization": scheme + self.key} if self.key else None,
            proxy=None,
            compression=None,
            open_timeout=10,
            close_timeout=2,
            max_size=512000 if self.realtime else 256000 if self.eleven else 64000,
        )
        if self.realtime:
            await self.realtime.configure()
        elif self.settings:
            await deepgram.configure(self.socket, self.settings)
        elif self.eleven:
            await elevenlabs.configure(self.socket)

    async def start(self, sip_joined=None):
        if self.livekit:
            from .livekit_audio import LiveKitAudio

            self.socket = LiveKitAudio(
                self.livekit["agent"],
                self.rate,
                self.livekit["sip_call"],
                self.livekit.get("carrier_attributes"),
                twilio_elastic=self.livekit.get("twilio_elastic", False),
            )
            await self.socket.start(self.url, self.key)
            if self.livekit["sip_call"] and sip_joined:
                # Bind cancellation before a potentially long wait for the greeting.
                sip_joined(self.socket.room.remote_participants[self.socket.agent].sid)
        elif self.retell:
            from .retell_audio import RetellAudio

            self.socket = RetellAudio(self.retell["relay"])
            await self.socket.start(self.retell["call_id"], self.key)
        else:
            await self.start_websocket()
        self.reader = asyncio.create_task(self.receive())
        if self.expect_greeting:
            async for event in self.listen(greeting=True):
                return {"greeting": event.text if event else None}
        return None

    def finish_audio(self):
        if self.awaiting_old_end:
            # Deepgram has no turn IDs. Reserve the first marker even after a pause.
            self.awaiting_old_end = self.settling = False
            self.ambiguous = True
            if self.started:
                self.overlap_until = time.monotonic() + QUIET
        elif self.segment is not None and self.started and self.overlap_until is None:
            self.audio_done = True
        self.changed.set()

    def record_bot(self, packet):
        self.recorder.add_bot(packet, self.rate)
        if self.chapter_tracks is None:
            return None
        bot, user = self.chapter_tracks
        try:
            observed, recorded = bot[-1]
            if recorded != packet:
                self.chapter_tracks = None
                return None
            if self.recorded_bot_end is None:
                origin = min(observed, user[0][0]) if user else observed
                self.recorded_bot_frames = int((observed - origin) * self.rate)
            # shortcut: use the pinned recorder's timestamps and layout until it exposes positions.
            elif observed - self.recorded_bot_end > self.chapter_gap:
                self.recorded_bot_frames += int((observed - self.recorded_bot_end) * self.rate)
            frames = len(packet) // 2
            offset = round(self.recorded_bot_frames * 1000 / self.rate)
            self.recorded_bot_end = (
                max(observed, self.recorded_bot_end or observed) + frames / self.rate
            )
        except (IndexError, TypeError, ValueError, OverflowError):
            self.chapter_tracks = None
            return None
        self.recorded_bot_frames += frames
        return offset

    async def receive(self):
        total = 0
        try:
            source = self.socket
            if self.realtime:
                source = self.realtime.packets()
            elif self.settings:
                source = deepgram.packets(self)
            elif self.eleven:
                source = elevenlabs.packets(self)
            async for packet in source:
                if isinstance(packet, str):
                    kind = json.loads(packet).get("type")
                    if kind == "error":
                        raise ConnectionError("Voice call failed")
                    if kind in {"end-call", "hangup"}:
                        return
                    continue
                if not packet:
                    continue
                total += len(packet)
                if len(packet) % 2 or total > 2 * self.rate * 1800:
                    raise ValueError("Invalid or excessive audio")
                offset = self.record_bot(packet) if self.recorder else None
                if self.audio_done and self.segment is not None:
                    continue
                if not is_silence(packet):
                    if self.overlap_until is not None:
                        self.segment.clear()
                        self.started = self.overlap_until = None
                    now = time.monotonic()
                    if self.settling or (self.ambiguous and self.started is None):
                        # PCM has no turn IDs. Keep possible overlap until a clear break.
                        if now - self.last_voice >= 0.2:
                            self.segment.clear()
                            self.started = None
                            self.settling = self.ambiguous = False
                        else:
                            self.ambiguous = True
                    self.last_voice = now
                    if self.segment is not None:
                        if self.started is None:
                            self.started = self.last_voice
                            self.reply_audio_offset = offset
                        self.changed.set()
                if self.segment is not None and self.started:
                    if len(self.segment) + len(packet) > self.rate * 2 * 60:
                        raise ValueError("Reply exceeds one minute")
                    self.segment.extend(packet)
        finally:
            self.changed.set()

    async def close(self):
        if self.socket:
            # Close the socket without sending a text control frame.
            try:
                await self.socket.close()
            finally:
                if self.reader:
                    self.reader.cancel()
                    await asyncio.gather(self.reader, return_exceptions=True)
            if self.recorder:
                await self.recorder.write(self.record_path)

    async def interrupt(self, clip):
        if self.window and clip["window"] == self.window and self.clip is None:
            self.clip = clip
            self.changed.set()

    async def send_audio(self, chunk):
        if self.realtime:
            await self.realtime.send(
                "input_audio_buffer.append", audio=base64.b64encode(chunk).decode()
            )
            return
        if self.eleven:
            chunk = json.dumps({"user_audio_chunk": base64.b64encode(chunk).decode()})
        await self.socket.send(chunk)
        self.last_sent = asyncio.get_running_loop().time()

    async def send(self, pcm, *, interrupt=False, prepare_ms=None):
        if self.realtime:
            if interrupt:
                await self.realtime.interrupt()
            # A manual Realtime commit requires at least 100 ms of input.
            pcm = pcm.ljust(self.rate // 5, b"\0")
        # The peer can answer before the caller's send coroutine resumes.
        self.started, self.segment = None, bytearray()
        self.caller_end = None
        self.caller_prepare_ms = prepare_ms
        self.eleven_first = None
        self.eleven_pending = None
        self.awaiting_old_end = interrupt and bool(self.settings) and not self.realtime
        self.overlap_until = None
        self.settling = interrupt and not self.realtime
        self.ambiguous = self.audio_done = False
        for offset in range(0, len(pcm), self.frame):
            if self.reader.done():
                self.reader.result()
                raise ConnectionError("Voice call ended during send")
            chunk = pcm[offset : offset + self.frame]
            await self.send_audio(chunk)
            if self.recorder:
                self.recorder.add_user(chunk, self.rate)
            if not self.retell and offset + self.frame < len(pcm):
                await asyncio.sleep(0.02)
        self.caller_end = time.monotonic()
        if self.realtime:
            await self.realtime.commit()

    async def prepare_caller(self, text):
        pcm = await caller_audio(text, self.rate)
        return apply_acoustics(pcm, self.rate, self.acoustics)

    async def turn(self, text):
        followup = None
        if isinstance(text, dict) and "interrupt" in text:
            followup = (await self.prepare_caller(text["interrupt"]), text["after_ms"] / 1000)
            text = text["text"]
        prepared_at = time.monotonic()
        pcm = await self.prepare_caller(text)
        prepare_ms = round((time.monotonic() - prepared_at) * 1000)
        # Don't count a greeting or a delayed prompt as an answer.
        while (delay := self.last_voice + QUIET - time.monotonic()) > 0:
            if self.reader.done():
                self.reader.result()
            await asyncio.sleep(delay)
        await self.send(pcm, prepare_ms=prepare_ms)
        async for event in self.listen(followup=followup):
            yield event

    async def listen(self, *, greeting=False, followup=None):
        deferred = None
        if greeting:
            self.segment = bytearray()
        deadline = time.monotonic() + (10 if greeting else 60)
        silence_until = 0 if greeting else time.monotonic() + self.trailing_silence
        next_silence = 0
        while True:
            self.changed.clear()
            if self.close_window:
                self.close_window = False
                yield {"window": None}
                continue
            prepared = None
            if self.realtime and self.clip:
                prepared = await caller_audio(self.clip, self.rate)
            ended = self.reader.done()
            if ended:
                self.reader.result()
                if not self.started:
                    raise ConnectionError("Voice call ended before speech")
            now = time.monotonic()
            if greeting and self.started:
                deadline = self.started + 30
            if not ended and now >= deadline:
                raise TimeoutError("No complete spoken reply")
            wake = deadline
            # Unmarked audio may still be the interrupted reply. Let the detector close
            # the caller turn and allow one quiet interval for a distinct response.
            tail = self.ambiguous and self.settling and not (ended or self.settings or self.eleven)
            # ElevenLabs needs input frames to advance playback through the completion event.
            if (not ended and self.eleven_pending is not None) or (
                not self.realtime
                and not self.retell
                and (not self.started or tail)
                and now < silence_until
            ):
                if now >= next_silence:
                    try:
                        await self.send_audio(bytes(self.frame))
                    except ConnectionClosedOK:
                        # The close may reach the sender before the reader drains the final reply.
                        await self.reader
                        continue
                    next_silence = time.monotonic() + 0.02
                wake = next_silence
            if tail and now < silence_until + QUIET:
                wake = min(wake, silence_until + QUIET)
            elif self.started:
                if self.overlap_until is not None:
                    if ended or now >= self.overlap_until:
                        self.audio_done = True
                        self.overlap_until = None
                    else:
                        wake = min(wake, self.overlap_until)
                if ended and self.eleven_pending is not None:
                    raise ConnectionError("ElevenLabs ended before completing the reply")
                if self.settings and ended and not self.audio_done:
                    raise ConnectionError("Voice session ended before completing the reply")
                gap = QUIET if ended or self.audio_done else now - self.last_voice
                speaking = gap < 0.15 and not self.ambiguous and not self.awaiting_old_end
                if self.realtime and not ended and (self.live or followup):
                    speaking = deferred is None and now < self.realtime.play_until
                    if speaking:
                        wake = min(wake, self.realtime.play_until)
                        gap = 0
                    elif self.clip:
                        # The window expired during delivery. Preserve both completed replies.
                        deferred = prepared, self.clip["duration_ms"]
                        self.window = self.clip = None
                if self.live and not greeting and speaking and not self.window:
                    self.window = uuid4().hex
                    yield {"window": self.window}
                    if self.realtime:
                        continue
                if self.window and not speaking:
                    self.window = self.clip = None
                    yield {"window": None}
                if speaking:
                    if not self.realtime:
                        wake = min(wake, self.last_voice + 0.15)
                    if followup:
                        wake = min(wake, self.started + followup[1])
                if speaking and (self.clip or (followup and now >= self.started + followup[1])):
                    data = {"status": "sent", "elapsed_ms": round((now - self.started) * 1000)}
                    if self.clip:
                        pcm = (
                            prepared if self.realtime else await caller_audio(self.clip, self.rate)
                        )
                        data["duration_ms"] = self.clip["duration_ms"]
                    else:
                        pcm = followup[0]
                    self.window = self.clip = followup = None
                    await self.send(pcm, interrupt=True)
                    deadline = time.monotonic() + 60
                    silence_until = time.monotonic() + self.trailing_silence
                    yield Event(
                        kind="interruption", text="Caller interrupted during audio.", data=data
                    )
                    continue
                if (
                    gap >= QUIET
                    and self.eleven_pending is None
                    and (not self.settings or self.audio_done)
                ):
                    audio, self.segment = self.segment, None
                    self.settling = False
                    # Extended trailing silence can produce an empty macOS final transcript.
                    while len(audio) > self.frame and is_silence(audio[-self.frame :]):
                        del audio[-self.frame :]
                    first, last = self.started, self.last_voice
                    caller_end, caller_prepare_ms = self.caller_end, self.caller_prepare_ms
                    audio_offset = self.reply_audio_offset
                    try:
                        wav = pcm_to_wav(audio, self.rate)
                        recognize_at = time.monotonic()
                        text = (await transcribe(wav)).strip()
                        if self.segment is not None:
                            continue  # A provider interruption replaced this segment during recognition.
                        if not text:
                            raise ValueError("Missing final transcript")
                        data = {"source": "audio"}
                        if not greeting and audio_offset is not None:
                            data["recording_offset_ms"] = audio_offset
                        if not greeting and caller_end is not None:
                            data["voice_timing"] = {
                                "definition": VOICE_TIMING_DEFINITION,
                                "clock": VOICE_TIMING_CLOCK,
                                "caller_prepare_ms": caller_prepare_ms,
                                "caller_end_to_first_audio_ms": (
                                    round((first - caller_end) * 1000)
                                    if first >= caller_end
                                    else None
                                ),
                                "reply_packet_span_ms": round((last - first) * 1000),
                                "reply_end_to_recognition_ms": round((recognize_at - last) * 1000),
                                "recognition_ms": round((time.monotonic() - recognize_at) * 1000),
                            }
                        reply = Event(kind="agent", text=text, data=data)
                    except Exception:
                        if self.segment is not None:
                            continue
                        if self.reader.done():
                            self.reader.result()
                        if self.ambiguous:
                            yield Event(
                                kind="interruption",
                                text="Overlapping speech could not be transcribed.",
                                data={"status": "ambiguous"},
                            )
                            return
                        if not greeting:
                            raise
                        # An ungraded greeting must never consume the caller's turn.
                        yield None
                        return
                    # A provider error can arrive while the final audio is being transcribed.
                    if self.reader.done():
                        self.reader.result()
                    if self.ambiguous:
                        yield Event(
                            kind="interruption",
                            name="Unverified transcript",
                            text="Cannot separate the interrupted speech from the reply.",
                            data={"status": "ambiguous", "transcript": text},
                        )
                        return
                    yield reply
                    missed = {"status": "missed"}
                    if deferred:
                        audio, missed["duration_ms"] = deferred
                        deferred = None
                    elif followup:
                        audio = followup[0]
                    else:
                        return
                    await self.send(audio)
                    yield Event(
                        kind="interruption",
                        text="Sent as a regular turn.",
                        data=missed,
                    )
                    followup = None
                    deadline = time.monotonic() + 60
                    silence_until = time.monotonic() + self.trailing_silence
                    continue
                if not self.settings and self.eleven_pending is None:
                    wake = min(wake, self.last_voice + QUIET)
            try:
                await asyncio.wait_for(self.changed.wait(), wake - time.monotonic())
            except TimeoutError:
                pass

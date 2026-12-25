"""Observe one Pipecat 1.19.0 speech reply before transport gap filling."""

import asyncio
import wave
from array import array
from hashlib import sha256
from io import BytesIO
from time import monotonic

from pipecat.audio.utils import is_silence
from pipecat.evals.serializer import EVAL_STT_SAMPLE_RATE, EvalClientSerializer
from pipecat.frames.frames import (
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    TTSStoppedFrame,
)


def _samples(pcm):
    # The harness inserts zero samples between packets and around the recognition clip.
    return array("h", filter(None, memoryview(pcm).cast("h")))


class ReplyPackets(EvalClientSerializer):
    active = False
    audio = None

    def begin(self, overlap):
        self.active = not overlap
        self.audio = sha256()
        self.draining = False
        self.caller_end = self.first = None

    def observe(self, output):
        @output.event_handler("on_before_push_frame")
        async def queued(_, frame):
            if isinstance(frame, InterruptionFrame):
                self.active = False
            elif isinstance(frame, TTSStoppedFrame):
                self.draining = bool(output._pending)

        # Pipecat pushes the paced frame even when the socket write failed.
        send = output._session.send

        async def observed(message):
            turn = self.audio
            final = (
                self.active
                and self.draining
                and asyncio.current_task() is output._send_task
                and not output._pending
            )
            sent = await send(message)
            if turn is not self.audio:
                return sent
            if not sent:
                self.active = False
            elif final and self.active and self.draining:
                self.caller_end = monotonic()
                self.draining = False
            return sent

        output._session.send = observed

    async def _resample(self, audio, in_rate):
        # The filter can carry speech into a silent packet. Time the original samples.
        converted = await super()._resample(audio, in_rate)
        self._wire_silent = bool(is_silence(audio))
        return converted

    async def deserialize(self, data):
        turn = self.audio
        arrived = monotonic()
        self._wire_silent = None
        frames = await super().deserialize(data)
        if turn is not self.audio:
            return frames
        for frame in frames:
            if (
                isinstance(frame, InputTransportMessageFrame)
                and frame.message.get("type") == "bot-interrupted"
            ):
                self.active = False
            if not self.active or not isinstance(frame, InputAudioRawFrame):
                continue
            if not frame.audio:
                if self._wire_silent is False:
                    self.active = False
                continue
            if frame.sample_rate != EVAL_STT_SAMPLE_RATE or len(frame.audio) % 2:
                self.active = False
                continue
            self.audio.update(_samples(frame.audio))
            silent = is_silence(frame.audio) if self._wire_silent is None else self._wire_silent
            if not silent:
                if self.first is None:
                    self.first = arrived
                self.last = arrived
        return frames

    def timing(self, wav, start):
        if not self.active or self.first is None or self.last > start:
            return {}
        self.active = False
        with wave.open(BytesIO(wav)) as clip:
            pcm = clip.readframes(clip.getnframes())
        if self.audio.digest() != sha256(_samples(pcm)).digest():
            return {}
        return {
            "caller_end_to_first_audio_ms": (
                round((self.first - self.caller_end) * 1000)
                if self.caller_end is not None and self.caller_end <= self.first
                else None
            ),
            "reply_packet_span_ms": round((self.last - self.first) * 1000),
            "reply_end_to_recognition_ms": round((start - self.last) * 1000),
        }

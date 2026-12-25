"""Observe one Pipecat 1.19.0 speech reply before transport gap filling."""

import wave
from array import array
from hashlib import sha256
from io import BytesIO
from time import monotonic

from pipecat.audio.utils import is_silence
from pipecat.evals.serializer import EVAL_STT_SAMPLE_RATE, EvalClientSerializer
from pipecat.frames.frames import (
    InputAudioRawFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    TTSStoppedFrame,
)


def _samples(pcm):
    # The harness inserts zero samples between packets and around the recognition clip.
    return array("h", filter(None, memoryview(pcm).cast("h")))


class ReplyPackets(EvalClientSerializer):
    active = False

    def begin(self, overlap):
        self.active = not overlap
        self.audio = sha256()
        self.draining = False
        self.caller_end = self.first = None

    async def sent(self, output, frame):
        if not self.active:
            return
        if isinstance(frame, InterruptionFrame):
            self.active = False
        elif isinstance(frame, TTSStoppedFrame):
            # The clip is queued. Only the paced output can confirm the final send.
            self.draining = bool(output._pending)
        elif self.draining and isinstance(frame, OutputAudioRawFrame) and not output._pending:
            self.caller_end = monotonic()
            self.draining = False

    async def deserialize(self, data):
        arrived = monotonic()
        frames = await super().deserialize(data)
        for frame in frames:
            if not self.active or not isinstance(frame, InputAudioRawFrame) or not frame.audio:
                continue
            if frame.sample_rate != EVAL_STT_SAMPLE_RATE or len(frame.audio) % 2:
                self.active = False
                continue
            self.audio.update(_samples(frame.audio))
            if not is_silence(frame.audio):
                if self.first is None:
                    self.first = arrived
                self.last = arrived
        return frames

    def timing(self, wav, start):
        if not self.active or self.first is None:
            return {}
        self.active = False
        if self.last > start:
            return {}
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

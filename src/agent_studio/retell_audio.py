"""A single Retell WebRTC gateway session inside the isolated PCM worker."""

import asyncio
import ipaddress
import json
import re
import time
from contextlib import suppress
from fractions import Fraction

import httpx
from aiortc import (
    AudioStreamTrack,
    RTCBundlePolicy,
    RTCConfiguration,
    RTCIceServer,
    RTCIceTransportPolicy,
    RTCPeerConnection,
    RTCSessionDescription,
)
from aiortc.sdp import SessionDescription, candidate_from_sdp
from av import AudioFrame, AudioResampler

from .providers import HOSTED_ID, bounded_json

RATE = 48000
SAMPLES = RATE // 50


class Caller(AudioStreamTrack):
    def __init__(self):
        super().__init__()
        self.pending = asyncio.Queue(maxsize=1)
        self.pts = 0
        self.due = 0

    async def recv(self):
        # The encoder pulls one frame every 20 ms, including while the caller is quiet.
        await asyncio.sleep(max(0, self.due - time.monotonic()))
        self.due = max(self.due, time.monotonic() - 0.02) + 0.02
        chunk = self.pending.get_nowait() if not self.pending.empty() else b""
        frame = AudioFrame(format="s16", layout="mono", samples=SAMPLES)
        frame.planes[0].update(chunk.ljust(SAMPLES * 2, b"\0"))
        frame.sample_rate = RATE
        frame.time_base = Fraction(1, RATE)
        frame.pts = self.pts
        self.pts += SAMPLES
        return frame


def check_answer(sdp):
    if not isinstance(sdp, str):
        raise TypeError("Missing gateway answer")
    # Keep the original RTCP mux attributes when dropping TCP fallbacks.
    sdp = (
        "\r\n".join(
            line
            for line in sdp.splitlines()
            if not line.startswith("a=candidate:")
            or candidate_from_sdp(line.removeprefix("a=candidate:")).protocol.lower() == "udp"
        )
        + "\r\n"
    )
    media = SessionDescription.parse(sdp).media
    if [m.kind for m in media] != ["audio", "application"]:
        raise ValueError("Expected one audio track and the control channel")
    # Only the authenticated gateway supplies media candidates. Never resolve names or join a LAN.
    candidates = [c for section in media for c in section.ice_candidates]
    if not 1 <= len(candidates) <= 32:
        raise ValueError("Expected public UDP media")
    for candidate in candidates:
        addr = ipaddress.ip_address(candidate.ip)
        if not addr.is_global or addr.is_multicast or not 1 <= candidate.port <= 65535:
            raise ValueError("Expected public UDP media")
    return sdp


def relay_offer(sdp):
    # Never send interface addresses to the gateway, even if gathering changes.
    media = SessionDescription.parse(sdp).media
    candidates = [c for section in media for c in section.ice_candidates]
    if not candidates or any(
        c.type != "relay" or c.relatedAddress not in (None, "0.0.0.0", "::") for c in candidates
    ):
        raise ValueError("Expected relay candidates only")
    return sdp


class RetellAudio:
    def __init__(self, relay):
        self.pc = RTCPeerConnection(
            RTCConfiguration(
                iceServers=[RTCIceServer(**relay)],
                iceTransportPolicy=RTCIceTransportPolicy.RELAY,
                bundlePolicy=RTCBundlePolicy.MAX_BUNDLE,
            )
        )
        self.caller = Caller()
        self.ready = asyncio.Event()
        self.frames = asyncio.Queue(maxsize=150)
        self.reader = None
        self.ended = self.failed = False
        self.client = self.session = None

    def finish(self, failed=True):
        if self.ended:
            return
        self.failed = failed
        self.ended = True
        self.ready.set()
        if not self.frames.full():
            self.frames.put_nowait(None)

    async def read(self, track):
        resampler = AudioResampler(format="s16", layout="mono", rate=RATE)
        try:
            while not self.ended:
                frame = await track.recv()
                for mono in resampler.resample(frame):
                    self.frames.put_nowait(bytes(mono.planes[0])[: mono.samples * 2])
        finally:
            self.finish()

    async def start(self, call_id, token):
        if not re.fullmatch(HOSTED_ID, call_id):
            raise ValueError("Invalid gateway call")
        pc = self.pc
        pc.addTrack(self.caller)
        control = pc.createDataChannel("control")

        @control.on("message")
        def message(data):
            if not isinstance(data, str) or len(data) > 4096:
                return
            with suppress(ValueError, RecursionError):
                frame = json.loads(data)
                if (
                    isinstance(frame, dict)
                    and frame.get("type") == "status"
                    and frame.get("state") in ("ended", "replaced")
                ):
                    self.finish(frame["state"] != "ended")

        @pc.on("track")
        def track_received(track):
            if self.reader or track.kind != "audio":
                self.finish()
            else:
                self.reader = asyncio.create_task(self.read(track))

        @pc.on("connectionstatechange")
        def state_changed():
            if pc.connectionState == "connected":
                self.ready.set()
            elif pc.connectionState in ("failed", "closed"):
                self.finish()

        offer = await pc.createOffer()
        await pc.setLocalDescription(offer)
        self.client = httpx.AsyncClient(
            base_url="https://api.retellai.com",
            headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"},
            timeout=10,
            trust_env=False,
        )
        path = f"/webrtc-proxy/{call_id}/v1/webrtc/sessions"
        async with self.client.stream(
            "POST", path, json={"identity": "client", "sdp": relay_offer(pc.localDescription.sdp)}
        ) as response:
            response.raise_for_status()
            answer = await bounded_json(response, 65536)
        session = answer.get("session_id") if isinstance(answer, dict) else None
        if not isinstance(session, str) or not re.fullmatch(HOSTED_ID, session):
            raise ValueError("Invalid gateway session")
        self.session = path + "/" + session
        sdp = check_answer(answer.get("sdp"))
        await pc.setRemoteDescription(RTCSessionDescription(type="answer", sdp=sdp))
        await asyncio.wait_for(self.ready.wait(), 15)
        if self.ended or not self.reader:
            raise ConnectionError("Retell gateway did not connect")

    async def send(self, chunk):
        if self.ended:
            raise ConnectionError("Retell gateway disconnected")
        await asyncio.wait_for(self.caller.pending.put(chunk), 1)

    async def __aiter__(self):
        while not self.failed:
            if self.ended and self.frames.empty():
                return
            if (packet := await self.frames.get()) is None:
                if not self.failed:
                    return
                break
            yield packet
        raise ConnectionError("Retell gateway disconnected")

    async def close(self):
        self.finish()
        if self.reader:
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
        try:
            if self.session:
                # The parent checks the call and stops any remaining active session.
                with suppress(httpx.HTTPError, TimeoutError):
                    async with asyncio.timeout(1.5):
                        await self.client.delete(self.session)
        finally:
            if self.client:
                await self.client.aclose()
            await self.pc.close()

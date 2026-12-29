"""A single caller and one named microphone in a private LiveKit room."""

import asyncio
from contextlib import AsyncExitStack

from livekit import rtc

from .sip import matches_sip

MIC = rtc.TrackSource.SOURCE_MICROPHONE


class LiveKitAudio:
    def __init__(
        self, agent, rate, sip_call=None, carrier_attributes=None, *, twilio_elastic=False
    ):
        self.twilio_elastic = twilio_elastic
        self.carrier_attributes = carrier_attributes or {}
        self.sip_call = sip_call
        self.agent = agent
        self.rate = rate
        self.room = rtc.Room()
        self.source = rtc.AudioSource(rate, 1)
        self.publication = self.stream = self.pump = None
        self.ready = asyncio.Event()
        self.failed = False
        self.frames = asyncio.Queue(maxsize=300)

    def fail(self, *_):
        self.failed = True
        self.ready.set()
        if not self.frames.full():
            self.frames.put_nowait(None)

    def check(self):
        if self.failed:
            raise ConnectionError("LiveKit room or audio track changed")

    def accepts(self, peer):
        if peer.identity != self.agent:
            return False
        sip = peer.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
        if not self.sip_call:
            return not sip
        return sip and matches_sip(
            peer.attributes,
            self.sip_call,
            self.carrier_attributes,
            twilio_elastic=self.twilio_elastic,
        )

    def subscribe(self, publication, participant):
        if not self.accepts(participant):
            self.fail()
        elif publication.source == MIC and publication.kind == rtc.TrackKind.KIND_AUDIO:
            if publication.muted:
                self.fail()
            elif self.publication is None:
                self.publication = publication
                publication.set_subscribed(True)
            elif self.publication.sid != publication.sid:
                self.fail()

    def subscribed(self, track, publication, participant):
        if (
            not self.accepts(participant)
            or not self.publication
            or self.publication.sid != publication.sid
            or self.stream is not None
        ):
            self.fail()
            return
        self.stream = rtc.AudioStream(track, sample_rate=self.rate, num_channels=1)
        self.pump = asyncio.create_task(self.receive())
        self.ready.set()

    async def start(self, url, token):
        room = self.room
        for event in (
            "disconnected",
            "reconnecting",
            "participant_disconnected",
            "track_unsubscribed",
            "local_track_unpublished",
            "track_subscription_failed",
        ):
            room.on(event, self.fail)

        def verify(peer):
            if not self.accepts(peer):
                self.fail()

        room.on("participant_connected", verify)
        if self.sip_call:
            room.on(
                "participant_attributes_changed",
                lambda changes, peer: verify(peer) if peer.identity == self.agent else None,
            )

        # A muted or removed microphone can turn a fragment into apparent end-of-speech.
        def lost_mic(publication):
            if publication.source == MIC:
                self.fail()

        room.on("track_muted", lambda participant, publication: lost_mic(publication))
        room.on("track_unpublished", lambda publication, participant: lost_mic(publication))
        room.on("track_published", self.subscribe)
        room.on("track_subscribed", self.subscribed)
        async with asyncio.timeout(20):
            await room.connect(url, token, options=rtc.RoomOptions(auto_subscribe=False))
            if self.sip_call and self.agent not in room.remote_participants:
                raise ConnectionError("Expected an existing active SIP call")
            if any(not self.accepts(peer) for peer in room.remote_participants.values()):
                raise ConnectionError("Unexpected LiveKit participant")
            local = room.local_participant
            local.set_track_subscription_permissions(
                allow_all_participants=False,
                participant_permissions=[
                    rtc.ParticipantTrackPermission(participant_identity=self.agent, allow_all=True)
                ],
            )
            for peer in room.remote_participants.values():
                for publication in peer.track_publications.values():
                    self.subscribe(publication, peer)
            self.check()
            caller = rtc.LocalAudioTrack.create_audio_track("caller", self.source)
            published = await local.publish_track(caller, rtc.TrackPublishOptions(source=MIC))
            await self.ready.wait()
            self.check()
            await published.wait_for_subscription()
            self.check()

    async def receive(self):
        try:
            async for packet in self.stream:
                self.frames.put_nowait(bytes(packet.frame.data))
        finally:
            self.fail()

    async def __aiter__(self):
        while True:
            frame = await self.frames.get()
            self.check()
            yield frame

    async def send(self, pcm):
        self.check()
        await self.source.capture_frame(rtc.AudioFrame(pcm, self.rate, 1, len(pcm) // 2))

    async def close(self):
        async with AsyncExitStack() as cleanup:
            cleanup.push_async_callback(self.room.disconnect)
            cleanup.push_async_callback(self.source.aclose)
            if self.pump:
                cleanup.push_async_callback(self.stream.aclose)
                self.pump.cancel()
                await asyncio.gather(self.pump, return_exceptions=True)

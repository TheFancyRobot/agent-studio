"""Optional cancellation of a dedicated, already connected LiveKit SIP leg."""

import asyncio
import base64
import json
import os
import re
import time
from dataclasses import dataclass

import httpx

from .providers import bounded_json


def claims(token):
    # Local configuration checks only. LiveKit authenticates both credentials.
    if len(token) <= 16384 and re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, re.ASCII):
        try:
            data = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "==="))
            if isinstance(data, dict):
                return data
        except (ValueError, RecursionError):
            pass
    return {}


def matches_sip(attributes, call, carrier, *, twilio_elastic):
    # Elastic termination responses can omit the account SID. Never ignore a conflicting one.
    return (
        isinstance(attributes, dict)
        and attributes.get("sip.callID") == call
        and attributes.get("sip.callStatus") == "active"
        and all(
            attributes.get(key) == value
            or (twilio_elastic and key == "sip.twilio.accountSid" and key not in attributes)
            for key, value in carrier.items()
        )
    )


@dataclass(frozen=True, repr=False)
class SipHangup:
    url: str
    token: str
    room: str
    expires: int

    async def disconnect(self, sid, settings):
        if not isinstance(sid, str) or not sid or self.expires <= time.time():
            return False

        async def rpc(method, **fields):
            request = httpx.Request(
                "POST",
                self.url + method,
                headers={"Authorization": "Bearer " + self.token, "Accept-Encoding": "identity"},
                json={"room": self.room, **fields},
            )
            response = await transport.handle_async_request(request)
            try:
                if response.status_code != 200:
                    raise ValueError
                return await bounded_json(response, 65536)
            finally:
                await response.aclose()

        try:
            async with asyncio.timeout(5), httpx.AsyncHTTPTransport(trust_env=False) as transport:
                # Studio has left. A reused identity or another occupant must block removal.
                (peer,) = (await rpc("ListParticipants"))["participants"]
                if (
                    peer["sid"] != sid
                    or peer["identity"] != settings["agent"]
                    or peer["kind"] not in ("SIP", 3)
                    or peer["state"] not in ("ACTIVE", 2)
                    or not matches_sip(
                        peer["attributes"],
                        settings["sip_call"],
                        settings.get("carrier_attributes", {}),
                        twilio_elastic=settings.get("twilio_elastic", False),
                    )
                ):
                    return False
                if await rpc("RemoveParticipant", identity=settings["agent"]) != {}:
                    return False
                # Retry observation only. Never repeat a removal after a lost response.
                for check in range(5):
                    if check:
                        await asyncio.sleep(0.15)
                    status = await rpc("ListParticipants")
                    if status == {"participants": []}:
                        return True
                    (remaining,) = status["participants"]
                    if remaining["sid"] != sid:
                        return False
                return False
        except (
            ValueError,
            KeyError,
            TypeError,
            RecursionError,
            httpx.HTTPError,
            TimeoutError,
        ):
            return False


def configured_hangup(url, caller, sip_call):
    token = os.getenv("STUDIO_LIVEKIT_SIP_HANGUP_TOKEN")
    if token is None:
        return None
    admin = claims(token)
    join = caller.get("video")
    grants = admin.get("video")
    expires = admin.get("exp")
    room = join.get("room") if isinstance(join, dict) else None
    if (
        not sip_call
        or not isinstance(room, str)
        or not room.strip()
        or join.get("roomJoin") is not True
        or join.get("roomAdmin")
        or not isinstance(grants, dict)
        or grants.get("room") != room
        or grants.get("roomAdmin") is not True
        or any(v is not False for k, v in grants.items() if k not in {"room", "roomAdmin"})
        or admin.keys() - {"iss", "sub", "aud", "exp", "nbf", "iat", "jti", "video"}
        or type(expires) is not int
        or expires <= time.time()
    ):
        raise ValueError(
            "Use a separate, unexpired STUDIO_LIVEKIT_SIP_HANGUP_TOKEN with only roomAdmin "
            "for the SIP caller's dedicated room."
        )
    return SipHangup(
        url.rstrip("/").replace("ws", "http", 1) + "/twirp/livekit.RoomService/",
        token,
        room,
        expires,
    )

"""Read-only carrier check for a SIP leg already connected by the operator."""

import asyncio
import base64
import os
import re
from dataclasses import dataclass

import httpx

from .providers import HostedTargetError, bounded_json


@dataclass(frozen=True, repr=False)
class Carrier:
    name: str
    url: str
    authorization: str
    expected: dict
    attributes: dict

    async def verify(self):
        # A Telnyx URL contains a control token. Avoid the client's URL logging and redirects.
        request = httpx.Request(
            "GET",
            self.url,
            headers={"Authorization": self.authorization, "Accept-Encoding": "identity"},
        )
        try:
            async with asyncio.timeout(5), httpx.AsyncHTTPTransport(trust_env=False) as transport:
                response = await transport.handle_async_request(request)
                try:
                    if response.status_code != 200:
                        raise ValueError
                    data = await bounded_json(response, 65536)
                finally:
                    await response.aclose()
            if self.name == "Telnyx":
                data = data["data"]
                if data["is_alive"] is not True:
                    raise ValueError
            if not isinstance(data, dict) or any(
                data.get(k) != v for k, v in self.expected.items()
            ):
                raise ValueError
        except (ValueError, httpx.HTTPError, TimeoutError, RecursionError, KeyError, TypeError):
            raise HostedTargetError(
                f"{self.name} could not confirm the active call. Check carrier access and call status."
            ) from None


def configured(sip_call):
    twilio = any(k.startswith("STUDIO_TWILIO_") for k in os.environ)
    telnyx = any(k.startswith("STUDIO_TELNYX_") for k in os.environ)
    if not (twilio or telnyx):
        return None
    if not sip_call or (twilio and telnyx):
        raise ValueError("Configure one carrier and a LiveKit SIP call ID.")

    def field(name, pattern=r"[!-~]{1,4096}"):
        value = os.getenv("STUDIO_" + name, "")
        if not re.fullmatch(pattern, value):
            raise ValueError(f"Check carrier setting STUDIO_{name}.")
        return value

    if twilio:
        account = field("TWILIO_ACCOUNT_SID", r"AC[0-9a-fA-F]{32}")
        call = field("TWILIO_CALL_SID", r"CA[0-9a-fA-F]{32}")
        key = field("TWILIO_API_KEY_SID", r"SK[0-9a-fA-F]{32}")
        secret = field("TWILIO_API_KEY_SECRET")
        return Carrier(
            "Twilio",
            f"https://api.twilio.com/2010-04-01/Accounts/{account}/Calls/{call}.json",
            "Basic " + base64.b64encode(f"{key}:{secret}".encode()).decode(),
            {"account_sid": account, "sid": call, "status": "in-progress"},
            {"sip.twilio.accountSid": account, "sip.twilio.callSid": call},
        )
    control = field("TELNYX_CALL_CONTROL_ID", r"[A-Za-z0-9_-][A-Za-z0-9._:=-]{0,1023}")
    leg = field("TELNYX_CALL_LEG_ID", r"[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12}")
    return Carrier(
        "Telnyx",
        f"https://api.telnyx.com/v2/calls/{control}",
        "Bearer " + field("TELNYX_API_KEY"),
        {"record_type": "call", "call_control_id": control, "call_leg_id": leg},
        {"studio.telnyxCallLegId": leg},
    )

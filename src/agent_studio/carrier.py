"""Read-only carrier checks for SIP legs connected by the operator."""

import asyncio
import base64
import os
import re
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

import httpx

from .providers import HostedTargetError, bounded_json


@dataclass(frozen=True, repr=False)
class Carrier:
    name: str
    url: str
    authorization: str
    expected: dict
    attributes: dict
    elastic_trunk: str = ""

    async def verify(self):
        if self.elastic_trunk:
            # Elastic SIP has no live Call resource. Only the trunk can be checked here.
            url = f"https://trunking.twilio.com/v1/Trunks/{self.elastic_trunk}"
            if not await self._matches(
                url, {"account_sid": self.expected["account_sid"], "sid": self.elastic_trunk}
            ):
                raise HostedTargetError(
                    "Twilio could not confirm the Elastic SIP trunk. Check the account, trunk and key."
                )
        elif not await self._matches(self.url, self.expected):
            raise HostedTargetError(
                f"{self.name} could not confirm the active call. Check carrier access and call status."
            )

    async def confirmed_end(self):
        if not self.elastic_trunk:
            return False
        return await self._matches(
            self.url,
            {
                **self.expected,
                "trunk_sid": self.elastic_trunk,
                "direction": "trunking-terminating",
                "status": "completed",
            },
            ended=True,
        )

    async def _matches(self, url, expected, *, ended=False):
        # A Telnyx URL contains a control token. Avoid the client's URL logging and redirects.
        request = httpx.Request(
            "GET",
            url,
            headers={"Authorization": self.authorization, "Accept-Encoding": "identity"},
        )
        try:
            async with asyncio.timeout(5), httpx.AsyncHTTPTransport(trust_env=False) as transport:
                # Twilio may need a moment to publish the completed record. Retry only a missing record.
                for delay in (0, 0.35, 1) if ended else (0,):
                    if delay:
                        await asyncio.sleep(delay)
                    response = await transport.handle_async_request(request)
                    try:
                        if ended and response.status_code == 404:
                            continue
                        if response.status_code != 200:
                            return False
                        data = await bounded_json(response, 65536)
                        break
                    finally:
                        await response.aclose()
                else:
                    return False
            if self.name == "Telnyx":
                data = data["data"]
                if data["is_alive"] is not True:
                    return False
            if not isinstance(data, dict) or any(data.get(k) != v for k, v in expected.items()):
                return False
            return not ended or (
                isinstance(data.get("end_time"), str)
                and parsedate_to_datetime(data["end_time"]).tzinfo is not None
            )
        except (
            ValueError,
            httpx.HTTPError,
            TimeoutError,
            RecursionError,
            KeyError,
            TypeError,
            OverflowError,
        ):
            return False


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
        trunk = ""
        if "STUDIO_TWILIO_ELASTIC_TRUNK_SID" in os.environ:
            trunk = field("TWILIO_ELASTIC_TRUNK_SID", r"TK[0-9a-fA-F]{32}")
        return Carrier(
            "Twilio Elastic SIP trunk" if trunk else "Twilio",
            f"https://api.twilio.com/2010-04-01/Accounts/{account}/Calls/{call}.json",
            "Basic " + base64.b64encode(f"{key}:{secret}".encode()).decode(),
            {"account_sid": account, "sid": call, "status": "in-progress"},
            {"sip.twilio.accountSid": account, "sip.twilio.callSid": call},
            trunk,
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

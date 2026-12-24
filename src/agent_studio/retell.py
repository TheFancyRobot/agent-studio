"""Retell web calls. Only per-call gateway and relay credentials reach the audio worker."""

import asyncio
import math
import re
from decimal import Decimal

import httpx

from .providers import HOSTED_ID, Hosted, HostedTargetError, bounded_json
from .voice_worker import CallTransportError, HostedCall

LIMIT = 4 * 1024 * 1024
FINISHED = ("ended", "error", "not_connected")


def retell_relay(servers, key):
    # Use only a TLS relay from the authenticated Retell ticket. Ignore public STUN defaults.
    for item in servers if isinstance(servers, list) else ():
        if not isinstance(item, dict):
            continue
        urls = item.get("urls")
        user, password = item.get("username"), item.get("credential")
        if not all(
            isinstance(value, str) and re.fullmatch(r"[!-~]{1,1024}", value) and key not in value
            for value in (user, password)
        ):
            continue
        for url in urls if isinstance(urls, list) else [urls]:
            if isinstance(url, str) and re.fullmatch(
                r"turns:(?:[a-z0-9-]{1,63}\.){1,3}retellai\.com:443(?:\?transport=tcp)?", url
            ):
                return {"urls": url, "username": user, "credential": password}
    return None


class RetellCall(HostedCall):
    provider = "Retell"

    def __init__(self, agent, key):
        super().__init__(None, 48000)
        self.agent = agent
        self.key = key
        self.agent_version = None

    def deployment_check(self, reported):
        if self.agent_version is None:
            return None
        observed = f"retell-v{self.agent_version}"
        if reported and re.fullmatch(r"retell-v(?:0|[1-9][0-9]*)", reported):
            return {"observed": observed, "matches": reported == observed}
        return {"observed": observed}

    def account(self):
        return Hosted("retellai", "agent_id", self.agent, self.key.get_secret_value())

    async def opening(self, account):
        agent = await account.verify(f"/get-agent/{self.agent}", account.agent, limit=LIMIT)
        version = agent.get("version")
        if (
            agent.get("is_suspended")
            or agent.get("channel", "voice") != "voice"
            or type(version) is not int
            or version < 0
        ):
            raise HostedTargetError("Cannot verify the active Retell voice agent version.")
        engine = agent.get("response_engine")
        if not isinstance(engine, dict):
            raise HostedTargetError("Cannot identify the Retell response engine.")
        match engine.get("type"):
            case "retell-llm":
                path, field = "get-retell-llm", "llm_id"
            case "conversation-flow":
                path, field = "get-conversation-flow", "conversation_flow_id"
            case _:
                raise HostedTargetError("Choose a Retell LLM or conversation flow for web calls.")
        ref, revision = engine.get(field), engine.get("version")
        if (
            not isinstance(ref, str)
            or not re.fullmatch(HOSTED_ID, ref)
            or type(revision) is not int
            or revision < 0
        ):
            raise HostedTargetError("Cannot verify the Retell response engine version.")
        config = await account.verify(
            f"/{path}/{ref}?version={revision}", {field: ref, "version": revision}, limit=LIMIT
        )
        if type(config.get("version")) is not int or config.get("start_speaker") not in (
            "agent",
            "user",
        ):
            raise HostedTargetError("Cannot determine who speaks first on this Retell call.")
        self.expect_greeting = config["start_speaker"] == "agent"
        return version

    def valid_id(self, call_id, token=None, servers=None):
        if not isinstance(call_id, str) or not re.fullmatch(HOSTED_ID, call_id):
            return False
        credentials = [self.key.get_secret_value(), token]
        for item in servers if isinstance(servers, list) else ():
            if isinstance(item, dict):
                credentials.extend((item.get("username"), item.get("credential")))
        return not any(isinstance(v, str) and v and v in call_id for v in credentials)

    async def record(self, account, call_id):
        if not self.valid_id(call_id):
            raise HostedTargetError("Invalid Retell call ID. Check the Retell dashboard.")
        return await account.verify(
            f"/v2/get-call/{call_id}",
            {"call_type": "web_call", "call_id": call_id, **account.agent},
            limit=LIMIT,
        )

    async def create(self):
        await self.check_speech()
        account = self.account()
        try:
            version = await self.opening(account)
            try:
                async with account.client.stream(
                    "POST",
                    "/v3/create-web-call",
                    headers={"Accept-Encoding": "identity"},
                    json={**account.agent, "agent_version": version},
                ) as response:
                    response.raise_for_status()
                    call = await bounded_json(response, 65536)
                    if not isinstance(call, dict):
                        raise TypeError
                    call_id, token = call.get("call_id"), call.get("access_token")
                    # Teardown needs the ticket ID even if verification is cancelled.
                    valid = self.valid_id(call_id, token, call.get("ice_servers"))
                    self.call_id = call_id if valid else None
            except httpx.HTTPStatusError as exc:
                raise HostedTargetError(
                    f"Retell returned HTTP {exc.response.status_code} during web call creation. "
                    "Check Retell call logs before retrying."
                ) from None
            except (httpx.RequestError, ValueError, TypeError, RecursionError):
                raise HostedTargetError(
                    "Studio could not confirm whether Retell created the web call. Check Retell call logs before retrying."
                ) from None
            if not self.call_id:
                raise HostedTargetError("Invalid Retell call ID. Check the Retell dashboard.")
            # v3 returns a gateway ticket, without the selected agent or version.
            try:
                record = await self.record(account, call_id)
            except HostedTargetError:
                raise HostedTargetError(
                    "Cannot verify the new Retell web call. Check Retell call logs before retrying."
                ) from None
            if (
                call.get("transport") != "gateway"
                or not isinstance(token, str)
                or not re.fullmatch(r"[A-Za-z0-9_.~-]{1,8192}", token)
                or self.key.get_secret_value() in token
                or type(record.get("agent_version")) is not int
                or record["agent_version"] != version
                or record.get("call_status") not in ("registered", "ongoing")
            ):
                raise CallTransportError(
                    call_id, "Check the agent version and gateway session.", self.provider
                )
            relay = retell_relay(call.get("ice_servers"), self.key.get_secret_value())
            if not relay:
                raise CallTransportError(
                    call_id, "Retell did not supply a supported secure relay.", self.provider
                )
            self.agent_version = record["agent_version"]
            self.socket_key = token
            self.socket_settings = {"type": "retell", "call_id": call_id, "relay": relay}
            return call_id
        finally:
            await account.close()

    async def details(self, call_id):
        account = self.account()
        try:
            async with asyncio.timeout(10):
                call = await self.record(account, call_id)
        except (HostedTargetError, TimeoutError):
            raise ValueError(
                "Cannot verify this web call. Check the original Retell account, agent and call access."
            ) from None
        finally:
            await account.close()
        status = call.get("call_status")
        if status not in ("registered", "ongoing", *FINISHED):
            raise ValueError("Retell did not return a valid call status.")
        result = {"status": status}
        reason = call.get("disconnection_reason")
        if (
            isinstance(reason, str)
            and re.fullmatch(r"[a-z_]{1,80}", reason)
            and self.key.get_secret_value() not in reason
            and reason != self.socket_key
        ):
            result["end_reason"] = reason
        cost = call.get("call_cost")
        cents = cost.get("combined_cost") if isinstance(cost, dict) else None
        if type(cents) in (int, float) and 0 <= cents < 1e12 and math.isfinite(cents):
            result["cost_usd"] = float(Decimal(str(cents)) / 100)
        return result

    async def close(self):
        # Repeated cancellation must not abandon a billable call during teardown.
        cleanup = asyncio.gather(self._disconnect(), return_exceptions=True)
        cancelled = False
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError
        (error,) = cleanup.result()
        if error:
            raise error

    async def _disconnect(self):
        try:
            async with asyncio.timeout(9):
                await super().close()
        finally:
            self.socket_key = ""
            self.socket_settings = None
            if self.call_id:
                await self.stop_if_active()

    async def stop_if_active(self):
        account = self.account()
        try:
            async with asyncio.timeout(5):
                record = await self.record(account, self.call_id)
                status = record.get("call_status")
                if status not in ("registered", "ongoing", *FINISHED):
                    raise HostedTargetError
                if status not in FINISHED:
                    async with account.client.stream(
                        "POST", f"/v2/stop-call/{self.call_id}"
                    ) as response:
                        if response.is_success:
                            return
                    # The gateway may already have closed while Retell updates the record.
                    for delay in (0, 0.25, 0.75):
                        if delay:
                            await asyncio.sleep(delay)
                        record = await self.record(account, self.call_id)
                        if record.get("call_status") in FINISHED:
                            return
                        # An unused ticket stays registered and cannot be stopped.
                        if (
                            response.status_code == 400
                            and status == record.get("call_status") == "registered"
                        ):
                            return
                    raise HostedTargetError
        except (httpx.HTTPError, HostedTargetError, TimeoutError):
            self.hangup_warning = "Could not confirm Retell hangup. Check the call before retrying."
            raise HostedTargetError(self.hangup_warning) from None
        finally:
            await account.close()

"""Minimal independently installable target for the v1 session contract."""

from agent_studio.sdk import Adapter, Event


class Echo:
    async def start(self):
        pass

    async def turn(self, text):
        yield Event(kind="agent", text=text)

    async def close(self):
        pass


def register():
    return Adapter(Echo, "0.1.0", tool_policy="none")

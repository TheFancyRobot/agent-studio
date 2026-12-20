"""Minimal independently installable target for the v1 session contract."""

from agent_studio.sdk import Adapter, Event, Inference


class Echo:
    async def start(self):
        pass

    async def turn(self, text):
        yield Event(kind="agent", text=text)

    async def close(self):
        pass


def register():
    return Adapter(Echo, "0.1.0", tool_policy="none")


def inference(*, role, model):
    if role != "TARGET" or model != "echo":
        raise ValueError("Use echo as a chat target only")

    async def complete(messages, structured):
        if structured:
            raise ValueError("JSON mode unavailable")
        return messages[-1]["content"]

    return Inference(complete, "0.1.0")

"""Minimal independently installable target for the v1 session contract."""

from agent_studio.sdk import Adapter, Event, Inference, Judgment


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


class EchoJudge:
    api = 1
    version = "0.1.0"

    async def judge(self, criterion, events):
        for event in reversed(events):
            if event["kind"] == "agent":
                return Judgment(
                    outcome="pass" if event["text"] == criterion else "fail",
                    reason="Compared the last reply with the expected text.",
                    evidence=[event["id"]],
                )
        return Judgment(outcome="inconclusive", reason="No reply.", evidence=[])


class EchoCaller:
    api = 1
    version = "0.1.0"

    async def next_turn(self, persona, events):
        if sum(e["kind"] == "caller" for e in events) == 1:
            return persona
        return None


class EchoEvaluator:
    api = 1
    version = "0.1.0"

    async def evaluate(self, rule, events):
        replies = [e for e in events if e["kind"] == "agent"]
        return Judgment(
            outcome="pass" if str(len(replies)) == rule["expect"] else "fail",
            reason=f"Counted {len(replies)} replies.",
            evidence=[e["id"] for e in replies],
        )


class EchoReporter:
    api = 1
    version = "0.1.0"

    async def render(self, results):
        (gate,) = results
        return f"Decision {gate['decision']}. Passed {gate['passed']}. Failed {gate['failed']}. Incomplete {gate['incomplete']}."


class EchoIntegration:
    """In-memory example. A real destination must persistently deduplicate by request ID."""

    api = 1
    version = "0.1.0"

    def __init__(self):
        self.deliveries = {}

    async def publish(self, report, request_id):
        self.deliveries.setdefault(request_id, report)

import asyncio

import uvicorn
from fastapi import FastAPI, WebSocket
from pipecat.evals.fastapi_transport import EvalFastAPIWebsocketTransport
from pipecat.evals.serializer import EvalSerializer, parse_eval_connect
from pipecat.evals.transport import EvalTransportParams
from pipecat.frames.frames import (
    FunctionCallInProgressFrame,
    FunctionCallResultFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.workers.runner import WorkerRunner


class TestBooking(FrameProcessor):
    """Generate local scheduling frames. No network tools or inference calls."""

    def __init__(self, fixed, slow=False):
        super().__init__()
        self.slow = slow
        self.fixed = fixed

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMMessagesAppendFrame):
            asked = "Friday" in str(frame.messages)
            await self.push_frame(LLMFullResponseStartFrame())
            day = "Friday" if self.fixed else "Thursday"
            if asked:
                if self.slow:
                    await self.push_frame(LLMTextFrame("Let me check."))
                    await self.push_frame(LLMFullResponseEndFrame())
                await self.push_frame(
                    FunctionCallInProgressFrame(
                        function_name="reschedule", tool_call_id="abc", arguments={"day": day}
                    )
                )
                if self.slow:
                    await asyncio.sleep(1.2)
                await self.push_frame(
                    FunctionCallResultFrame(
                        function_name="reschedule",
                        tool_call_id="abc",
                        arguments={"day": day},
                        result={"day": day},
                    )
                )
                if self.slow:
                    await self.push_frame(LLMFullResponseStartFrame())
            await self.push_frame(LLMTextFrame(f"{day} at ten." if asked else "Which day works?"))
            await self.push_frame(LLMFullResponseEndFrame())
        else:
            await self.push_frame(frame, direction)


class TicketStatus(FrameProcessor):
    """Local text counterpart to the Juniper Pizza ticket lookup."""

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if not isinstance(frame, LLMMessagesAppendFrame):
            await self.push_frame(frame, direction)
            return

        question = frame.messages[-1]["content"].casefold().rstrip("?.")
        ticket = question.removeprefix("what's the status of ticket ")
        ticket = {"four one seven": "417", "six one eight": "618"}.get(ticket, ticket)
        await self.push_frame(LLMFullResponseStartFrame())
        statuses = {"417": "in the oven", "618": "out for delivery"}
        if ticket in statuses:
            call = {
                "function_name": "check_status",
                "tool_call_id": str(frame.id),
                "arguments": {"ticket": ticket},
            }
            await self.push_frame(FunctionCallInProgressFrame(**call))
            status = statuses[ticket]
            await self.push_frame(FunctionCallResultFrame(**call, result={"status": status}))
            reply = f"Ticket {ticket} is {status}."
        else:
            reply = "Unknown demo ticket."
        await self.push_frame(LLMTextFrame(reply))
        await self.push_frame(LLMFullResponseEndFrame())


app = FastAPI()


@app.websocket("/eval")
@app.websocket("/fixed")
@app.websocket("/slow")
@app.websocket("/tickets")
async def agent(ws: WebSocket):
    await ws.accept()
    flags = parse_eval_connect(await ws.receive_json())
    transport = EvalFastAPIWebsocketTransport(
        ws, EvalTransportParams(serializer=EvalSerializer()), flags
    )
    if ws.url.path == "/tickets":
        booking = TicketStatus()
    else:
        booking = TestBooking(ws.url.path != "/eval", slow=ws.url.path == "/slow")
    worker = PipelineWorker(Pipeline([transport.input(), booking, transport.output()]))

    @transport.event_handler("on_client_disconnected")
    async def done(*args):
        await worker.cancel()

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await runner.run()


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=19834)

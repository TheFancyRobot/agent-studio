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

    def __init__(self, fixed):
        super().__init__()
        self.fixed = fixed

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMMessagesAppendFrame):
            asked = "Friday" in str(frame.messages)
            await self.push_frame(LLMFullResponseStartFrame())
            day = "Friday" if self.fixed else "Thursday"
            if asked:
                await self.push_frame(
                    FunctionCallInProgressFrame(
                        function_name="reschedule", tool_call_id="abc", arguments={"day": day}
                    )
                )
                await self.push_frame(
                    FunctionCallResultFrame(
                        function_name="reschedule",
                        tool_call_id="abc",
                        arguments={"day": day},
                        result={"day": day},
                    )
                )
            await self.push_frame(LLMTextFrame(f"{day} at ten." if asked else "Which day works?"))
            await self.push_frame(LLMFullResponseEndFrame())
        else:
            await self.push_frame(frame, direction)


app = FastAPI()


@app.websocket("/eval")
@app.websocket("/fixed")
async def agent(ws: WebSocket):
    await ws.accept()
    flags = parse_eval_connect(await ws.receive_json())
    transport = EvalFastAPIWebsocketTransport(
        ws, EvalTransportParams(serializer=EvalSerializer()), flags
    )
    worker = PipelineWorker(
        Pipeline([transport.input(), TestBooking(ws.url.path == "/fixed"), transport.output()])
    )

    @transport.event_handler("on_client_disconnected")
    async def done(*args):
        await worker.cancel()

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await runner.run()


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=19834)

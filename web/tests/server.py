import base64
import json
import os
import subprocess
import tempfile
import threading
from importlib.util import find_spec
from pathlib import Path

from websockets.sync.server import serve


def bot(ws):
    def emit(kind, **data):
        ws.send(json.dumps({"label": "rtvi-ai", "type": kind, "data": data, "id": "1"}))

    replied = False
    for message in ws:
        item = json.loads(message)
        if item["type"] == "client-ready":
            emit("bot-ready", version="1.0.0", config=[])
        elif (
            item["type"] == "raw-audio"
            and not replied
            and any(base64.b64decode(item["data"]["base64Audio"]))
        ):
            emit("bot-llm-started")
            emit("bot-llm-text", text="Received microphone audio.")
            emit("bot-llm-stopped")
            replied = True


with tempfile.TemporaryDirectory() as temp, serve(bot, "127.0.0.1", 0) as server:
    exe = Path("../.venv/bin/agent-studio")
    env = {k: v for k, v in os.environ.items() if not k.startswith("STUDIO_")}
    env["STUDIO_KEY_FILE"] = str(Path(temp) / "key")
    if find_spec("pipecat") is not None:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env["STUDIO_PIPECAT_URL"] = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
        env["STUDIO_TTS_URL"] = "apple"
    root = Path(temp) / "workspace"
    subprocess.run([exe, "keygen", env["STUDIO_KEY_FILE"]], env=env, check=True)
    subprocess.run([exe, "init", root], env=env, check=True)
    subprocess.run([exe, "serve", root], env={**env, "STUDIO_PORT": "18765"}, check=True)

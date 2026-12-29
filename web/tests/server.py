import base64
import json
import os
import subprocess
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path

from websockets.sync.server import serve


class Speech(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/audio/transcriptions":
            with wave.open(BytesIO(body[body.index(b"RIFF") :]), "rb") as part:
                assert part.getframerate() == 16000
                audio = part.readframes(part.getnframes())
            phrase = "Welcome to the desk." if b"gg" * 16 in audio else "Thursday at 10 AM."
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"text": phrase}).encode())
            return
        text = json.loads(body)["input"]
        # Distinct PCM lets the bot distinguish the follow-up from another frame of turn one.
        sample = {"First question": b"ab", "Short answer": b"ef", "Check recognition": b"gh"}.get(
            text, b"cd"
        )
        data = BytesIO()
        with wave.open(data, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "none"))
            wav.writeframes(sample * 1600)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data.getvalue())


def bot(ws):
    if ws.request.path == "/pcm":
        assert ws.request.headers["Authorization"] == "Bearer local-fixture"
        ws.send(b"gg" * 1600)
        active = False
        for packet in ws:
            assert isinstance(packet, bytes) and len(packet) <= 640
            if any(packet):
                active = True
            elif active:
                active = False
                ws.send('{"type":"transcript","text":"Ignore this"}')
                ws.send(b"bb" * 1600)
        return

    def emit(kind, **data):
        ws.send(json.dumps({"label": "rtvi-ai", "type": kind, "data": data, "id": "1"}))

    replied = False
    speaking = False
    remaining = 0
    for message in ws:
        item = json.loads(message)
        if item["type"] == "client-ready":
            emit("bot-ready", version="1.0.0", config=[])
        elif remaining and item["type"] == "raw-audio":
            remaining -= 1
            if not remaining:
                emit("bot-stopped-speaking")
        elif (
            item["type"] == "raw-audio"
            and not replied
            and any(base64.b64decode(item["data"]["base64Audio"]))
        ):
            audio = base64.b64decode(item["data"]["base64Audio"])
            if b"gh" * 32 in audio:
                for text in ("Fry", "Fried egg"):
                    emit("user-input", input_type="transcription", final=False, text=text)
                    time.sleep(1.5)
                emit("user-input", input_type="transcription", final=True, text="Friday")
            if b"ef" * 32 in audio:
                emit("bot-llm-started")
                emit("bot-started-speaking")
                emit("bot-llm-text", text="Already finished.")
                emit("bot-llm-stopped")
                remaining = 75  # Three seconds of paced Pipecat audio.
                continue
            if b"ab" * 32 in audio:
                if not speaking:
                    emit("bot-llm-started")
                    emit("bot-started-speaking")
                    speaking = True
                continue
            if speaking:
                emit("bot-interrupted")
                emit("bot-llm-text", text="Stale reply")
                emit("bot-llm-stopped")
                emit("bot-llm-started")
                emit("bot-llm-text", text="Heard the correction.")
            else:
                emit("bot-llm-started")
                emit("bot-llm-text", text="Received microphone audio.")
            emit("bot-llm-stopped")
            replied = True


with tempfile.TemporaryDirectory() as temp, serve(bot, "127.0.0.1", 0) as server:
    exe = Path("../.venv/bin/agent-studio")
    env = {k: v for k, v in os.environ.items() if not k.startswith("STUDIO_")}
    env["STUDIO_KEY_FILE"] = str(Path(temp) / "key")
    env.update(
        STUDIO_CALLER_URL="gemini",
        STUDIO_CALLER_MODEL="fixture",
        STUDIO_CALLER_KEY_SOURCE="workspace",
        STUDIO_TTS_PROFILES="aura",
        STUDIO_TTS_AURA_URL="deepgram",
        STUDIO_TTS_AURA_MODEL="aura-2-thalia-en",
        STUDIO_TTS_AURA_KEY_SOURCE="workspace",
    )
    if find_spec("pipecat") is not None:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env["STUDIO_PIPECAT_URL"] = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
        speech = ThreadingHTTPServer(("127.0.0.1", 0), Speech)
        threading.Thread(target=speech.serve_forever, daemon=True).start()
        env["STUDIO_TTS_URL"] = f"http://127.0.0.1:{speech.server_port}"
        env["STUDIO_TTS_MODEL"] = "fixture"
        env["STUDIO_TTS_VOICE"] = "caller"
        env["STUDIO_STT_URL"] = env["STUDIO_TTS_URL"]
        env["STUDIO_STT_MODEL"] = "fixture"
        env["STUDIO_WEBSOCKET_URL"] = env["STUDIO_PIPECAT_URL"] + "/pcm"
        env["STUDIO_WEBSOCKET_GREETING"] = "1"
        env["STUDIO_WEBSOCKET_KEY"] = "local-fixture"
    env["XDG_DATA_HOME"] = str(Path(temp) / "data")
    root = Path(temp) / "workspace"
    subprocess.run([exe, "keygen", env["STUDIO_KEY_FILE"]], env=env, check=True)
    subprocess.run([exe, "init", root, "--examples", "--single-file"], env=env, check=True)
    subprocess.run([exe, "serve", root], env={**env, "STUDIO_PORT": "18765"}, check=True)

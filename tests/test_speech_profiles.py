import asyncio
import json
import os
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from agent_studio import cli
from agent_studio.adapters import speech_profiles
from agent_studio.api import create_app
from agent_studio.workspace import Workspace, init


@pytest.fixture(autouse=True)
def profiles(monkeypatch):
    for key in os.environ.copy():
        if key.startswith("STUDIO_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("STUDIO_PIPECAT_URL", "ws://127.0.0.1:19834/eval")
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setenv("STUDIO_TTS_PROFILES", "local")
    monkeypatch.setenv("STUDIO_TTS_LOCAL_URL", "http://127.0.0.1:8090/private-route")
    monkeypatch.setenv("STUDIO_TTS_LOCAL_MODEL", "synth")
    monkeypatch.setenv("STUDIO_TTS_LOCAL_VOICE", "voice1")
    monkeypatch.setenv("STUDIO_TTS_LOCAL_KEY", "secret-synthesis")
    monkeypatch.setenv("STUDIO_STT_PROFILES", "offline,cloud")
    monkeypatch.setenv("STUDIO_STT_OFFLINE_URL", "http://localhost:8091/v1")
    monkeypatch.setenv("STUDIO_STT_OFFLINE_MODEL", "whisper")
    monkeypatch.setenv("STUDIO_STT_CLOUD_URL", "deepgram")
    monkeypatch.setenv("STUDIO_STT_CLOUD_KEY", "secret-recognition")
    monkeypatch.setenv("STUDIO_STT_CLOUD_MODEL", "nova-3")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("STUDIO_TTS_PROFILES", "default"),
        ("STUDIO_TTS_PROFILES", "local,local"),
        ("STUDIO_TTS_PROFILES", "not.valid"),
        ("STUDIO_TTS_LOCAL_URL", "http://external.example/v1"),
        ("STUDIO_TTS_LOCAL_URL", "http://localhost:999999/v1"),
        ("STUDIO_STT_OFFLINE_URL", "http://localhost:bad/v1"),
        ("STUDIO_TTS_LOCAL_VOICE", ""),
        ("STUDIO_STT_CLOUD_KEY", ""),
        ("STUDIO_STT_OFFLINE_MODEL", ""),
    ],
)
def test_invalid_speech_configuration(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        speech_profiles(key.split("_")[1])


def test_speech_catalog_and_atomic_launch(tmp_path):
    pytest.importorskip("pipecat")
    init(tmp_path)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        project = client.get("/api/project")
        assert "secret-" not in project.text and "private-route" not in project.text
        targets = project.json()["targets"]
        assert list(targets["pipecat-audio"]["speech"]) == ["tts"]
        assert not targets["pipecat"]["speech"]
        options = targets["pipecat-speech"]["speech"]
        assert [v["name"] for v in options["tts"]] == ["default", "local"]
        assert [v["name"] for v in options["stt"]] == ["offline", "cloud"]
        definition = project.json()["definition"]
        definition["scenarios"][0]["target"] = "pipecat-speech"
        payload = {"revision": project.json()["revision"], "definition": definition}
        assert client.put("/api/project", json=payload).is_success
        for body in [
            {"selection": "booking", "tts": "local"},
            {"selection": "reschedule", "tts": "unknown"},
            {"selection": "reschedule", "stt": "http://localhost"},
            {"selection": "confirm", "target": "pipecat-audio", "stt": "cloud"},
        ]:
            assert client.post("/api/runs", json=body).status_code == 422
        assert client.get("/api/runs").json() == []


async def test_independent_worker_environments_and_history(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    init(tmp_path)
    studio = Workspace(tmp_path)
    children = []

    async def spawn(*args, env, **kwargs):
        children.append({k: v for k, v in env.items() if k.startswith("STUDIO_")})
        proc = AsyncMock()
        proc.stdout.readline.side_effect = [
            b'"ready"\n',
            b'{"kind":"agent","text":"Thursday at 10"}\n',
            b"null\n",
        ]
        proc.stdin.write = lambda data: None
        proc.returncode = 0
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    try:
        params = ("confirm", "", "pipecat-speech", False)
        (first,) = studio.launch(*params, "first")
        (second,) = studio.launch(*params, "second", tts="local", stt="cloud")
        assert studio.launch(*params, "second", tts="local", stt="cloud") == [second]
        with pytest.raises(ValueError, match="different parameters"):
            studio.launch(*params, "second", tts="local", stt="offline")
        await asyncio.gather(studio.jobs[first], studio.jobs[second])
        assert len(children) == 2
        by_tts = {env["STUDIO_TTS_URL"]: env for env in children}
        assert by_tts["apple"] == {
            "STUDIO_TTS_URL": "apple",
            "STUDIO_STT_URL": "http://localhost:8091/v1",
            "STUDIO_STT_MODEL": "whisper",
        }
        named = by_tts["http://127.0.0.1:8090/private-route"]
        assert named["STUDIO_TTS_KEY"] == "secret-synthesis"
        assert named["STUDIO_STT_KEY"] == "secret-recognition"
        assert named["STUDIO_TTS_VOICE"] == "voice1"
        assert named["STUDIO_STT_URL"] == "deepgram"
        run = studio.get(second)
        assert run["verdict"] == "pass"
        assert run["speech"]["tts"]["name"] == "local"
        assert run["speech"]["stt"]["model"] == "nova-3"
        assert "secret-" not in json.dumps(run) and "private-route" not in json.dumps(run)
        studio.pin(first)
        assert not studio.compare(second)["same_speech"]
        studio.rejudge(second)
        await studio.jobs[second]
        assert studio.get(second)["speech"] == run["speech"]
        assert len(children) == 2
    finally:
        await studio.stop()


async def test_cli_and_mcp_speech_options(monkeypatch):
    sent = []
    monkeypatch.setattr(cli, "call", lambda method, path, **data: sent.append(data))
    monkeypatch.setattr(
        "sys.argv",
        ["agent-studio", "run", "confirm", "--tts", "local", "--stt", "offline"],
    )
    cli.main()
    assert sent[0]["tts"] == "local" and sent[0]["stt"] == "offline"
    tools = await cli.mcp_server().list_tools()
    run = next(t for t in tools if t.name == "run")
    assert {"tts", "stt"} <= run.model_dump(by_alias=True)["inputSchema"]["properties"].keys()

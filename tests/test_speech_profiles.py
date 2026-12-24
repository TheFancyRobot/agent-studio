import asyncio
import base64
import json
import os
import time
import wave
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from agent_studio import cli
from agent_studio.adapters import speech_profiles
from agent_studio.api import create_app
from agent_studio.sdk import Event
from agent_studio.voice_worker import VoiceProcess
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
        ("STUDIO_TTS_LOCAL_URL", "http://external.example/v1#"),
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
    init(tmp_path, examples=True)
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
    init(tmp_path, examples=True)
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
        ["agent-studio", "run", "confirm", "--tts", "local", "--stt", "offline", "--record"],
    )
    cli.main()
    assert sent[0]["tts"] == "local" and sent[0]["stt"] == "offline"
    assert sent[0]["record"] is True
    tools = await cli.mcp_server().list_tools()
    run = next(t for t in tools if t.name == "run")
    audio = next(t for t in tools if t.name == "audio_turn")
    assert "window" in audio.model_dump(by_alias=True)["inputSchema"]["properties"]
    assert {"recording", "delete_recording", "audio_turn"} <= {t.name for t in tools}
    assert {"tts", "stt", "record"} <= run.model_dump(by_alias=True)["inputSchema"][
        "properties"
    ].keys()


@pytest.mark.parametrize("plaintext", [False, True])
def test_recording_is_opt_in_per_attempt_and_deletable(tmp_path, monkeypatch, plaintext):
    import time
    import wave
    from types import SimpleNamespace

    pytest.importorskip("pipecat")
    init(tmp_path, plaintext=plaintext, examples=True)
    configs = []

    async def spawn(*args, **kwargs):
        proc = AsyncMock()
        proc.returncode = 0
        proc.stdout.readline.side_effect = [
            b'"ready"\n',
            b'{"kind":"agent","text":"Thursday at 10"}\n',
            b"null\n",
        ]

        def receive(data):
            config = json.loads(data)
            if not isinstance(config, dict):
                return
            configs.append(config)
            if path := config.get("record_path"):
                with wave.open(path, "wb") as wav:
                    wav.setparams((1, 2, 16000, 0, "NONE", "none"))
                    wav.writeframes(bytes([len(configs), 0]) * 320)

        proc.stdin = SimpleNamespace(write=receive, drain=AsyncMock())
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:

        def wait(id):
            for _ in range(100):
                run = client.get("/api/runs/" + id).json()
                if not run["busy"]:
                    return run
                time.sleep(0.02)
            pytest.fail("Recording run did not finish")

        project = client.get("/api/project").json()
        cases = project["definition"]["scenarios"]
        cases[1].update(target="pipecat-speech", repeats=2)
        assert client.put(
            "/api/project",
            json={"definition": project["definition"], "revision": project["revision"]},
        ).is_success
        for data in (
            {"selection": "booking", "record": True},
            {"selection": "confirm", "target": "pipecat-audio", "record": True},
            {"selection": "confirm", "record": "true"},
        ):
            assert client.post("/api/runs", json=data).status_code == 422
        assert not client.get("/api/runs").json()
        params = {"selection": "confirm", "key": "first"}
        plain = client.post("/api/runs", json=params).json()["ids"][0]
        assert wait(plain)["verdict"] == "pass"
        assert all(c["record_path"] is None for c in configs)
        assert not list((tmp_path / ".agent-studio").glob("*.wav"))
        assert client.post("/api/runs", json={**params, "record": True}).status_code == 422
        params.update(record=True, key="second")
        id = client.post("/api/runs", json=params).json()["ids"][0]
        run = wait(id)
        assert run["verdict"] == "pass"
        assert [a["recording"] for a in run["attempts"]] == ["available", "available"]
        assert str(tmp_path) not in json.dumps(run)
        url = f"/api/runs/{id}/recordings/"
        first = client.get(url + "1")
        assert first.content.startswith(b"RIFF") and first.headers["content-type"] == "audio/wav"
        assert first.headers["cache-control"] == "no-store"
        assert client.get(url + "1", headers={"Origin": "https://example.org"}).status_code == 403
        assert client.get(url + "1", headers={"Range": "bytes=0-3"}).content == b"RIFF"
        assert client.get(url + "0").status_code == 422
        assert client.get(url + "3").status_code == 422
        second = client.get(url + "2").content
        assert second != first.content
        file = tmp_path / ".agent-studio" / f"{id}-2.wav"
        if plaintext:
            assert file.stat().st_mode & 0o077 == 0
            moved = file.rename(tmp_path / "moved.wav")
            assert wait(id)["attempts"][1]["recording"] == "missing"
            file.symlink_to(moved)
            assert client.get(url + "2").status_code == 422
            assert wait(id)["attempts"][1]["recording"] == "missing"
            file.unlink()
        else:
            assert not file.exists()
            assert second not in (file.parent / "history.sqlite").read_bytes()
            assert client.get(url + "2", headers={"Range": "bytes=-16"}).content == second[-16:]
            assert client.get(url + "2", headers={"Range": "bytes=99999-"}).status_code == 416
        assert client.post(url + "1/delete", json={}).is_success
        assert client.get(url + "1").status_code == 422
        assert client.post("/api/runs/" + id + "/rejudge", json={}).is_success
        after = wait(id)
        if plaintext:
            moved.rename(file)
        assert wait(id)["attempts"][1]["recording"] == "available"
        assert len(configs) == 4 and len(after["grades"]) == 2
        assert after["attempts"][0]["recording"] == "deleted"
        assert after["attempts"][0]["events"] == run["attempts"][0]["events"]
        assert client.get(url + "2").content == second
        assert len(list((tmp_path / ".agent-studio").glob("*.wav"))) == int(plaintext)


async def test_cancelled_attempt_discards_partial_recording(tmp_path, monkeypatch):
    from agent_studio.voice_worker import VoiceProcess

    pytest.importorskip("pipecat")
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    started = asyncio.Event()

    async def start(worker):
        os.write(worker.record_fd, b"partial recording")
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(VoiceProcess, "start", start)
    try:
        (id,) = studio.launch("confirm", "", "pipecat-speech", False, None, record=True)
        job = studio.jobs[id]
        await asyncio.wait_for(started.wait(), 2)
        job.cancel()
        await job
        assert studio.get(id)["attempts"][0]["recording"] == "unavailable"
        assert not list((tmp_path / ".agent-studio").rglob("*.wav"))
        with pytest.raises(ValueError, match="unavailable"):
            studio.recording(id, 1)
    finally:
        await studio.stop()


async def test_restart_discards_only_uncommitted_audio(tmp_path):
    pytest.importorskip("pipecat")
    init(tmp_path, plaintext=True)
    studio = Workspace(tmp_path)
    id = "a" * 32
    studio.store(
        {
            "id": id,
            "busy": True,
            "execution": "running",
            "record": True,
            "attempts": [
                {"execution": "completed", "recording": "available"},
                {"execution": "running", "recording": "pending"},
            ],
            "grades": [],
            "scenario": {"checks": []},
        }
    )
    folder = tmp_path / ".agent-studio"
    saved = folder / f"{id}-1.wav"
    pending = folder / f"{id}-2.wav"
    saved.write_bytes(b"completed audio")
    await studio.stop()
    studio = Workspace(tmp_path)
    try:
        # The worker can outlive the parent and still be writing during recovery.
        with pending.open("wb") as worker:
            worker.write(b"partial audio")
            worker.flush()
            studio.recover()
            worker.write(b"late audio")
        assert not pending.exists()
        assert studio.recording(id, 1).read_bytes() == b"completed audio"
        run = studio.get(id)
        assert not run["busy"]
        assert run["attempts"][1]["recording"] == "unavailable"
    finally:
        await studio.stop()


async def test_oversized_recording_drains_and_keeps_result(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from agent_studio import workspace
    from agent_studio.sdk import Event
    from agent_studio.voice_worker import VoiceProcess

    pytest.importorskip("pipecat")
    init(tmp_path, examples=True)
    monkeypatch.setattr(workspace, "MAX_AUDIO_BYTES", 64)
    finished = []

    async def start(worker):
        worker.process = SimpleNamespace(returncode=0)

    async def turn(worker, text):
        yield Event(kind="agent", text="Thursday at 10")

    async def close(worker):
        def write():
            with os.fdopen(os.dup(worker.record_fd), "wb") as output:
                output.write(bytes(1024 * 1024))
            finished.append(True)

        await asyncio.to_thread(write)

    monkeypatch.setattr(VoiceProcess, "start", start)
    monkeypatch.setattr(VoiceProcess, "turn", turn)
    monkeypatch.setattr(VoiceProcess, "close", close)
    studio = Workspace(tmp_path)
    try:
        (run_id,) = studio.launch("confirm", "", "pipecat-speech", False, None, record=True)
        await studio.jobs[run_id]
        run = studio.get(run_id)
        assert finished and run["execution"] == "completed" and run["verdict"] == "pass"
        part = run["attempts"][0]
        assert part["recording"] == "unavailable" and "128 MiB" in part["recording_error"]
        assert not studio.db.execute("SELECT 1 FROM recordings").fetchall()
    finally:
        await studio.stop()


def test_cli_rejects_broken_wav_chunk(tmp_path, monkeypatch, capsys):
    file = tmp_path / "invalid.wav"
    # The advertised JUNK chunk extends past the RIFF container.
    file.write_bytes(b"RIFF\x0c\0\0\0WAVEJUNK\x80\0\0\0")
    monkeypatch.setattr("sys.argv", ["agent-studio", "audio_turn", "a" * 32, "1", str(file)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    assert "Expected a mono" in capsys.readouterr().err


def test_cli_audio_turn(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(cli, "call", lambda method, path, **data: sent.append((path, data)))
    file = str(tmp_path / "caller.wav")
    monkeypatch.setattr("sys.argv", ["agent-studio", "audio_turn", "a" * 32, "2", file])
    for rate in (8000, 16000):
        with wave.open(file, "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", "none"))
            wav.writeframes(b"ab")
        if rate == 8000:
            with pytest.raises(SystemExit):
                cli.main()
        else:
            cli.main()
    assert sent == [("runs/" + "a" * 32 + "/audio-turn", {"turn": 2, "pcm": "YWI="})]
    monkeypatch.setattr("sys.argv", [*cli.sys.argv, "--window", "b" * 32])
    cli.main()
    assert sent[-1][1] == {"turn": 2, "pcm": "YWI=", "window": "b" * 32}


async def test_mcp_null_window_cannot_become_a_regular_turn(monkeypatch):
    from mcp import Client

    calls = []
    monkeypatch.setattr(cli, "call", lambda *args, **data: calls.append(data) or {"accepted": True})
    args = {"id": "a" * 32, "turn": 2, "pcm": "YWI="}
    async with Client(cli.mcp_server()) as client:
        assert (await client.call_tool("audio_turn", dict(args, window=None))).is_error
        assert not calls
        assert not (await client.call_tool("audio_turn", args)).is_error
        assert calls == [{"turn": 2, "pcm": "YWI="}]


@pytest.mark.parametrize("target", ["pipecat-audio", "pipecat-speech", "demo"])
def test_manual_audio_turn(tmp_path, monkeypatch, target):
    pytest.importorskip("pipecat")
    init(tmp_path, examples=True)
    pcm = base64.b64encode(b"ab" * 16000).decode()

    async def respond(self, value):
        assert value == {"pcm": pcm, "duration_ms": 1000}
        yield Event(kind="recognition", text="Friday")
        yield Event(kind="agent", text="Thursday at 10")

    monkeypatch.setattr(VoiceProcess, "start", AsyncMock())
    monkeypatch.setattr(VoiceProcess, "turn", respond)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        body = {"selection": "confirm", "target": target, "manual": True}
        path = "/api/runs/" + client.post("/api/runs", json=body).json()["ids"][0]

        def waiting(number):
            for _ in range(100):
                run = client.get(path).json()
                if run["execution"] == "waiting" and run.get("audio_turn") == number:
                    return run
                time.sleep(0.01)
            pytest.fail(run["execution"])

        def post(value, turn=1):
            return client.post(path + "/audio-turn", json={"turn": turn, "pcm": value})

        if target == "demo":
            waiting(None)
            assert post(pcm).status_code == 422
            return
        waiting(1)
        for invalid in ("", "%%%!", "YQ==", "a" * 1_290_000):
            response = post(invalid)
            assert response.status_code in (413, 422)
            assert not invalid or invalid not in response.text
        assert post(pcm, True).status_code == 422
        assert post(pcm, 2).status_code == 422
        assert post(pcm).is_success
        run = waiting(2)
        assert post(pcm).status_code == 422
        assert pcm not in json.dumps(run)
        caller, heard, reply = run["attempts"][0]["events"]
        assert caller["data"] == {"source": "audio", "duration_ms": 1000}
        assert heard["text"] == "Friday" and reply["kind"] == "agent"
        assert client.post(path + "/turn", json={"text": None}).is_success


async def test_interruptions_keep_turn_numbers_across_attempts_and_rejudging(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    calls = []

    async def respond(self, value):
        calls.append(value)
        if isinstance(value, dict):
            from agent_studio.adapters import PipecatResult

            yield Event(kind="tool", name="book", data={"day": "Friday"})
            yield Event(kind="generated", text="Old draft")
            yield Event(kind="interruption", data={"status": "sent"})
            yield Event(kind="interruption", data={"status": "reported"})
            yield PipecatResult(name="book", data={"day": "Friday", "turns_back": 40}, turns_back=1)
            yield Event(kind="agent", text="Corrected")
        else:
            yield Event(kind="agent", text="Done")

    monkeypatch.setattr(VoiceProcess, "start", AsyncMock())
    monkeypatch.setattr(VoiceProcess, "turn", respond)
    try:
        project = studio.project()
        scenario = project["definition"]["scenarios"][0]
        scenario.update(
            target="pipecat-speech",
            turns=["Hello", "Question", "Correction", "Thanks"],
            repeats=2,
            interrupt={"turn": 3, "after_ms": 250},
            checks=[
                {
                    "kind": "interruption",
                    "name": "Respond to caller",
                    "turn": 3,
                    "expect": "reported",
                },
                {"kind": "contains", "name": "Confirm", "turn": 3, "expect": "Corrected"},
                {
                    "kind": "result",
                    "name": "Original booking",
                    "turn": 2,
                    "tool": "book",
                    "field": "day",
                    "expect": "Friday",
                },
            ],
        )
        studio.save(project["revision"], None, project["definition"])
        (run_id,) = studio.launch(scenario["id"], "", None, False, None)
        await studio.jobs[run_id]
        assert (
            calls
            == ["Hello", {"text": "Question", "interrupt": "Correction", "after_ms": 250}, "Thanks"]
            * 2
        )
        run = studio.snapshot(run_id)
        assert run["execution"] == "completed" and run["verdict"] == "pass"
        for attempt in run["attempts"]:
            assert [e["turn"] for e in attempt["events"]] == [1, 1, 2, 2, 2, 3, 3, 3, 2, 3, 4, 4]
            assert "turns_back" not in attempt["events"][8]
            assert attempt["events"][8]["data"]["turns_back"] == 40
        scenario["checks"][0]["turn"] = 2
        studio.save(studio.project()["revision"], None, project["definition"])
        studio.rejudge(run_id)
        await studio.jobs[run_id]
        assert [g["verdict"] for g in studio.get(run_id)["grades"]] == ["pass", "inconclusive"]
        assert len(calls) == 6
    finally:
        await studio.stop()


async def test_partial_recognition_is_only_in_active_snapshots(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    monkeypatch.setattr(VoiceProcess, "start", AsyncMock())
    monkeypatch.setattr(VoiceProcess, "write", AsyncMock())
    steps = iter(
        [
            (None, {"partial": "Fry"}),
            ((1, "Fry"), {"partial": "Fried egg"}),
            ((1, "Fried egg"), {"kind": "interruption", "data": {"status": "sent"}}),
            (None, {"partial": "Thurs"}),
            ((2, "Thurs"), {"kind": "recognition", "text": "Friday"}),
            (None, {"kind": "agent", "text": "Confirmed"}),
            (None, {"partial": "Discard me"}),
            ((2, "Discard me"), None),
        ]
    )

    async def read(self):
        expected, item = next(steps)
        snapshot = studio.snapshot(run_id)
        assert "live" not in snapshot and "audio_turn" not in snapshot
        assert "partial_recognition" not in studio.get(run_id)
        if expected:
            turn, text = expected
            assert snapshot["partial_recognition"] == {"attempt": 1, "turn": turn, "text": text}
        else:
            assert "partial_recognition" not in snapshot
        return item

    monkeypatch.setattr(VoiceProcess, "read", read)
    try:
        project = studio.project()
        scenario = project["definition"]["scenarios"][0]
        scenario.update(
            target="pipecat-speech",
            turns=["Hello", "Correction"],
            interrupt={"turn": 2, "after_ms": 250},
        )
        studio.save(project["revision"], None, project["definition"])
        (run_id,) = studio.launch(scenario["id"], "", None, False, None)
        await studio.jobs[run_id]
        run = studio.snapshot(run_id)
        assert run["execution"] == "completed"
        assert "partial_recognition" not in run
        assert [e["kind"] for e in run["attempts"][0]["events"]] == [
            "caller",
            "caller",
            "interruption",
            "recognition",
            "agent",
        ]
        assert all(
            text not in json.dumps(run) for text in ["Fry", "Fried egg", "Thurs", "Discard me"]
        )
    finally:
        await studio.stop()


@pytest.mark.parametrize("provider", ["deepgram", "elevenlabs"])
async def test_hosted_caller_profile(monkeypatch, provider):

    import httpx

    from agent_studio.providers import synthesize

    monkeypatch.setenv("STUDIO_TTS_LOCAL_URL", provider)
    monkeypatch.delenv("STUDIO_TTS_LOCAL_VOICE")
    if provider == "elevenlabs":
        with pytest.raises(ValueError, match="voice ID"):
            speech_profiles("TTS")
        monkeypatch.setenv("STUDIO_TTS_LOCAL_VOICE", "../other")
        with pytest.raises(ValueError, match="voice ID"):
            speech_profiles("TTS")
        monkeypatch.setenv("STUDIO_TTS_LOCAL_VOICE", "SampleId")
    profile = speech_profiles("TTS")["local"]
    assert profile.identity()["provider"] == provider
    assert "secret-" not in json.dumps(profile.identity())
    for key, value in profile.environment("TTS").items():
        monkeypatch.setenv(key, value)
    pcm = bytes([1, 2]) * 1600

    def service(request):
        assert request.method == "POST"
        if provider == "deepgram":
            assert request.url.host == "api.deepgram.com" and request.url.path == "/v1/speak"
            assert request.headers["authorization"] == "Token secret-synthesis"
            assert dict(request.url.params) == {
                "model": "synth",
                "encoding": "linear16",
                "container": "none",
                "sample_rate": "16000",
            }
            assert json.loads(request.content) == {"text": "Thursday"}
        else:
            assert (
                str(request.url)
                == "https://api.elevenlabs.io/v1/text-to-speech/SampleId?output_format=pcm_16000"
            )
            assert request.headers["xi-api-key"] == "secret-synthesis"
            assert json.loads(request.content) == {"text": "Thursday", "model_id": "synth"}
        return httpx.Response(200, content=pcm)

    audio = await synthesize("Thursday", httpx.MockTransport(service))
    with wave.open(audio, "rb") as wav:
        assert wav.getparams()[:4] == (1, 2, 16000, 1600)
        assert wav.readframes(1600) == pcm

    pcm = b"x"
    with pytest.raises(ValueError, match="PCM16"):
        await synthesize("Thursday", httpx.MockTransport(service))
    chunks = []

    class LongAudio(httpx.AsyncByteStream):
        async def __aiter__(self):
            for n in range(8):
                chunks.append(n)
                yield b"x" * 1_000_000

    def oversized(request):
        return httpx.Response(200, stream=LongAudio())

    with pytest.raises(ValueError, match="PCM16"):
        await synthesize("Thursday", httpx.MockTransport(oversized))
    assert chunks == [0, 1]
    chunks.clear()

    def compressed(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=LongAudio())

    with pytest.raises(ValueError, match="encoding"):
        await synthesize("Thursday", httpx.MockTransport(compressed))
    assert not chunks
    monkeypatch.delenv("STUDIO_TTS_LOCAL_KEY")
    with pytest.raises(ValueError, match="LOCAL_KEY"):
        speech_profiles("TTS")


@pytest.mark.parametrize("recognizer", ["deepgram", "openai", "elevenlabs"])
async def test_encrypted_speech_keys_only_reach_selected_workers(tmp_path, monkeypatch, recognizer):
    from pydantic import SecretStr

    monkeypatch.setenv("STUDIO_STT_CLOUD_URL", recognizer)

    pytest.importorskip("pipecat")
    init(tmp_path, examples=True)
    for prefix in ("STUDIO_TTS_LOCAL_", "STUDIO_STT_CLOUD_"):
        monkeypatch.delenv(prefix + "KEY")
        monkeypatch.setenv(prefix + "KEY_SOURCE", "workspace")
    monkeypatch.setenv("STUDIO_TTS_LOCAL_URL", "elevenlabs")
    sent = []

    async def start(session):
        sent.append(session.speech_env.copy())

    async def turn(session, text):
        yield Event(kind="agent", text="Thursday at 10")

    monkeypatch.setattr(VoiceProcess, "start", start)
    monkeypatch.setattr(VoiceProcess, "turn", turn)
    args = ("confirm", "", "pipecat-speech", False)
    studio = Workspace(tmp_path)
    try:
        with pytest.raises(ValueError, match="tts.local"):
            studio.launch(*args, "missing", tts="local")
        saved = studio.change_key("tts.local", "elevenlabs", "", SecretStr("secret-one"))
        with pytest.raises(ValueError, match="stt.cloud"):
            studio.launch(*args, "missing", tts="local", stt="cloud")
        assert not studio.jobs and not sent
        saved = studio.change_key(
            "tts.local", "elevenlabs", saved["revision"], SecretStr("secret-two")
        )
        studio.change_key("stt.cloud", recognizer, "", SecretStr("secret-three"))
    finally:
        await studio.stop()

    studio = Workspace(tmp_path)
    try:
        (hosted,) = studio.launch(*args, "hosted", tts="local", stt="cloud")
        await studio.jobs[hosted]
        (offline,) = studio.launch(*args, "offline")
        await studio.jobs[offline]
        assert sent[0]["STUDIO_TTS_KEY"] == "secret-two"
        assert sent[0]["STUDIO_STT_URL"] == recognizer
        assert sent[0]["STUDIO_STT_KEY"] == "secret-three"
        assert not any(k.endswith("_KEY") for k in sent[1])
        assert "secret-" not in json.dumps([studio.get(hosted), studio.project()])
        studio.change_key("tts.local", "elevenlabs", saved["revision"])
        with pytest.raises(ValueError, match="tts.local"):
            studio.launch(*args, "deleted", tts="local")
    finally:
        await studio.stop()


def test_workspace_speech_credential_binding(tmp_path, monkeypatch):
    init(tmp_path, examples=True)
    monkeypatch.setenv("STUDIO_TTS_URL", "deepgram")
    monkeypatch.setenv("STUDIO_TTS_MODEL", "example")
    monkeypatch.setenv("STUDIO_TTS_KEY_SOURCE", "workspace")
    data = {"role": "tts.default", "provider": "deepgram", "key": "secret-key"}
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        project = client.get("/api/project").json()
        definition = project["definition"]
        definition["scenarios"][1]["target"] = "pipecat-speech"
        assert client.put(
            "/api/project", json={"revision": project["revision"], "definition": definition}
        ).is_success
        blocked = client.post("/api/runs", json={"selection": "booking"})
        assert blocked.status_code == 422 and "tts.default" in blocked.text
        assert client.get("/api/runs").json() == []
        assert client.post("/api/inference-keys", json=data).json()["active"]
    monkeypatch.setenv("STUDIO_TTS_URL", "elevenlabs")
    monkeypatch.setenv("STUDIO_TTS_VOICE", "example")
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        state = client.get("/api/project").json()["inference_keys"]["tts.default"]
        assert not state["active"] and state["saved_provider"] == "deepgram"
        assert (
            client.post(
                "/api/inference-keys", json={**data, "revision": state["revision"]}
            ).status_code
            == 422
        )
    monkeypatch.setenv("STUDIO_TTS_KEY", "fixture")
    with pytest.raises(ValueError, match="without STUDIO_TTS_KEY"):
        speech_profiles("TTS")
    monkeypatch.delenv("STUDIO_TTS_KEY")
    monkeypatch.setenv("STUDIO_TTS_URL", "https://example.org/v1")
    with pytest.raises(ValueError, match="hosted speech preset"):
        speech_profiles("TTS")


def test_client_uses_speech_profile_variables(monkeypatch):
    monkeypatch.setattr(cli, "call", lambda method, path, **fields: fields)
    assert cli.save_inference_key("stt.cloud")["key"] == "secret-recognition"
    monkeypatch.setenv("STUDIO_TTS_KEY", "fixture")
    assert cli.save_inference_key("tts.default")["key"] == "fixture"
    with pytest.raises(cli.StudioInputError):
        cli.save_inference_key("tts.cloud.other")


@pytest.mark.parametrize("plaintext", [False, True])
def test_missing_speech_key_recovery(tmp_path, monkeypatch, plaintext):
    init(tmp_path, plaintext=plaintext, examples=True)
    monkeypatch.delenv("STUDIO_STT_CLOUD_KEY")
    monkeypatch.setenv("STUDIO_STT_CLOUD_KEY_SOURCE", "workspace")
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        response = client.post(
            "/api/runs", json={"selection": "confirm", "target": "pipecat-speech", "stt": "cloud"}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert "stt.cloud" in detail
        assert ("Encrypt" in detail) == plaintext
        assert ("Settings" in detail) != plaintext
        assert client.get("/api/runs").json() == []


@pytest.mark.parametrize("provider", ["elevenlabs", "openai"])
async def test_hosted_recognition(monkeypatch, provider):
    import httpx

    from agent_studio.providers import SpeechRequestError, transcribe

    monkeypatch.setenv("STUDIO_STT_CLOUD_URL", provider)
    monkeypatch.setenv(
        "STUDIO_STT_CLOUD_MODEL", "scribe_v2" if provider == "elevenlabs" else "gpt-transcribe"
    )
    profile = speech_profiles("STT")["cloud"]
    monkeypatch.delenv("STUDIO_STT_CLOUD_KEY")
    with pytest.raises(ValueError, match="CLOUD_KEY"):
        speech_profiles("STT")

    for name, value in profile.environment("STT").items():
        monkeypatch.setenv(name, value)

    def service(request):
        assert request.method == "POST"
        assert request.headers["accept-encoding"] == "identity"
        assert b'name="file"; filename="turn.wav"' in request.content
        assert b"RIFF" in request.content
        if provider == "elevenlabs":
            assert str(request.url) == "https://api.elevenlabs.io/v1/speech-to-text"
            assert request.headers["xi-api-key"] == "secret-recognition"
            assert "authorization" not in request.headers
            assert b'name="model_id"\r\n\r\nscribe_v2' in request.content
            assert b'name="tag_audio_events"\r\n\r\nfalse' in request.content
        else:
            assert str(request.url) == "https://api.openai.com/v1/audio/transcriptions"
            assert request.headers["authorization"] == "Bearer secret-recognition"
            assert "xi-api-key" not in request.headers
            assert b'name="model"\r\n\r\ngpt-transcribe' in request.content
        return httpx.Response(200, json={"text": "Friday", "edited_transcript": "Monday"})

    assert await transcribe(b"RIFF", httpx.MockTransport(service)) == "Friday"
    for data in (
        {"text": " "},
        {"text": ["Friday"]},
        {"text": "a" * 1048577},
        {"edited_transcript": "Monday"},
    ):
        with pytest.raises(ValueError):
            await transcribe(
                b"RIFF", httpx.MockTransport(lambda _, value=data: httpx.Response(200, json=value))
            )
    with pytest.raises(UnicodeError):
        await transcribe(
            b"RIFF",
            httpx.MockTransport(lambda _: httpx.Response(200, content=rb'{"text":"\ud800"}')),
        )
    with pytest.raises(SpeechRequestError, match="stt"):
        await transcribe(b"RIFF", httpx.MockTransport(lambda _: httpx.Response(429)))
    monkeypatch.delenv("STUDIO_STT_KEY")
    with pytest.raises(ValueError, match="recognition key"):
        await transcribe(b"RIFF", httpx.MockTransport(service))

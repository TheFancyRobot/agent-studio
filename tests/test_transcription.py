"""Local Studio owns only the Wyoming transcription process it starts."""

import asyncio
import os
import socket
import sys
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_studio import transcription
from agent_studio.api import create_app
from agent_studio.workspace import init


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    pytest.importorskip("wyoming")
    for name in tuple(os.environ):
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("STUDIO_VAPI_TEST_KEY", "must-stay-private")
    monkeypatch.setenv("WYOMING_WHISPER_HASS_TOKEN", "also-private")
    root = tmp_path / "agent-studio" / "wyoming" / str(port)
    root.mkdir(parents=True, mode=0o700)
    (root / "base").mkdir()
    for file in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
        (root / "base" / file).touch()
    (root / "bin").mkdir()
    # Emulate the external runtime with a real listener and no model or download.
    python = root / "bin/python"
    python.write_text(
        f"#!{sys.executable}\n"
        + """
import os, socket, sys, time
from pathlib import Path
assert sys.argv[1:4] == ["-I", "-m", "wyoming_faster_whisper"]
assert "--local-files-only" in sys.argv
assert os.environ["HF_HUB_OFFLINE"] == "1"
assert not any(key.startswith(("STUDIO_", "WYOMING_")) for key in os.environ)
scratch = Path(os.environ["TMPDIR"])
assert not scratch.stat().st_mode & 0o077
(scratch / "speech.wav").touch()
Path("scratch").write_text(str(scratch))
with open("starts", "a") as file:
    print(os.getpid(), file=file)
if Path("fail").exists():
    sys.exit("sensitive example log")
if Path("stall").exists():
    time.sleep(60)
host, port = sys.argv[sys.argv.index("--uri")+1].removeprefix("tcp://").split(":")
assert host == "127.0.0.1" and port == Path.cwd().name
time.sleep(0.1)
with socket.create_server((host, int(port))) as server:
    while True:
        server.accept()[0].close()
"""
    )
    python.chmod(0o700)
    init(tmp_path)
    return root


def server(path):
    return TestClient(create_app(path), base_url="http://127.0.0.1")


def test_saved_transcription_starts_once_after_unlock_and_stops(tmp_path, bridge):
    port = int(bridge.name)
    with server(tmp_path) as client:
        response = client.post(
            "/api/integrations",
            json={"role": "stt", "provider": f"wyoming://127.0.0.1:{port}/"},
        )
        assert response.is_success
        assert client.get("/api/project").json()["settings_issues"]
        assert not (bridge / "starts").exists()
    with server(tmp_path) as client:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            pass
        for _ in range(2):
            assert not client.get("/api/project?settings=true").json()["settings_issues"]
        [pid] = (bridge / "starts").read_text().splitlines()
        os.kill(int(pid), 0)
        scratch = Path((bridge / "scratch").read_text())
        assert (scratch / "speech.wav").exists()
    assert not scratch.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid), 0)


def test_existing_service_survives_and_overrides_are_respected(tmp_path, bridge, monkeypatch):
    port = int(bridge.name)
    url = f"wyoming://127.0.0.1:{port}"
    with server(tmp_path) as client:
        assert client.post("/api/integrations", json={"role": "stt", "provider": url}).is_success
        assert client.get("/api/project?settings=true").json()["settings_issues"]
    monkeypatch.setenv("STUDIO_STT_URL", "http://localhost:12345/v1")
    monkeypatch.setenv("STUDIO_STT_MODEL", "override")
    with server(tmp_path) as client:
        assert not client.get("/api/project").json()["settings_issues"]
    monkeypatch.setenv("STUDIO_STT_URL", url)
    with socket.create_server(("127.0.0.1", port)) as existing:
        with server(tmp_path) as client:
            assert not client.get("/api/project").json()["settings_issues"]
        with socket.create_connection(existing.getsockname(), timeout=1):
            pass
    assert not (bridge / "starts").exists()


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_shared_profiles_only_launch_once(tmp_path, bridge, monkeypatch, host):
    url = f"wyoming://{host}:{bridge.name}"
    monkeypatch.setenv("STUDIO_STT_PROFILES", "one,two")
    monkeypatch.setenv("STUDIO_STT_ONE_URL", url)
    monkeypatch.setenv("STUDIO_STT_TWO_URL", url + "/")
    with server(tmp_path) as client:
        assert not client.get("/api/project").json()["settings_issues"]
        assert len((bridge / "starts").read_text().splitlines()) == 1


async def test_simultaneous_startup_rechecks_the_port_under_lock(bridge, monkeypatch):
    monkeypatch.setenv("STUDIO_STT_URL", f"wyoming://127.0.0.1:{bridge.name}")
    async with AsyncExitStack() as first, AsyncExitStack() as second:
        assert await asyncio.gather(
            transcription.check({}, first), transcription.check({}, second)
        ) == [[], []]
        assert len((bridge / "starts").read_text().splitlines()) == 1


@pytest.mark.parametrize("case", ["missing", "unsafe", "shared", "studio", "tts", "no_voice"])
def test_no_launch_on_unavailable_or_reserved_endpoint(tmp_path, bridge, monkeypatch, case):
    url = f"wyoming://127.0.0.1:{bridge.name}"
    if case != "tts":
        monkeypatch.setenv("STUDIO_STT_URL", url)
    if case == "missing":
        (bridge / "base/model.bin").unlink()
    elif case == "unsafe":
        bridge.chmod(0o755)
    elif case == "studio":
        monkeypatch.setenv("STUDIO_PORT", bridge.name)
    elif case == "no_voice":
        monkeypatch.setattr(transcription, "find_spec", lambda name: None)
    else:
        monkeypatch.setenv("STUDIO_TTS_URL", url)
    with server(tmp_path) as client:
        issues = client.get("/api/project").json()["settings_issues"]
        assert bool(issues) == (case != "tts")
        assert not (bridge / "starts").exists()


@pytest.mark.parametrize("problem", ["fail", "stall"])
def test_failed_start_is_nonblocking_and_recheck_does_not_restart(
    tmp_path, bridge, monkeypatch, capfd, problem
):
    (bridge / problem).touch()
    monkeypatch.setenv("STUDIO_STT_URL", f"wyoming://127.0.0.1:{bridge.name}")
    monkeypatch.setattr(transcription, "START_TIMEOUT", 1)
    with server(tmp_path) as client:
        project = client.get("/api/project").json()
        assert bridge.name in project["settings_issues"][0]
        [pid] = (bridge / "starts").read_text().splitlines()
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), 0)
        assert client.get("/api/project?settings=true").json()["settings_issues"]
        with socket.create_server(("127.0.0.1", int(bridge.name))):
            assert not client.get("/api/project?settings=true").json()["settings_issues"]
        assert (bridge / "starts").read_text().splitlines() == [pid]
    assert "sensitive example log" not in capfd.readouterr().err

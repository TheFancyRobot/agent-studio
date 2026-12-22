"""Local Studio owns only the Wyoming transcription process it starts."""

import asyncio
import hashlib
import os
import socket
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from agent_studio import transcription
from agent_studio.api import create_app
from agent_studio.workspace import init


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(transcription, "_recognizer", AsyncMock(return_value=True))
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


SETUP = "/api/integrations/transcription"
WEB = {"Origin": "http://127.0.0.1", "X-Studio-Client": "web"}


def approve(client, port, action="install"):
    project = client.get("/api/project?settings=true").json()
    assert project["transcription_setup"] == [{"port": port, "action": action}]
    return {
        "integration_revision": project["integration_revision"],
        "port": port,
        "action": action,
        "approved": True,
    }


def test_install_requires_current_explicit_same_origin_approval(tmp_path, bridge):
    port = int(bridge.name)
    bridge.rename(tmp_path / "unused")
    url = f"wyoming://localhost:{port}"
    with server(tmp_path) as client:
        saved = client.post("/api/integrations", json={"role": "stt", "provider": url}).json()
        old = approve(client, port)

    with server(tmp_path) as client:
        consent = approve(client, port)
        assert client.post(SETUP, json=old, headers=WEB).status_code == 409
        assert client.post(SETUP, json=consent).status_code == 403
        for header in ("Origin", "X-Studio-Client"):
            assert (
                client.post(SETUP, json=consent, headers={header: WEB[header]}).status_code == 403
            )
        for change in (
            {"approved": False},
            {"approved": 1},
            {"approved": "true"},
            {"action": "start"},
            {"port": 1},
            {"command": "custom"},
            {"model": "other"},
        ):
            res = client.post(SETUP, json=consent | change, headers=WEB)
            assert res.status_code in (403, 409, 422)
        consent.pop("approved")
        assert client.post(SETUP, json=consent, headers=WEB).status_code == 422
        assert client.post(
            "/api/integrations/remove",
            json={
                "role": "stt",
                "revision": saved["revision"],
            },
        ).is_success
        assert client.post(SETUP, json=consent | {"approved": True}, headers=WEB).status_code == 409
        assert not bridge.exists()


def test_install_partial_retry_and_offline_reuse(tmp_path, bridge, monkeypatch):
    from agent_studio import whisper_setup

    port = int(bridge.name)
    template = bridge.rename(tmp_path / "template")
    calls = []

    async def runtime(stage):
        calls.append("uv")
        pkg = stage / "runtime/lib/python3/site-packages/wyoming_faster_whisper"
        pkg.mkdir(parents=True)
        (pkg / "__main__.py").touch()
        (template / "bin").rename(stage / "runtime/bin")

    async def download(client, path):
        calls.append(path.name)
        path.touch()
        if path.name == "model.bin" and calls.count("model.bin") == 1:
            raise ValueError("Failed verification")

    monkeypatch.setattr(
        whisper_setup,
        "FILES",
        {name: (0, hashlib.sha256(b"").hexdigest()) for name in whisper_setup.FILES},
    )
    monkeypatch.setattr(whisper_setup, "_runtime", runtime)
    monkeypatch.setattr(whisper_setup, "_download", download)
    monkeypatch.setenv("STUDIO_STT_URL", f"wyoming://127.0.0.1:{port}")
    with server(tmp_path) as client:
        body = approve(client, port)
        assert not bridge.exists() and not calls
        res = client.post(SETUP, json=body, headers=WEB)
        assert res.status_code == 422 and "Failed verification" in res.text
        assert not (bridge / "base/model.bin").exists()
        assert {p.name for p in bridge.iterdir()} == {"base", "runtime"}
        assert bridge.stat().st_mode & 0o077 == 0
        assert not (bridge / "starts").exists()
    with server(tmp_path) as client:
        body = approve(client, port)
        assert calls == ["uv", *whisper_setup.FILES]
        res = client.post(SETUP, json=body, headers=WEB)
        assert res.is_success and not res.json()["transcription_setup"]
        assert not res.json()["settings_issues"]
        assert client.post(SETUP, json=body, headers=WEB).status_code == 409
        assert len((bridge / "starts").read_text().splitlines()) == 1
    with server(tmp_path) as client:
        assert not client.get("/api/project").json()["settings_issues"]
        assert len((bridge / "starts").read_text().splitlines()) == 2
        assert calls == ["uv", *whisper_setup.FILES, "model.bin"]


def test_start_permission_cannot_install_and_listener_wins(tmp_path, bridge, monkeypatch):
    from agent_studio import whisper_setup

    async def forbidden(root):
        pytest.fail("Unexpected installation")

    monkeypatch.setattr(whisper_setup, "install", forbidden)
    port = int(bridge.name)
    with server(tmp_path) as client:
        client.post(
            "/api/integrations",
            json={
                "role": "stt",
                "provider": f"wyoming://127.0.0.1:{port}",
            },
        )
        body = approve(client, port, "start")
        (bridge / "base/config.json").unlink()
        assert client.post(SETUP, json=body, headers=WEB).status_code == 422
        body = approve(client, port)
        with socket.create_server(("127.0.0.1", port)):
            res = client.post(SETUP, json=body, headers=WEB)
            assert res.is_success and not res.json()["transcription_setup"]
        assert not (bridge / "starts").exists()


@pytest.mark.parametrize("case", ["symlink", "shared", "own-port", "synthesis"])
def test_no_offer_for_unsafe_setup(tmp_path, bridge, monkeypatch, case):
    port = int(bridge.name)
    url = f"wyoming://127.0.0.1:{port}"
    monkeypatch.setenv("STUDIO_STT_URL", url)
    (bridge / "base/config.json").unlink()
    if case == "symlink":
        (bridge / "base").rename(tmp_path / "untrusted")
        (bridge / "base").symlink_to(tmp_path / "untrusted")
    elif case == "shared":
        bridge.chmod(0o755)
    elif case == "own-port":
        monkeypatch.setenv("STUDIO_PORT", str(port))
    else:
        monkeypatch.setenv("STUDIO_TTS_URL", url)
    with server(tmp_path) as client:
        p = client.get("/api/project?settings=true").json()
        assert p["settings_issues"] and not p["transcription_setup"]
        assert not (bridge / "starts").exists()


@pytest.mark.parametrize("case", ["ok", "bad_hash", "oversize", "redirect"])
async def test_only_pinned_verified_model_downloads(tmp_path, monkeypatch, case):
    import httpx

    from agent_studio import whisper_setup

    def respond(request):
        if request.url.host == "huggingface.co":
            assert str(request.url) == whisper_setup.MODEL + "/model.bin"
            host = "localhost" if case == "redirect" else "cdn.hf.co"
            return httpx.Response(302, headers={"location": f"https://{host}/file"})
        assert request.url.host == "cdn.hf.co"
        return httpx.Response(
            200, content={"oversize": b"abcde", "bad_hash": b"bad"}.get(case, b"abc")
        )

    path = tmp_path / "model.bin"
    monkeypatch.setattr(
        whisper_setup, "FILES", {path.name: (3, hashlib.sha256(b"abc").hexdigest())}
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        if case == "ok":
            await whisper_setup._download(client, path)
            assert path.read_bytes() == b"abc"
        else:
            with pytest.raises(ValueError, match="verification"):
                await whisper_setup._download(client, path)


def test_approval_in_progress_blocks_duplicates_and_rechecks_profile(tmp_path, bridge, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from agent_studio import whisper_setup

    (bridge / "base/model.bin").unlink()
    port = int(bridge.name)
    started, finish = Event(), Event()

    async def slow_install(root):
        started.set()
        assert await asyncio.to_thread(finish.wait, 5)
        (root / "base/model.bin").touch()

    monkeypatch.setattr(whisper_setup, "install", slow_install)
    with server(tmp_path) as client, ThreadPoolExecutor(1) as thread:
        saved = client.post(
            "/api/integrations",
            json={
                "role": "stt",
                "provider": f"wyoming://127.0.0.1:{port}",
            },
        ).json()
        body = approve(client, port)
        task = thread.submit(client.post, SETUP, json=body, headers=WEB)
        try:
            assert started.wait(3)
            p = client.get("/api/project?settings=true").json()
            assert p["transcription_setup"] == [{"port": port, "action": "busy"}]
            assert client.post(SETUP, json=body, headers=WEB).status_code == 409
            assert client.post(
                "/api/integrations/remove",
                json={
                    "role": "stt",
                    "revision": saved["revision"],
                },
            ).is_success
        finally:
            finish.set()
        assert task.result().status_code == 422
        assert not client.get("/api/project").json()["transcription_setup"]
        assert not (bridge / "starts").exists()


async def test_repair_only_damaged_managed_files(tmp_path, monkeypatch):
    from agent_studio import whisper_setup

    async def runtime(stage):
        package = stage / "runtime/lib/python3/site-packages/wyoming_faster_whisper"
        package.mkdir(parents=True)
        (package / "__main__.py").touch()
        (stage / "runtime/bin").mkdir()
        (stage / "runtime/bin/python").touch()

    async def download(client, path):
        assert path.name == "model.bin"
        path.write_bytes(b"new")

    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime/broken").touch()
    (tmp_path / "base").mkdir()
    (tmp_path / "base/model.bin").write_bytes(b"bad")
    (tmp_path / "base/config.json").write_bytes(b"new")
    monkeypatch.setattr(
        whisper_setup,
        "FILES",
        {name: (3, hashlib.sha256(b"new").hexdigest()) for name in ("config.json", "model.bin")},
    )
    monkeypatch.setattr(whisper_setup, "_runtime", runtime)
    monkeypatch.setattr(whisper_setup, "_download", download)
    assert await whisper_setup.action(tmp_path) == "install"
    await whisper_setup.install(tmp_path)
    assert await whisper_setup.action(tmp_path) == "start"
    assert (tmp_path / "base/model.bin").read_bytes() == b"new"
    assert list(tmp_path.glob("previous-*/runtime/broken"))


def test_occupied_non_recognizer_is_not_an_install_target(tmp_path, bridge, monkeypatch):
    monkeypatch.setattr(transcription, "_recognizer", AsyncMock(return_value=False))
    monkeypatch.setenv("STUDIO_STT_URL", f"wyoming://127.0.0.1:{bridge.name}")
    with socket.create_server(("127.0.0.1", int(bridge.name))), server(tmp_path) as client:
        project = client.get("/api/project").json()
        assert "in use" in project["settings_issues"][0]
        assert not project["transcription_setup"]
        assert not (bridge / "starts").exists()

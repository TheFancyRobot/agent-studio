"""Browser launches use real local workers and disposable histories only."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts, storage, workspace_sessions
from agent_studio.api import create_app
from agent_studio.workspace import init

HOME = "http://127.0.0.1:18801"
OPEN = "/api/workspaces/open"
CLOSE = "/api/workspaces/close"
SECRET = "fictional pizza in Montréal"
WEB = {"X-Studio-Client": "web", "Origin": HOME}


def client(port):
    url = f"http://127.0.0.1:{port}"
    return httpx.Client(base_url=url, headers={**WEB, "Origin": url}, timeout=20, trust_env=False)


def add(api, root):
    checkouts.initialize(root)
    (root / "studio.yaml").write_text(f"version: 1\nproject: {root.name}\nscenarios: []\n")
    return api.post("/api/workspaces", json={"path": str(root)}).raise_for_status().json()["id"]


def start(api, identifier, action="open", password=None):
    body = {"id": identifier, "action": action}
    if password is not None:
        body["passphrase"] = password
        if action == "create":
            body["confirmation"] = password
    return api.post(OPEN, json=body)


def wait_closed(identifier):
    folder = checkouts._registry() / identifier
    for _ in range(150):
        if not checkouts._port(folder):
            try:
                with checkouts.exclusive(folder):
                    return
            except ValueError:
                pass
        time.sleep(0.05)
    pytest.fail("Browser workspace did not stop")


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "home"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    init(root)
    monkeypatch.setenv("STUDIO_KEY_STORE", "keyring")
    with TestClient(create_app(root, port=18801), base_url=HOME, headers=WEB) as api:
        yield api


def test_browser_creates_and_reopens_only_the_selected_history(home, tmp_path, monkeypatch):
    root = tmp_path / "juniper"
    identifier = add(home, root)
    folder = checkouts._registry() / identifier
    initial = home.get("/api/project").json()
    monkeypatch.setenv("STUDIO_KEY_FILE", str(tmp_path / "unrelated.key"))
    monkeypatch.setenv("STUDIO_TARGET_URL", "https://example.invalid/other")
    assert start(home, identifier).json() == {"step": "create"}
    assert (folder / "unopened").is_file()
    assert not (folder / ".agent-studio").exists()
    response = start(home, identifier, "create", SECRET)
    port = response.raise_for_status().json()["port"]
    assert SECRET not in response.text
    assert not (root / ".agent-studio").exists()
    assert not (folder / "unopened").exists()
    assert (folder / ".agent-studio" / storage.HEADER).read_bytes().startswith(storage.WRAPPED)
    assert start(home, identifier).json() == {"port": port}
    with client(port) as opened:
        project = opened.get("/api/project").raise_for_status().json()
        assert project["encrypted"] and project["unlock_mode"] == "passphrase"
        assert project["checkout"] == root.name and not project["accounts"]
        assert not project["managed_roles"]
        assert opened.get("/api/runs").json() == []
        assert opened.post(CLOSE, json={"id": identifier}).json() == {"port": 18801}
        assert home.get("/api/workspaces").json()[0]["port"] is None
    assert start(home, identifier).json() == {"step": "unlock"}
    for mode, secret in [("create", SECRET), ("unlock", "wrong " + SECRET)]:
        response = start(home, identifier, mode, secret)
        assert response.status_code == 422 and SECRET not in response.text
    port = start(home, identifier, "unlock", SECRET).raise_for_status().json()["port"]
    with client(port) as reopened:
        assert reopened.get("/api/project").json()["checkout"] == root.name
    assert home.get("/api/project").json()["source"] == initial["source"]


def test_multiple_switches_return_home_and_stop_with_the_launcher(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    root = tmp_path / "original"
    init(root)
    with TestClient(create_app(root, port=18801), base_url=HOME, headers=WEB) as api:
        a, b = (add(api, tmp_path / name) for name in ("pizza", "bakery"))
        first = start(api, a, "create", SECRET).raise_for_status().json()["port"]
        with client(first) as child:
            second = start(child, b, "create", SECRET + " second").raise_for_status().json()["port"]
            assert first != second
            assert child.post(CLOSE, json={"id": b}).status_code == 422
            assert child.post(CLOSE, json={"id": a}).json()["port"] == 18801
        wait_closed(a)
        with client(second) as other:
            assert other.get("/api/project").json()["checkout"] == "bakery"
            assert any(r["port"] == 18801 for r in other.get("/api/workspaces").json())
            third = start(other, a, "unlock", SECRET).raise_for_status().json()["port"]
            assert third != second
    for identifier in (a, b):
        wait_closed(identifier)


def test_switch_keeps_active_run_and_close_retains_evidence(home, tmp_path):
    root = tmp_path / "appointments"
    identifier = add(home, root)
    (root / "studio.yaml").write_text(Path(storage.__file__).with_name("studio.yaml").read_text())
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda _: start(home, identifier, "create", SECRET), range(2)))
    assert sorted(r.status_code for r in replies) == [200, 422]
    port = next(r.json()["port"] for r in replies if r.is_success)
    with client(port) as opened:
        run = opened.post("/api/runs", json={"selection": "confirm", "manual": True})
        run_id = run.raise_for_status().json()["ids"][0]
        assert start(home, identifier).json() == {"port": port}
        assert opened.post(CLOSE, json={"id": identifier}).status_code == 409
        assert opened.get(f"/api/runs/{run_id}").json()["busy"]
        assert home.get("/api/runs").json() == []
        opened.post(f"/api/runs/{run_id}/cancel", json={}).raise_for_status()
        for _ in range(100):
            if not opened.get(f"/api/runs/{run_id}").json()["busy"]:
                break
            time.sleep(0.05)
        assert opened.post(CLOSE, json={"id": identifier}).is_success
    wait_closed(identifier)
    port = start(home, identifier, "unlock", SECRET).raise_for_status().json()["port"]
    with client(port) as reopened:
        assert reopened.get(f"/api/runs/{run_id}").json()["execution"] == "cancelled"
        assert len(reopened.get("/api/runs").json()) == 1


def test_owner_shutdown_finishes_event_stream_before_stopping_run(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    root = tmp_path / "launcher"
    init(root)
    with ExitStack() as clients:
        with TestClient(create_app(root, port=18801), base_url=HOME, headers=WEB) as api:
            checkout = tmp_path / "appointments"
            identifier = add(api, checkout)
            (checkout / "studio.yaml").write_text(
                Path(storage.__file__).with_name("studio.yaml").read_text()
            )
            port = start(api, identifier, "create", SECRET).raise_for_status().json()["port"]
            child = clients.enter_context(client(port))
            run = child.post("/api/runs", json={"selection": "confirm", "manual": True})
            run_id = run.raise_for_status().json()["ids"][0]
            response = clients.enter_context(child.stream("GET", f"/api/runs/{run_id}/events"))
            lines = response.raise_for_status().iter_lines()
            assert next(lines).startswith("data: ")
        # The browser remains connected while the owner stops its workers.
        assert all(not line or line.startswith("data: ") for line in lines)
    wait_closed(identifier)
    with TestClient(create_app(root, port=18801), base_url=HOME, headers=WEB) as api:
        port = start(api, identifier, "unlock", SECRET).raise_for_status().json()["port"]
        with client(port) as reopened:
            assert reopened.get(f"/api/runs/{run_id}").json()["execution"] == "cancelled"


def test_uses_only_existing_saved_passphrase_and_falls_back_to_web(home, tmp_path, key_store):
    root = tmp_path / "remembered"
    identifier = add(home, root)
    request = workspace_sessions.Start(id=identifier, action="create", passphrase=SECRET)
    with storage.open_history(root, expected_id=identifier, browser=request) as (_, _, folder):
        assert not (folder / storage.REMEMBERED).exists()
        account = storage._account(folder, (folder / storage.HEADER).read_bytes())
        assert (storage.PASSPHRASES, account) not in key_store
    request = workspace_sessions.Start(id=identifier)
    (folder / storage.REMEMBERED).touch()
    key_store[storage.PASSPHRASES, account] = SECRET
    with storage.open_history(root, expected_id=identifier, browser=request) as (_, encrypted, _):
        assert encrypted
    key_store[storage.PASSPHRASES, account] = "obsolete"
    with (
        pytest.raises(storage.PassphraseRequired, match="unlock"),
        storage.open_history(root, expected_id=identifier, browser=request),
    ):
        pytest.fail("Unexpected automatic unlock")
    assert key_store[storage.PASSPHRASES, account] == "obsolete"


def test_git_launcher_appears_once_and_cannot_be_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    root = tmp_path / "launcher"
    checkouts.initialize(root)
    init(root)
    with TestClient(create_app(root, port=18801), base_url=HOME, headers=WEB) as api:
        (parent,) = api.get("/api/workspaces?browser=true").json()
        assert parent["current"] and parent["id"] and "can_close" not in parent
        identifier = add(api, tmp_path / "pizza")
        port = start(api, identifier, "create", SECRET).raise_for_status().json()["port"]
        with client(port) as opened:
            rows = opened.get("/api/workspaces?browser=true").json()
            assert len(rows) == 2
            assert [r["id"] for r in rows if r.get("can_close")] == [identifier]
            assert start(opened, parent["id"]).json() == {"port": 18801}
            assert opened.post(CLOSE, json={"id": parent["id"]}).status_code == 422
            assert api.post(CLOSE, json={"id": parent["id"]}).status_code == 422


def test_only_browser_posts_with_registered_ids_and_matching_passwords(home, tmp_path):
    identifier = add(home, tmp_path / "safe")
    body = {"action": "create", "id": identifier, "passphrase": SECRET, "confirmation": SECRET}
    for change in [
        {"confirmation": "different"},
        {"passphrase": "too short", "confirmation": "too short"},
        {"id": "../unregistered"},
        {"path": str(tmp_path)},
        {"action": "open"},
        {"id": "0" * 32},
    ]:
        response = home.post(OPEN, json={**body, **change})
        assert response.status_code == 422
        assert SECRET not in response.text and str(tmp_path) not in response.text
    for headers in [{"origin": ""}, {"origin": "https://example.org"}, {"X-Studio-Client": "cli"}]:
        assert home.post(OPEN, headers=headers, json=body).status_code == 403
    assert home.post(CLOSE, json={"id": identifier}).status_code == 422
    for data, expected in [(SECRET.encode(), 422), (b"x" * 131073, 413)]:
        response = home.post(OPEN, content=data, headers={"content-type": "application/json"})
        assert response.status_code == expected and SECRET not in response.text
    assert start(home, identifier, "unlock", SECRET).status_code == 422
    assert (checkouts._registry() / identifier / "unopened").exists()
    assert not (checkouts._registry() / identifier / ".agent-studio").exists()
    (tmp_path / "safe" / "studio.yaml").write_text("invalid: [")
    assert home.post(OPEN, json=body).status_code == 422
    assert (checkouts._registry() / identifier / "unopened").exists()
    assert not (checkouts._registry() / identifier / ".agent-studio").exists()
    (tmp_path / "safe").rename(tmp_path / "moved")
    response = home.post(OPEN, json=body)
    assert response.status_code == 422
    assert not (tmp_path / "safe").exists()
    assert not (checkouts._registry() / identifier / ".agent-studio").exists()

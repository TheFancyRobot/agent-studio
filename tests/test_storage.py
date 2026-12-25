import io
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_studio import storage
from agent_studio.api import create_app
from agent_studio.traces import TraceFile
from agent_studio.workspace import Workspace, init

DEFAULT_STORE = storage.DEFAULT_STORE


@pytest.fixture
def root(tmp_path, monkeypatch):
    for name in os.environ.copy():
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    return tmp_path / "lab"


async def test_default_lock_and_recovery(root, key_store, monkeypatch):
    init(root, examples=True)
    folder = root / ".agent-studio"
    w = Workspace(root)
    assert w.project()["encrypted"] is True
    marker = "confidential-change-234"
    (run_id,) = w.launch("reschedule", marker, None, False, "request")
    await w.jobs[run_id]
    expected = w.get(run_id)
    await w.stop()
    database = folder / "history.sqlite"
    original = database.read_bytes()
    assert marker.encode() not in original
    with sqlite3.connect(database) as db, pytest.raises(sqlite3.DatabaseError):
        db.execute("SELECT * FROM runs").fetchall()
    db.close()
    recovery = root.parent / "key"
    storage.backup_key(root, recovery)
    assert recovery.stat().st_mode & 0o077 == 0
    assert recovery.read_bytes() not in original
    with pytest.raises(FileExistsError):
        storage.backup_key(root, recovery)
    with pytest.raises(ValueError, match="outside"):
        storage.backup_key(root, root / "leak")
    alias = root.parent / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(ValueError, match="outside"):
        storage.backup_key(root, alias / "key")
    alternate = root.with_name(root.name.upper())
    if alternate.exists() and alternate.samefile(root):
        with pytest.raises(ValueError, match="outside"):
            storage.backup_key(root, alternate / "key")
    key_store.clear()
    with pytest.raises(ValueError, match="original key"):
        Workspace(root)
    other = root.parent / "wrong"
    storage.keygen(other)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(other))
    with pytest.raises(ValueError, match="Cannot open"):
        Workspace(root)
    assert database.read_bytes() == original
    monkeypatch.setenv("STUDIO_KEY_FILE", str(recovery))
    header = folder / "mlkem1024"
    data = header.read_bytes()
    header.write_bytes(bytes(len(data)))
    with pytest.raises(ValueError, match="Cannot open"):
        Workspace(root)
    header.unlink()
    with pytest.raises(ValueError, match="Cannot open"):
        Workspace(root)
    header.write_bytes(data)
    w = Workspace(root)
    assert w.get(run_id) == expected
    await w.stop()


def test_key_errors_never_create_plaintext(root, monkeypatch):
    monkeypatch.setattr(storage, "_keyring", lambda: None)
    with pytest.raises(ValueError, match="STUDIO_KEY_FILE"):
        init(root)
    assert not list(root.iterdir())
    path = root.parent / "key"
    storage.keygen(path)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(path))
    path.chmod(0o644)
    with pytest.raises(ValueError, match="chmod"):
        init(root)
    path.chmod(0o600)
    init(root)
    assert not (root / ".agent-studio/history.sqlite").read_bytes().startswith(b"SQLite")


async def test_migrate_and_restore(root, monkeypatch):
    init(root, plaintext=True, examples=True)
    backup = root.parent / "original"
    folder = root / ".agent-studio"
    w = Workspace(root)
    assert not w.project()["encrypted"]
    with pytest.raises(ValueError, match="in use"):
        storage.encrypt(root, backup)
    args = ("booking", "private-change", None, False, "request")
    ids = w.launch(*args)
    for job in list(w.jobs.values()):
        await job
    w.pin(ids[0])
    w.rejudge(ids[0])
    await w.jobs[ids[0]]
    run = w.get(ids[0])
    run["attempts"][0]["recording"] = "available"
    w.store(run)
    trace = TraceFile.model_validate(w.trace_report(ids[0], 1))
    preview = w.trace_import(trace)
    w.trace_import(trace, preview["revision"])
    expected = w.history(), w.project()["pins"], w.compare(ids[0])
    await w.stop()
    with pytest.raises(ValueError, match="missing recordings"):
        storage.encrypt(root, backup)
    audio = b"RIFF" + os.urandom(160000)
    name = f"{ids[0]}-1.wav"
    (folder / name).write_bytes(audio)
    original = (folder / "history.sqlite").read_bytes()
    with pytest.raises(ValueError, match="outside"):
        storage.encrypt(root, root / "backup")
    with monkeypatch.context() as patch:

        def fail(*args):
            raise OSError("disk full")

        patch.setattr(storage, "_verify", fail)
        with pytest.raises(OSError, match="disk full"):
            storage.encrypt(root, backup)
    assert (folder / "history.sqlite").read_bytes() == original
    assert (folder / name).read_bytes() == audio
    with monkeypatch.context() as patch:
        read = Path.read_bytes

        def guard(path):
            assert path.suffix != ".wav", "Migrate in bounded chunks"
            return read(path)

        patch.setattr(Path, "read_bytes", guard)
        storage.encrypt(root, backup)
    assert (backup / ".agent-studio" / name).read_bytes() == audio
    assert (backup / ".agent-studio/history.sqlite").read_bytes() == original
    assert not (folder / name).exists()
    for path in folder.iterdir():
        assert audio[4:80] not in path.read_bytes()
        assert b"private-change" not in path.read_bytes()
    with pytest.raises(ValueError, match="already encrypted"):
        storage.encrypt(root, root.parent / "second")
    w = Workspace(root)
    assert w.project()["encrypted"]
    assert w.saved_trace(trace.trace) == preview["file"]
    assert w.get(ids[0]) == run
    assert w.launch(*args) == ids
    assert (w.history(), w.project()["pins"], w.compare(ids[0])) == expected
    await w.stop()
    with TestClient(create_app(root), base_url="http://127.0.0.1") as client:
        url = f"/api/runs/{ids[0]}/recordings/1"
        assert client.get(url).content == audio
        response = client.get(url, headers={"Range": "bytes=100-123456"})
        assert response.status_code == 206 and response.content == audio[100:123457]
        assert response.headers["Content-Range"] == f"bytes 100-123456/{len(audio)}"


def test_interrupted_swap_rolls_back(root, monkeypatch):
    init(root, plaintext=True)
    original = Path.rename

    def fail_stage(self, dest):
        if self.name == storage.STAGING:
            raise OSError("interrupted")
        return original(self, dest)

    monkeypatch.setattr(Path, "rename", fail_stage)
    with pytest.raises(OSError, match="interrupted"):
        storage.encrypt(root, root.parent / "backup")
    with storage.storage(root) as (_, encrypted):
        assert not encrypted
    (root / ".agent-studio").rename(root / "old")
    (root / storage.STAGING).mkdir()
    with pytest.raises(ValueError, match="Interrupted"):
        Workspace(root)
    assert not (root / ".agent-studio").exists()


def test_corrupt_audio_page_blocks_open_and_preserves_files(root):
    init(root)
    with storage.storage(root) as (db, encrypted):
        assert encrypted
        with db:
            db.execute("INSERT INTO recordings VALUES (?,?)", ("sample.wav", os.urandom(40960)))
    database = root / ".agent-studio/history.sqlite"
    damaged = bytearray(database.read_bytes())
    damaged[-512] ^= 1
    database.write_bytes(damaged)
    with pytest.raises(ValueError, match="authentication failed"):
        Workspace(root)
    backup = root.parent / "backup"
    with pytest.raises(ValueError, match="authentication failed"):
        storage.rotate_key(root, backup)
    assert database.read_bytes() == damaged and not backup.exists()


def test_failed_key_sync_can_retry(tmp_path, monkeypatch):
    key = tmp_path / "export.key"

    def fail(fd):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail)
        with pytest.raises(OSError, match="disk full"):
            storage.keygen(key)
    assert not list(tmp_path.iterdir())
    storage.keygen(key)
    assert key.stat().st_size == 64


def test_init_rollback_and_partial_ignore(root, monkeypatch):
    root.mkdir()
    yaml = root / "studio.yaml"
    yaml.symlink_to(root / "missing")
    with pytest.raises(ValueError, match="already exists"):
        init(root)
    assert list(root.iterdir()) == [yaml] and yaml.is_symlink()
    yaml.unlink()
    ignore = root / ".gitignore"
    ignore.write_text("existing\n.agent-studio/")

    def fail(*args):
        raise OSError("publish failed")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail)
        with pytest.raises(OSError, match="publish failed"):
            init(root)
    assert list(root.iterdir()) == [ignore]
    init(root)
    assert ignore.read_text().splitlines() == [
        "existing",
        ".agent-studio/",
        ".agent-studio-staging/",
        ".env*",
    ]


async def test_download_protects_audio_until_response_finishes(root, monkeypatch):
    import httpx
    from fastapi.responses import StreamingResponse

    init(root, examples=True)
    w = Workspace(root)
    (run_id,) = w.launch("confirm", "", None, False, None)
    await w.jobs[run_id]
    run = w.get(run_id)
    run["attempts"][0]["recording"] = "available"
    audio = os.urandom(160004)
    w.db.execute("INSERT INTO recordings VALUES (?,?)", (f"{run_id}-1.wav", audio))
    w.store(run)
    await w.stop()

    app = create_app(root)
    url = f"/api/runs/{run_id}/recordings/1"
    stream = StreamingResponse.stream_response
    attempts = []

    async def intercept(self, send):
        async def chunk(message):
            if message.get("body") and not attempts:
                attempts.append(await client.post(url + "/delete", json={}))
            await send(message)

        await stream(self, chunk)

    monkeypatch.setattr(StreamingResponse, "stream_response", intercept)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client,
    ):
        download = await client.get(url)
        assert download.content == audio
        assert attempts[0].status_code == 422
        assert (await client.post(url + "/delete", json={})).is_success
        assert (await client.get(url)).status_code == 422


@pytest.mark.parametrize("failure", ["prepare", "restart", "unlink", "sync", "commit"])
async def test_plain_recording_delete_survives_write_failure(root, key_store, monkeypatch, failure):
    init(root, plaintext=True)
    w = Workspace(root)
    run_id = "d" * 32
    wav = root / ".agent-studio" / f"{run_id}-1.wav"
    wav.write_bytes(b"RIFF original")
    w.store({"id": run_id, "busy": False, "grades": [], "attempts": [{"recording": "available"}]})
    store = w.store
    writes = 0

    def fail(run):
        nonlocal writes
        writes += 1
        if (failure, writes) in (("prepare", 1), ("commit", 2)):
            raise OSError("interrupted")
        store(run)
        if failure == "restart" and writes == 1:
            raise OSError("interrupted")

    def stop_unlink(path):
        assert path == wav
        raise OSError("interrupted")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(w, "store", fail)
            if failure == "unlink":
                patch.setattr(Path, "unlink", stop_unlink)
            if failure == "sync":
                from unittest.mock import Mock

                patch.setattr(os, "fsync", Mock(side_effect=OSError("interrupted")))
            with pytest.raises(OSError, match="interrupted"):
                w.recording(run_id, 1, delete=True)
        if failure not in ("sync", "commit"):
            assert wav.read_bytes() == b"RIFF original"
        else:
            assert not wav.exists()
    finally:
        await w.stop()
    backup = root.parent / "before"
    if failure in ("restart", "sync", "commit"):
        with pytest.raises(ValueError, match="Restart Studio"):
            storage.encrypt(root, backup)
    w = Workspace(root)
    try:
        w.recover()
        expected = "deleted" if failure in ("sync", "commit") else "available"
        assert w.snapshot(run_id)["attempts"][0]["recording"] == expected
        if expected == "available":
            w.recording(run_id, 1, delete=True)
    finally:
        await w.stop()
    storage.encrypt(root, backup)
    w = Workspace(root)
    try:
        assert w.encrypted and w.get(run_id)["attempts"][0]["recording"] == "deleted"
        assert not w.db.execute("SELECT 1 FROM recordings").fetchall()
    finally:
        await w.stop()


def test_passphrase_unlock_recovery_and_replacement(root, monkeypatch, key_store):
    monkeypatch.setattr(storage, "DEFAULT_STORE", DEFAULT_STORE)
    first, second = "fictional test phrase", "a different test phrase"

    def prompts(*answers):
        replies = iter(answers)
        monkeypatch.setattr(storage.getpass, "getpass", lambda _: next(replies))

    for answers in [("short",), (first, second)]:
        prompts(*answers)
        with pytest.raises(ValueError, match="[Pp]assphrase"):
            init(root)
        assert not list(root.iterdir())
    prompts(first, first)
    init(root)
    folder = root / ".agent-studio"
    original = (folder / storage.HEADER).read_bytes()
    assert first.encode() not in original and not key_store
    prompts(second)
    with pytest.raises(ValueError, match="Incorrect passphrase"):
        Workspace(root)
    prompts(first)
    recovery = root.parent / "private"
    storage.backup_key(root, recovery)
    assert recovery.read_bytes() not in original
    prompts(first, second, first)
    with pytest.raises(ValueError, match="match"):
        storage.set_passphrase(root)
    assert (folder / storage.HEADER).read_bytes() == original
    prompts(first, second, second)
    storage.set_passphrase(root)
    prompts(first)
    with pytest.raises(ValueError, match="Incorrect"):
        Workspace(root)
    prompts(second)
    with TestClient(create_app(root), base_url="http://127.0.0.1") as c:
        assert c.get("/api/project").json()["unlock_mode"] == "passphrase"
    monkeypatch.setenv("STUDIO_KEY_FILE", str(recovery))
    with TestClient(create_app(root), base_url="http://127.0.0.1") as c:
        assert c.get("/api/project").json()["unlock_mode"] == "file"
    assert not key_store


def test_switch_from_keyring_to_passphrase(root, monkeypatch, key_store):
    init(root)
    monkeypatch.setattr(storage.getpass, "getpass", lambda _: "long test passphrase")
    storage.set_passphrase(root)
    key_store.clear()
    with storage.storage(root) as (_, encrypted):
        assert encrypted
    path = root / ".agent-studio" / storage.HEADER
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(ValueError, match="damaged"):
        Workspace(root)


def test_no_echo_fallback(root, monkeypatch):
    monkeypatch.setenv("STUDIO_KEY_STORE", "passphrase")

    def unsafe(_):
        raise storage.getpass.GetPassWarning

    monkeypatch.setattr(storage.getpass, "getpass", unsafe)
    with pytest.raises(ValueError, match="interactive terminal"):
        init(root)
    assert not list(root.iterdir())


def test_header_damage_before_publish_preserves_plaintext(root, monkeypatch):
    init(root, plaintext=True)
    monkeypatch.setenv("STUDIO_KEY_STORE", "passphrase")
    monkeypatch.setattr(storage.getpass, "getpass", lambda _: "a migration phrase")
    original = storage._write_header

    def corrupt(stream, data):
        original(stream, data)
        changed = bytearray(data)
        changed[len(storage.WRAPPED)] ^= 1
        Path(stream.name).write_bytes(changed)

    monkeypatch.setattr(storage, "_write_header", corrupt)
    backup = root.parent / "original"
    with pytest.raises(ValueError, match="header verification"):
        storage.encrypt(root, backup)
    assert not backup.exists()
    with storage.storage(root) as (_, encrypted):
        assert not encrypted


@pytest.fixture
def interactive(monkeypatch):
    monkeypatch.setenv("STUDIO_KEY_STORE", "passphrase")
    monkeypatch.setattr(storage.sys.stdin, "isatty", lambda: True)
    prompts = []

    def reply(*answers):
        inputs = iter(answers)

        def read(label=""):
            prompts.append(label)
            return next(inputs)

        monkeypatch.setattr(storage.getpass, "getpass", read)
        monkeypatch.setattr("builtins.input", read)

    return reply, prompts


def test_keychain_offer_keeps_redirected_stdout_clean(root, monkeypatch, capsys, key_store):
    terminal = io.StringIO("\n")
    monkeypatch.setattr(terminal, "isatty", lambda: True)
    monkeypatch.setattr(storage.sys, "stdin", terminal)
    storage._offer(root, b"header", "fictional passphrase")
    out, err = capsys.readouterr()
    assert out == ""
    assert "Save this workspace passphrase" in err and "[y/N]" in err
    assert terminal.tell() == 1 and not key_store


def test_remember_after_creation_rotation_and_failure(root, interactive, key_store, capsys):
    reply, prompts = interactive
    first, second = "private example one", "private example two"
    reply(first, first, "yes")
    init(root)
    assert len(prompts) == 3
    assert list(key_store.values()) == [first]
    with TestClient(create_app(root), base_url="http://127.0.0.1") as c:
        assert first not in c.get("/api/project").text
        assert c.post("/api/settings/keychain-prompt", json={"enabled": False}).is_success
    with storage.storage(root):
        pass
    alternate = root.with_name(root.name.upper())
    if alternate.exists() and alternate.samefile(root):
        with storage.storage(alternate):
            pass
    assert len(prompts) == 3
    reply(first, second, second)
    storage.set_passphrase(root)
    assert not key_store
    reply(first)
    with pytest.raises(ValueError, match="Incorrect passphrase"):
        Workspace(root)
    reply(second)
    with TestClient(create_app(root), base_url="http://127.0.0.1") as c:
        assert c.get("/api/project").json()["keychain_prompt"] is False
        assert c.post("/api/settings/keychain-prompt", json={"enabled": True}).is_success
    reply(second, "Y")
    with storage.storage(root):
        pass
    assert list(key_store.values()) == [second]
    key_store[next(iter(key_store))] = first
    reply(second, "")
    with storage.storage(root):
        pass
    assert list(key_store.values()) == [first]
    out, err = capsys.readouterr()
    assert "unlock manually" in err.lower()
    assert all(secret not in out + err for secret in (first, second))


def test_keychain_prompt_preferences(root, interactive, monkeypatch, key_store):
    reply, prompts = interactive
    password = "fake workspace phrase"
    reply(password, password, "")
    init(root)
    assert not key_store
    reply(password, "no")
    path = "/api/settings/keychain-prompt"
    with TestClient(create_app(root), base_url="http://127.0.0.1") as c:
        assert c.get("/api/project").json()["keychain_prompt"] is True
        assert c.post(path, json={"enabled": "false"}).status_code == 422
        assert c.post(path, json={"enabled": False, "password": password}).status_code == 422
        assert (
            c.post(
                path, json={"enabled": False}, headers={"origin": "https://example.net"}
            ).status_code
            == 403
        )

        def denied(*args):
            raise PermissionError(password)

        with monkeypatch.context() as patch:
            patch.setattr(storage, "write_private", denied)
            failed = c.post(path, json={"enabled": False})
            assert failed.status_code == 422 and "write access" in failed.json()["detail"]
            assert password not in failed.text
        assert c.post(path, json={"enabled": False}).is_success
    reply(password)
    with storage.storage(root):
        pass
    assert len(prompts) == 6 and not key_store
    monkeypatch.setenv("STUDIO_KEYCHAIN_PROMPT", "0")
    reply(password)
    with TestClient(create_app(root), base_url="http://127.0.0.1") as c:
        assert c.get("/api/project").json()["keychain_prompt"] is None
        assert c.post(path, json={"enabled": True}).status_code == 422
    other = root.parent / "other"
    reply(password, password)
    init(other)
    assert len(prompts) == 9 and not key_store


def test_unavailable_keychain_and_no_offer_before_authentication(
    root, interactive, monkeypatch, key_store, capsys
):
    reply, prompts = interactive
    password = "fictional workspace passphrase"
    reply(password, password, "yes")
    init(root)
    assert key_store

    def unavailable():
        raise RuntimeError(password)

    monkeypatch.setattr(storage, "_keyring", unavailable)
    reply(password, "yes")
    with storage.storage(root):
        pass
    out, err = capsys.readouterr()
    assert "Could not confirm" in err and password not in out + err
    reply(password)

    def damaged(db):
        raise ValueError("Bad database")

    monkeypatch.setattr(storage, "_authenticate", damaged)
    with pytest.raises(ValueError, match="Bad database"), storage.storage(root):
        pass
    assert len(prompts) == 6


def test_remember_migration_and_workspace_copy(root, interactive, key_store):
    import shutil

    reply, prompts = interactive
    password = "migration example phrase"
    init(root, plaintext=True)
    reply(password, password, "y")
    storage.encrypt(root, root.parent / "backup")
    with storage.storage(root):
        pass
    assert len(prompts) == 3
    copy = root.parent / "copy"
    shutil.copytree(root, copy)
    reply(password, "n")
    with storage.storage(copy):
        pass
    assert len(prompts) == 5 and len(key_store) == 1


@pytest.mark.parametrize("can_delete", [False, True])
def test_unconfirmed_save_cleans_up(root, interactive, monkeypatch, key_store, capsys, can_delete):
    reply, _ = interactive
    password = "sensitive test password"
    reply(password, password, "yes")

    def unavailable(*args):
        raise RuntimeError(password)

    monkeypatch.setattr(storage._keyring, "get_password", unavailable)
    if not can_delete:
        monkeypatch.setattr(storage._keyring, "delete_password", unavailable)
    init(root)
    assert not (root / ".agent-studio" / storage.REMEMBERED).exists()
    assert bool(key_store) is not can_delete
    out, err = capsys.readouterr()
    assert ("may still contain a copy" in err) is not can_delete
    assert password not in out + err


async def test_rotate_key_preserves_encrypted_history_and_retry_ids(root, monkeypatch):
    from agent_studio import team_schedule

    backup = root.parent / "original"
    before, after = root.parent / "before.key", root.parent / "after.key"
    storage.keygen(before)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(before))
    init(root, examples=True)
    w = Workspace(root)
    with pytest.raises(ValueError, match="in use"):
        storage.rotate_key(root, backup, after)
    args = ("reschedule", "private-marker-rotation", None, False, "request")
    (rid,) = w.launch(*args)
    await w.jobs[rid]
    w.pin(rid)
    run = w.get(rid)
    run["attempts"][0]["recording"] = "available"
    w.store(run)
    team_schedule.prepare(w)
    with w.db:
        w.db.execute("INSERT INTO team_schedule VALUES ('job', 1, 2, '{}')")
        w.db.execute("INSERT INTO team_expiry VALUES ('team/job', 123)")
        w.db.execute("UPDATE runs SET rowid=27")
    await w.stop()
    folder = root / ".agent-studio"
    definition = (root / "studio.yaml").read_bytes()
    with pytest.raises(ValueError, match="missing recordings"):
        storage.rotate_key(root, backup, after)
    assert not after.exists()
    audio = b"RIFF" + os.urandom(170000)
    with storage.storage(root) as (db, _), db:
        db.execute("INSERT INTO recordings VALUES (?,?)", (f"{rid}-1.wav", audio))
    original = (folder / storage.DATABASE).read_bytes()
    with pytest.raises(ValueError, match="outside"):
        storage.rotate_key(root, backup, root / "unsafe")
    with pytest.raises(FileExistsError):
        storage.rotate_key(root, backup, before)
    storage.rotate_key(root, backup, after)
    assert after.stat().st_mode & 0o077 == 0 and before.read_bytes() != after.read_bytes()
    assert (backup / folder.name / storage.DATABASE).read_bytes() == original
    current = (folder / storage.DATABASE).read_bytes()
    assert (
        original != current
        and audio[4:80] not in current
        and b"private-marker-rotation" not in current
    )
    assert (root / "studio.yaml").read_bytes() == definition
    (backup / "studio.yaml").write_bytes(definition)
    with pytest.raises(ValueError, match="Cannot open"):
        Workspace(root)
    for workspace, key in ((backup, before), (root, after)):
        monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
        w = Workspace(workspace)
        assert w.get(rid) == run and w.launch(*args) == [rid]
        assert w.db.execute("SELECT rowid FROM runs").fetchall() == [(27,)]
        assert w.db.execute("SELECT audio FROM recordings").fetchone() == (audio,)
        assert w.db.execute("SELECT id FROM pins").fetchone() == (rid,)
        assert w.db.execute("SELECT job FROM team_schedule").fetchone() == ("job",)
        assert w.db.execute("SELECT expires FROM team_expiry").fetchone() == (123,)
        await w.stop()
    with pytest.raises(ValueError, match="Cannot open"):
        Workspace(backup)


def test_rotate_key_uses_new_passphrase_and_preserves_prompt_preference(
    root, interactive, monkeypatch
):
    reply, _ = interactive
    previous = "previous test passphrase"
    replacement = "different test passphrase"
    reply(previous, previous, "yes")
    init(root)
    folder = root / ".agent-studio"
    assert (folder / storage.REMEMBERED).exists()
    storage.set_keychain_prompt(folder, False)
    recovery = root.parent / "recovery"
    reply(previous)
    storage.backup_key(root, recovery)
    reply(previous, replacement, replacement)
    storage.rotate_key(root, root.parent / "backup")
    assert not (folder / storage.REMEMBERED).exists()
    assert storage.keychain_prompt(folder) is False
    reply(previous)
    with pytest.raises(ValueError, match="Incorrect passphrase"):
        Workspace(root)
    reply(replacement)
    with storage.storage(root) as (_, encrypted):
        assert encrypted
    monkeypatch.setenv("STUDIO_KEY_FILE", str(recovery))
    with pytest.raises(ValueError, match="Cannot open"):
        Workspace(root)


def test_rotate_key_rollback_and_plaintext_refusal(root, monkeypatch):
    backup = root.parent / "original"
    init(root, plaintext=True)
    with pytest.raises(ValueError, match="encrypt"):
        storage.rotate_key(root, backup)
    storage.encrypt(root, root.parent / "plaintext")
    original = Path.rename
    folder = root / ".agent-studio"
    header = (folder / storage.HEADER).read_bytes()

    def fail(self, dest):
        if self.name == storage.STAGING:
            raise OSError("interrupted")
        return original(self, dest)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="interrupted"):
        storage.rotate_key(root, backup)
    assert (folder / storage.HEADER).read_bytes() == header
    with storage.storage(root) as (_, encrypted):
        assert encrypted


def test_rotate_key_reports_installed_copy_on_final_sync_error(root, monkeypatch):
    before = root.parent / "original.key"
    after = root.parent / "new.key"
    backup = root.parent / "backup"
    storage.keygen(before)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(before))
    init(root)
    sync = storage.sync_directory

    def fail_after_install(path):
        if path == root:
            raise OSError("cannot sync")
        sync(path)

    monkeypatch.setattr(storage, "sync_directory", fail_after_install)
    with pytest.raises(ValueError, match="installed.*verify both copies"):
        storage.rotate_key(root, backup, after)
    with storage.storage(backup) as (_, encrypted):
        assert encrypted
    with pytest.raises(ValueError, match="Cannot open"):
        Workspace(root)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(after))
    with storage.storage(root) as (_, encrypted):
        assert encrypted


@pytest.mark.parametrize("failure", ["write", "readback", "different"])
def test_unconfirmed_rotation_leaves_original_usable(root, monkeypatch, key_store, failure):
    original = root.parent / "original.key"
    backup = root.parent / "backup"
    replacement = root.parent / "next.key"
    storage.keygen(original)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(original))
    init(root, examples=True)
    folder = root / ".agent-studio"
    header = (folder / storage.HEADER).read_bytes()

    def unavailable(*args):
        if failure == "different":
            return original.read_bytes().hex()
        raise RuntimeError("private backend detail")

    method = "set_password" if failure == "write" else "get_password"
    monkeypatch.setattr(storage._keyring, method, unavailable)
    with pytest.raises(ValueError) as error:
        storage.rotate_key(root, backup)
    assert "private backend detail" not in str(error.value)
    assert not backup.exists() and not (root / storage.STAGING).exists()
    assert (folder / storage.HEADER).read_bytes() == header
    with storage.storage(root) as (_, encrypted):
        assert encrypted
    assert "--new-key-file" in str(error.value)
    storage.rotate_key(root, backup, replacement)
    with storage.storage(backup) as (_, encrypted):
        assert encrypted
    monkeypatch.setenv("STUDIO_KEY_FILE", str(replacement))
    with storage.storage(root) as (_, encrypted):
        assert encrypted

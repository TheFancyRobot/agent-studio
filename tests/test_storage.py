import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_studio import storage
from agent_studio.api import create_app
from agent_studio.workspace import Workspace, init


@pytest.fixture
def root(tmp_path, monkeypatch):
    for name in os.environ.copy():
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    return tmp_path / "lab"


async def test_default_lock_and_recovery(root, key_store, monkeypatch):
    init(root)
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
    init(root, plaintext=True)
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
    assert database.read_bytes() == damaged

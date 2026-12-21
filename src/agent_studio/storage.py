"""Local evidence storage. Only the operator can create or migrate a key."""

import fcntl
import hashlib
import os
import re
import shutil
import stat
import sys
import tempfile
from contextlib import closing, contextmanager, suppress
from itertools import zip_longest
from pathlib import Path

import sqlcipher3 as sql
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM1024PrivateKey

HEADER = "mlkem1024"
DATABASE = "history.sqlite"
STAGING = ".agent-studio-staging"
SERVICE = "Agent Studio"
AUDIO = "CREATE TABLE {}recordings(name TEXT PRIMARY KEY, audio BLOB NOT NULL)"


def _keyring():
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    else:
        from keyring.backends.SecretService import Keyring
    return Keyring()


def _outside(path, root):
    # Path spelling can differ on case-insensitive volumes and through directory links.
    if any(parent.samefile(root) for parent in path.resolve().parents if parent.exists()):
        raise ValueError("Choose a private location outside the workspace")


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_private(path, data):
    # Link only the fully synced file. An existing destination is never replaced.
    with tempfile.NamedTemporaryFile(dir=path.parent) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
        os.link(f.name, path)


def keygen(path):
    write_private(path, MLKEM1024PrivateKey.generate().private_bytes_raw())


def read_private(file, limit):
    fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Use an owner-only regular key file (chmod 600)")
        return f.read(limit)


def _key(root, header):
    if path := os.environ.get("STUDIO_KEY_FILE"):
        file = Path(path)
        _outside(file, root)
        return MLKEM1024PrivateKey.from_seed_bytes(read_private(file, 65))
    if header is None:
        return MLKEM1024PrivateKey.generate()
    with suppress(Exception):  # Backends raise platform-specific errors containing key details.
        seed = _keyring().get_password(SERVICE, hashlib.sha256(header).hexdigest())
        if seed:
            return MLKEM1024PrivateKey.from_seed_bytes(bytes.fromhex(seed))
    raise ValueError("Unlock the OS key store or set STUDIO_KEY_FILE to the original key backup")


def _new_secret(root, folder):
    key = _key(root, None)
    secret, header = key.public_key().encapsulate()
    if not os.getenv("STUDIO_KEY_FILE"):
        try:
            _keyring().set_password(
                SERVICE, hashlib.sha256(header).hexdigest(), key.private_bytes_raw().hex()
            )
        except Exception:  # noqa: BLE001 - never expose OS key store errors
            raise ValueError("Unlock the OS key store or use keygen and STUDIO_KEY_FILE") from None
    if _key(root, header).decapsulate(header) != secret:
        raise ValueError("Workspace key verification failed")
    with (folder / HEADER).open("xb") as f:
        f.write(header)
        f.flush()
        os.fsync(f.fileno())
    return "x'" + secret.hex() + "'"


@contextmanager
def locked(root):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Workspace in use. Stop Studio first.") from None
        for name in (".agent-studio", STAGING):
            if (root / name).is_symlink():
                raise ValueError("Refusing linked evidence directory")
        if (root / STAGING).exists():
            raise ValueError(
                "Interrupted migration. Check .agent-studio-staging before continuing."
            )
        yield root / ".agent-studio"
    finally:
        os.close(fd)


def _connect(path, raw=None):
    db = sql.connect(path, check_same_thread=False)
    try:
        db.execute("PRAGMA temp_store=MEMORY")
        if raw:
            if not db.execute("PRAGMA cipher_version").fetchone():
                raise ValueError("SQLCipher required")
            db.set_key(raw)
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return db
    except Exception:
        db.close()
        raise


def _open(root, folder):
    path = folder / DATABASE
    header = folder / HEADER
    if path.is_symlink() or header.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError("Incomplete evidence directory. Restore the original backup.")
    key = raw = None
    if header.exists():
        if not header.is_file():
            raise ValueError("Invalid ML-KEM header")
        with header.open("rb") as f:
            data = f.read(1569)
        if len(data) != 1568:
            raise ValueError("Damaged ML-KEM header. Restore the original backup.")
        key = _key(root, data)
        raw = "x'" + key.decapsulate(data).hex() + "'"
    try:
        return _connect(path, raw), key
    except sql.DatabaseError:
        raise ValueError(
            "Cannot open history. Check the original key, header and database."
        ) from None


def _authenticate(db):
    # SQLCipher can return zero-filled bytes when a BLOB page fails authentication.
    if db.execute("PRAGMA cipher_integrity_check").fetchone():
        raise ValueError("Evidence authentication failed. Restore a verified backup.")


@contextmanager
def staged_history(root, *, plaintext=False):
    stage = root / STAGING
    stage.mkdir(mode=0o700)
    try:
        raw = None if plaintext else _new_secret(root, stage)
        with closing(_connect(stage / DATABASE, raw)) as db:
            db.execute("CREATE TABLE runs(id TEXT PRIMARY KEY, body TEXT NOT NULL)")
            if raw:
                db.execute(AUDIO.format(""))
        yield stage
    finally:
        if stage.exists():
            shutil.rmtree(stage)


@contextmanager
def storage(root):
    with locked(root) as folder:
        if not folder.exists():
            with staged_history(root) as stage:
                stage.rename(folder)
        db, key = _open(root, folder)
        encrypted = key is not None
        del key
        with closing(db):
            if encrypted:
                _authenticate(db)
            yield db, encrypted


def backup_key(root, output):
    _outside(output, root)
    with locked(root) as folder:
        db, key = _open(root, folder)
        with closing(db):
            if key is None:
                raise ValueError("This workspace is unencrypted")
            write_private(output, key.private_bytes_raw())


def _verify(source, dest, files):
    _authenticate(dest)
    if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Encrypted integrity check failed")
    for (name,) in source.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if name not in {"runs", "pins", "requests"}:
            raise ValueError("Unexpected history schema")
        query = f"SELECT rowid,* FROM {name} ORDER BY rowid"
        if any(a != b for a, b in zip_longest(source.execute(query), dest.execute(query))):
            raise ValueError("History verification failed")
    for file in files:
        row = dest.execute("SELECT rowid FROM recordings WHERE name=?", (file.name,)).fetchone()
        if not row:
            raise ValueError("Missing encrypted recording")
        with dest.open_blob("recordings", "audio", row[0], True) as audio, file.open("rb") as wav:
            while chunk := wav.read(65536):
                if audio.read(len(chunk)) != chunk:
                    raise ValueError("Recording verification failed")
            if audio.tell() != len(audio):
                raise ValueError("Recording size changed during migration")


def encrypt(root, backup):
    """Publish only after reopening the copy and comparing it to the locked original."""
    _outside(backup, root)
    with locked(root) as folder:
        if (folder / HEADER).exists():
            raise ValueError("Workspace already encrypted")
        if not (root / "studio.yaml").is_file() or not (folder / DATABASE).is_file():
            raise ValueError("No existing workspace history")
        files = set()
        for file in folder.iterdir():
            if file.is_symlink() or not file.is_file():
                raise ValueError("Unexpected item in evidence directory")
            if file.name != DATABASE:
                if not re.fullmatch(r"[0-9a-f]{32}-[1-9][0-9]*\.wav", file.name):
                    raise ValueError(
                        "Unexpected evidence file. Stop Studio and check the directory."
                    )
                files.add(file)
        source, _ = _open(root, folder)
        stage = root / STAGING
        with closing(source):
            source.execute("PRAGMA locking_mode=EXCLUSIVE")
            source.execute("BEGIN EXCLUSIVE")
            if source.execute("""
                SELECT 1 FROM runs WHERE json_extract(body,'$.busy')=1
                OR json_extract(body,'$.deleting_recording') IS NOT NULL
            """).fetchone():
                raise ValueError(
                    "Restart Studio to recover interrupted runs or deletions, then stop it"
                )
            missing = source.execute("""
                SELECT runs.id, part.key + 1 FROM runs, json_each(body, '$.attempts') AS part
                WHERE json_extract(part.value, '$.recording')='available'
            """)
            for run_id, number in missing:
                if folder / f"{run_id}-{number}.wav" not in files:
                    raise ValueError("Restore missing recordings before encrypting")
            if backup.exists():
                raise ValueError("Choose a new backup directory")
            if backup.parent.stat().st_dev != folder.stat().st_dev:
                raise ValueError("Choose a backup on the same filesystem")
            stage.mkdir(mode=0o700)
            try:
                raw = _new_secret(root, stage)
                source.execute("ATTACH DATABASE ? AS vault KEY ?", (str(stage / DATABASE), raw))
                source.execute("SELECT sqlcipher_export('vault')")
                source.execute(AUDIO.format("vault."))
                for file in files:
                    row = source.execute(
                        "INSERT INTO vault.recordings VALUES (?,zeroblob(?))",
                        (file.name, file.stat().st_size),
                    ).lastrowid
                    with (
                        source.open_blob("recordings", "audio", row, False, "vault") as audio,
                        file.open("rb") as wav,
                    ):
                        shutil.copyfileobj(wav, audio)
                source.commit()
                source.execute("DETACH DATABASE vault")
                dest, _ = _open(root, stage)
                with closing(dest):
                    _verify(source, dest, files)
                backup.mkdir(mode=0o700)
                folder.rename(backup / ".agent-studio")
                try:
                    stage.rename(folder)
                except OSError:
                    (backup / ".agent-studio").rename(folder)
                    raise
            finally:
                if stage.exists() and folder.exists():
                    shutil.rmtree(stage)

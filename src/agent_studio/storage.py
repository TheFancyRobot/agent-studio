"""Local evidence storage. Only the operator can create or migrate a key."""

import fcntl
import getpass
import hashlib
import os
import re
import shutil
import stat
import sys
import tempfile
import warnings
from contextlib import closing, contextmanager, suppress
from itertools import zip_longest
from pathlib import Path

import sqlcipher3 as sql
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM1024PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from .checkouts import exclusive, private_root
from .startup import has_definition

HEADER = "mlkem1024"
WRAPPED = b"AS-PASS-1"
DEFAULT_STORE = "passphrase"
HEADER_SIZE = 1568
# Version, salt, nonce, authenticated 64-byte private seed, ML-KEM ciphertext.
WRAPPED_SIZE = len(WRAPPED) + 16 + 12 + 64 + 16 + HEADER_SIZE
DATABASE = "history.sqlite"
STAGING = ".agent-studio-staging"
SERVICE = "Agent Studio"
PASSPHRASES = "Agent Studio workspace passphrase"
REMEMBERED = "keychain-passphrase"
NO_PROMPT = "no-keychain-prompt"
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


def _prompt(label):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(label)
    except (EOFError, getpass.GetPassWarning):
        raise ValueError("Use an interactive terminal or configure STUDIO_KEY_FILE") from None


def _cipher(password, salt):
    # RFC 9106 second recommended Argon2id profile.
    kdf = Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=65536)
    return AESGCM(kdf.derive(password.encode()))


class WrongPassphrase(ValueError):
    pass


def _unwrap(data, password):
    body = data[len(WRAPPED) :]
    try:
        seed = _cipher(password, body[:16]).decrypt(body[16:28], body[28:108], WRAPPED + body[108:])
    except InvalidTag:
        raise WrongPassphrase("Incorrect passphrase or damaged workspace header.") from None
    return MLKEM1024PrivateKey.from_seed_bytes(seed)


def _wrap(key, header, supplied=None):
    password = (
        _prompt("New workspace passphrase (at least 12 characters): ")
        if supplied is None
        else supplied
    )
    if len(password.strip()) < 12:
        raise ValueError("Choose a passphrase of at least 12 characters.")
    if supplied is None and password != _prompt("Confirm workspace passphrase: "):
        raise ValueError("Passphrases do not match.")
    salt, nonce = os.urandom(16), os.urandom(12)
    sealed = _cipher(password, salt).encrypt(nonce, key.private_bytes_raw(), WRAPPED + header)
    data = WRAPPED + salt + nonce + sealed + header
    if _unwrap(data, password).private_bytes_raw() != key.private_bytes_raw():
        raise ValueError("Workspace key verification failed")
    return data, password


def keychain_prompt(folder):
    """None means the operator has disabled the offer for this process."""
    if os.getenv("STUDIO_KEYCHAIN_PROMPT", "1").strip().lower() not in ("1", "yes", "true", "on"):
        return None
    return not (folder / NO_PROMPT).exists()


def set_keychain_prompt(folder, enabled):
    if unlock_mode(folder) != "passphrase" or keychain_prompt(folder) is None:
        raise ValueError("The keychain prompt is unavailable for this workspace.")
    path = folder / NO_PROMPT
    try:
        if enabled:
            path.unlink(missing_ok=True)
        elif not path.exists():
            write_private(path, b"")
    except OSError:
        raise ValueError(
            "Could not save the prompt setting. Check workspace write access."
        ) from None
    return {"enabled": enabled}


def _account(folder, data):
    # Copies and previous passphrases must not silently unlock a different workspace.
    if sys.platform == "darwin":
        # resolve() preserves the caller's spelling on case-insensitive APFS.
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            path = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0", 1)[0]
        finally:
            os.close(fd)
    else:
        path = os.fsencode(folder.resolve())
    return hashlib.sha256(path + data).hexdigest()


def _offer(folder, data, password):
    if password is None or not keychain_prompt(folder) or not sys.stdin or not sys.stdin.isatty():
        return
    store = "macOS Keychain" if sys.platform == "darwin" else "Linux Secret Service"
    try:
        print(
            "Anyone with access to your unlocked keychain could open this workspace.",
            file=sys.stderr,
        )
        # Team commands reserve stdout for JSON, even with an interactive stdin.
        print(
            f"Save this workspace passphrase in {store} for future starts? [y/N] ",
            file=sys.stderr,
            end="",
            flush=True,
        )
        answer = input()
    except (EOFError, OSError):
        return
    if answer.strip().lower() not in ("y", "yes"):
        return
    written = False
    try:
        account = _account(folder, data)
        ring = _keyring()
        ring.set_password(PASSPHRASES, account, password)
        written = True
        if ring.get_password(PASSPHRASES, account) != password:
            raise ValueError
        if not (folder / REMEMBERED).exists():
            write_private(folder / REMEMBERED, b"")
    except Exception:  # noqa: BLE001 - never print backend errors containing credentials
        if written:
            with suppress(Exception):
                ring.delete_password(PASSPHRASES, account)
                written = False
        print(
            "Could not confirm keychain storage. Keep your passphrase for next time.",
            file=sys.stderr,
        )
        if written:
            print("The keychain may still contain a copy. Check it manually.", file=sys.stderr)
    else:
        print(f"Passphrase saved in {store}. Keep a separate recovery copy.", file=sys.stderr)


class PassphraseRequired(Exception):
    """An interactive browser open needs another step before it can proceed."""


def _unlock(folder, data, startup, browser=None):
    if browser is not None and browser.action == "unlock":
        return _unwrap(data, browser.passphrase.get_secret_value()), None
    if startup and (folder / REMEMBERED).is_file():
        with suppress(Exception):
            saved = _keyring().get_password(PASSPHRASES, _account(folder, data))
            if saved:
                return _unwrap(data, saved), None
        print("Saved passphrase unavailable. Unlock manually.", file=sys.stderr)
    if browser is not None:
        raise PassphraseRequired("unlock")
    password = _prompt("Unlock workspace with passphrase: ")
    return _unwrap(data, password), password


def _key(root, header, path):
    if path:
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


def _write_header(stream, data):
    stream.write(data)
    stream.flush()
    os.fsync(stream.fileno())
    if _header(Path(stream.name)) != data:
        raise ValueError("Workspace key header verification failed")


def _new_secret(root, folder, key_file, *, supplied=None):
    key = _key(root, None, key_file)
    secret, header = key.public_key().encapsulate()
    data = header
    password = None
    store = os.getenv("STUDIO_KEY_STORE", DEFAULT_STORE)
    if key_file:
        key = _key(root, header, key_file)
    elif supplied is not None:
        data, _ = _wrap(key, header, supplied)
    elif store == "passphrase":
        data, password = _wrap(key, header)
    elif store == "keyring":
        try:
            _keyring().set_password(
                SERVICE, hashlib.sha256(header).hexdigest(), key.private_bytes_raw().hex()
            )
            key = _key(root, header, None)
        except Exception:  # noqa: BLE001 - never expose OS key store errors
            raise ValueError(
                "Could not confirm the new key in the OS key store. Unlock it and retry. "
                "For rotate-key, keep the original unlock settings and use --new-key-file. "
                "For init or encrypt, use keygen and STUDIO_KEY_FILE."
            ) from None
    else:
        raise ValueError("Choose passphrase or keyring for STUDIO_KEY_STORE")
    if key.decapsulate(header) != secret:
        raise ValueError(
            "Workspace key verification failed. For rotate-key, keep the original unlock "
            "settings and retry with --new-key-file at a fresh path."
        )
    with (folder / HEADER).open("xb") as f:
        _write_header(f, data)
    return "x'" + secret.hex() + "'", (key, data), password


@contextmanager
def locked(root, *, create=False):
    root = root.resolve()
    with exclusive(root) as locked_root, private_root(root, create=create) as state:
        if not os.path.samestat(locked_root, root.lstat()):
            raise ValueError("Checkout changed while opening the workspace.")
        if state != root and (key := os.getenv("STUDIO_KEY_FILE")):
            _outside(Path(key), state)
        for name in (".agent-studio", STAGING):
            if (state / name).is_symlink():
                raise ValueError("Refusing linked evidence directory")
        if (state / STAGING).exists():
            raise ValueError(
                "Interrupted migration. Check .agent-studio-staging before continuing."
            )
        yield state / ".agent-studio"


def _connect(path, raw=None):
    db = sql.connect(path, check_same_thread=False)
    try:
        db.execute("PRAGMA temp_store=MEMORY")
        if raw:
            if not db.execute("PRAGMA cipher_version").fetchone():
                raise ValueError("SQLCipher required")
            db.set_key(raw)
        else:
            db.execute("PRAGMA secure_delete=ON")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return db
    except Exception:
        db.close()
        raise


def _header(path):
    with path.open("rb") as f:
        data = f.read(WRAPPED_SIZE + 1)
    if len(data) != HEADER_SIZE and not (len(data) == WRAPPED_SIZE and data.startswith(WRAPPED)):
        raise ValueError("Damaged ML-KEM header. Restore the original backup.")
    return data


def unlock_mode(folder):
    path = folder / HEADER
    if not path.exists():
        return "plaintext"
    if os.getenv("STUDIO_KEY_FILE"):
        return "file"
    return "passphrase" if path.stat().st_size == WRAPPED_SIZE else "keyring"


def _open(root, folder, created_key=None, *, startup=False, browser=None):
    path = folder / DATABASE
    header = folder / HEADER
    if path.is_symlink() or header.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError("Incomplete evidence directory. Restore the original backup.")
    key = raw = password = None
    if header.exists():
        if not header.is_file():
            raise ValueError("Invalid ML-KEM header")
        data = _header(header)
        if created_key is not None:
            key, expected = created_key
            if data != expected:
                raise ValueError("Workspace key header verification failed")
        elif len(data) == WRAPPED_SIZE and not os.getenv("STUDIO_KEY_FILE"):
            key, password = _unlock(folder, data, startup, browser)
        else:
            key = _key(root, data, os.getenv("STUDIO_KEY_FILE"))
        raw = "x'" + key.decapsulate(data[-HEADER_SIZE:]).hex() + "'"
    try:
        db = _connect(path, raw)
    except sql.DatabaseError:
        raise ValueError(
            "Cannot open history. Check the original key, header and database."
        ) from None

    try:
        if startup and key is not None:
            _authenticate(db)
            _offer(folder, data, password)
        return db, key
    except BaseException:
        db.close()
        raise


def _authenticate(db):
    # SQLCipher can return zero-filled bytes when a BLOB page fails authentication.
    if db.execute("PRAGMA cipher_integrity_check").fetchone():
        raise ValueError("Evidence authentication failed. Restore a verified backup.")


@contextmanager
def staged_history(root, folder, *, plaintext=False, supplied=None):
    stage = folder.parent / STAGING
    stage.mkdir(mode=0o700)
    try:
        raw, key, password = (
            (None, None, None)
            if plaintext
            else _new_secret(root, stage, os.getenv("STUDIO_KEY_FILE"), supplied=supplied)
        )
        with closing(_connect(stage / DATABASE, raw)) as db:
            db.execute("CREATE TABLE runs(id TEXT PRIMARY KEY, body TEXT NOT NULL)")
            if raw:
                db.execute(AUDIO.format(""))
        yield stage, key
        if password is not None:
            _offer(folder, key[1], password)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


@contextmanager
def storage(root, *, initial_key=None):
    with open_history(root, initial_key=initial_key) as (db, encrypted, _):
        yield db, encrypted


@contextmanager
def open_history(root, *, initial_key=None, expected_id=None, browser=None):
    root = root.resolve()
    with locked(root, create=expected_id is None) as folder:
        if expected_id is not None and (folder.parent == root or folder.parent.name != expected_id):
            raise ValueError("Selected workspace changed. Check ags workspace list.")
        initialized = folder.exists()
        if browser is not None:
            if not expected_id or initial_key is not None or os.getenv("STUDIO_KEY_FILE"):
                raise ValueError("Browser opens require a registered workspace with its own key.")
            if not initialized:
                if not (folder.parent / "unopened").is_file():
                    raise ValueError("Missing workspace history.")
                if browser.action == "open":
                    raise PassphraseRequired("create")
                if browser.action != "create":
                    raise ValueError("Workspace encryption has not been set up.")
            elif browser.action == "create" or (
                browser.action == "unlock" and unlock_mode(folder) != "passphrase"
            ):
                raise ValueError("Workspace encryption changed. Reopen the workspace list.")
        if not initialized:
            with staged_history(
                root, folder, supplied=browser.passphrase.get_secret_value() if browser else None
            ) as (stage, created_key):
                stage.rename(folder)
        else:
            created_key = initial_key
        # Keep browser registrations retryable until the history is installed.
        if folder.parent != root:
            (folder.parent / "unopened").unlink(missing_ok=True)
        del initial_key
        db, key = _open(root, folder, created_key, startup=True, browser=browser)
        del created_key, browser
        encrypted = key is not None
        del key
        with closing(db):
            yield db, encrypted, folder


def set_passphrase(root):
    with locked(root) as folder:
        db, key = _open(root, folder)
        with closing(db):
            if key is None:
                raise ValueError("Use encrypt to protect a plaintext workspace")
            _authenticate(db)
            path = folder / HEADER
            previous = _header(path)
            data, password = _wrap(key, previous[-HEADER_SIZE:])
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
                try:
                    _write_header(tmp, data)
                    os.replace(tmp.name, path)
                    sync_directory(folder)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
            if (folder / REMEMBERED).is_file():
                try:
                    (folder / REMEMBERED).unlink()
                    _keyring().delete_password(PASSPHRASES, _account(folder, previous))
                except Exception:  # noqa: BLE001 - the replacement header already invalidates the entry
                    print("Check your keychain for the previous passphrase.", file=sys.stderr)
            _offer(folder, data, password)


def backup_key(root, output):
    _outside(output, root)
    with locked(root) as folder:
        _outside(output, folder.parent)
        db, key = _open(root, folder)
        with closing(db):
            if key is None:
                raise ValueError("This workspace is unencrypted")
            write_private(output, key.private_bytes_raw())


def _verify_recording(original, audio):
    while chunk := original.read(65536):
        if audio.read(len(chunk)) != chunk:
            raise ValueError("Recording verification failed")
    if audio.tell() != len(audio):
        raise ValueError("Recording size changed during migration")


def _verify(source, dest, files):
    _authenticate(dest)
    if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Encrypted integrity check failed")
    for (name,) in source.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if name not in {
            "runs",
            "pins",
            "requests",
            "datasets",
            "launch_plans",
            "case_sources",
            "case_trace_sources",
            "plaintext_consent",
            "accounts",
            "account_catalogs",
            "inference_keys",
            "integrations",
            "change_reviews",
            "redacted_traces",
            "team_schedule",
            "team_expiry",
            "recordings",
        }:
            raise ValueError("Unexpected history schema")
        fields = "name" if name == "recordings" else "*"
        query = f"SELECT rowid,{fields} FROM {name} ORDER BY rowid"
        for a, b in zip_longest(source.execute(query), dest.execute(query)):
            if a != b:
                raise ValueError("History verification failed")
            if name == "recordings":
                with (
                    source.open_blob(name, "audio", a[0], True) as original,
                    dest.open_blob(name, "audio", a[0], True) as audio,
                ):
                    _verify_recording(original, audio)
    for file in files:
        row = dest.execute("SELECT rowid FROM recordings WHERE name=?", (file.name,)).fetchone()
        if not row:
            raise ValueError("Missing encrypted recording")
        with dest.open_blob("recordings", "audio", row[0], True) as audio, file.open("rb") as wav:
            _verify_recording(wav, audio)


def encrypt(root, backup):
    _migrate(root, backup, rotate=False, key_file=os.getenv("STUDIO_KEY_FILE"))


def rotate_key(root, backup, new_key_file=None):
    # STUDIO_KEY_FILE unlocks the original only. Never reuse it for the replacement.
    _migrate(root, backup, rotate=True, key_file=new_key_file)


def _migrate(root, backup, *, rotate, key_file):
    """Publish only after reopening the copy and comparing it to the locked original."""
    _outside(backup, root)
    with locked(root) as folder:
        _outside(backup, folder.parent)
        if (folder / HEADER).exists() != rotate:
            if rotate:
                raise ValueError("Use encrypt to protect a plaintext workspace")
            raise ValueError("Workspace already encrypted")
        if not has_definition(root) or not (folder / DATABASE).is_file():
            raise ValueError("No existing workspace history")
        files = set()
        for file in folder.iterdir():
            if file.is_symlink() or not file.is_file():
                raise ValueError("Unexpected item in evidence directory")
            if rotate and file.name in (HEADER, REMEMBERED, NO_PROMPT):
                continue
            if file.name != DATABASE:
                if rotate or not re.fullmatch(r"[0-9a-f]{32}-[1-9][0-9]*\.wav", file.name):
                    raise ValueError(
                        "Unexpected evidence file. Stop Studio and check the directory."
                    )
                files.add(file)
        source, _ = _open(root, folder)
        stage = folder.parent / STAGING
        with closing(source):
            source.execute("PRAGMA locking_mode=EXCLUSIVE")
            source.execute("BEGIN EXCLUSIVE")
            if rotate:
                _authenticate(source)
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
                name = f"{run_id}-{number}.wav"
                if rotate:
                    if source.execute("SELECT 1 FROM recordings WHERE name=?", (name,)).fetchone():
                        continue
                elif folder / name in files:
                    continue
                raise ValueError("Restore missing recordings before migration")
            if backup.exists():
                raise ValueError("Choose a new backup directory")
            if backup.parent.stat().st_dev != folder.stat().st_dev:
                raise ValueError("Choose a backup on the same filesystem")
            stage.mkdir(mode=0o700)
            try:
                if rotate and key_file:
                    _outside(key_file, root)
                    _outside(key_file, folder.parent)
                    keygen(key_file)
                    sync_directory(key_file.parent)
                raw, key, password = _new_secret(root, stage, key_file)
                if rotate and (folder / NO_PROMPT).exists():
                    write_private(stage / NO_PROMPT, b"")
                source.execute("ATTACH DATABASE ? AS vault KEY ?", (str(stage / DATABASE), raw))
                source.execute("SELECT sqlcipher_export('vault')")
                if not rotate:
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
                dest, _ = _open(root, stage, key)
                with closing(dest):
                    _verify(source, dest, files)
                sync_directory(stage)
                backup.mkdir(mode=0o700)
                sync_directory(backup.parent)
                folder.rename(backup / ".agent-studio")
                try:
                    sync_directory(backup)
                    stage.rename(folder)
                except OSError:
                    (backup / ".agent-studio").rename(folder)
                    raise
                try:
                    sync_directory(folder.parent)
                except OSError:
                    raise ValueError(
                        "New encrypted history installed but directory sync failed. "
                        "Preserve all keys and verify both copies before restarting."
                    ) from None
                _offer(folder, key[1], password)
            finally:
                if stage.exists() and folder.exists():
                    shutil.rmtree(stage)

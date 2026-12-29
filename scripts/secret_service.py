"""Linux integration check for the disposable Secret Service Docker targets."""

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import secretstorage

from agent_studio.storage import storage
from agent_studio.workspace import Workspace, init

LAB = Path("lab")
REMEMBERED = Path("remembered")


@contextmanager
def keyring_session():
    if not shutil.which("kwalletd6"):
        subprocess.run(
            ["gnome-keyring-daemon", "--unlock", "--components=secrets"],
            input=b"disposable",
            check=True,
        )
        yield
        return

    # KWallet 6.13's headless login takes a 56-byte test secret and an environment socket.
    with Path("login").open("rb") as login, socket.socket(socket.AF_UNIX) as server:
        address = os.environ["XDG_RUNTIME_DIR"] + "/env"
        server.bind(address)
        server.listen()
        daemon = subprocess.Popen(
            ["kwalletd6", "--pam-login", str(login.fileno()), str(server.fileno())],
            pass_fds=(login.fileno(), server.fileno()),
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PAM_KWALLET5_LOGIN": "1"},
        )
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(address)
    try:
        bus = secretstorage.dbus_init()
        for _ in range(100):
            if secretstorage.check_service_availability(bus):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("KWallet did not register Secret Service")
        yield
        # Flush pending writes before ending this isolated desktop session.
        secretstorage.get_default_collection(bus).lock()
        bus.close()
    finally:
        daemon.terminate()
        daemon.wait(timeout=5)


async def demo():
    studio = Workspace(LAB)
    try:
        assert studio.encrypted
        (run_id,) = studio.launch("confirm", "linux-smoke", None, False, None)
        await studio.jobs[run_id]
        assert studio.get(run_id)["verdict"] == "pass"
    finally:
        await studio.stop()


def main():
    os.umask(0o077)
    os.environ.pop("STUDIO_KEY_FILE", None)
    os.environ["STUDIO_KEY_STORE"] = "keyring"
    with tempfile.TemporaryDirectory() as home:
        os.chdir(home)
        os.environ["HOME"] = home
        Path("login").write_bytes(os.urandom(56))
        for step in ("init", "demo", "rotate", "backup"):
            with tempfile.TemporaryDirectory() as runtime:
                subprocess.run(
                    ["dbus-run-session", "--", sys.executable, __file__, step],
                    env={**os.environ, "XDG_RUNTIME_DIR": runtime},
                    check=True,
                )

        os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={home}/missing"
        for args in (["init", "offline", "--legacy"], ["backup-key", "lab", "--output", "unexpected"]):
            result = subprocess.run(["agent-studio", *args], check=False, capture_output=True)
            assert result.returncode == 2 and b"STUDIO_KEY_FILE" in result.stderr
        assert not Path("offline/.agent-studio").exists() and not Path("unexpected").exists()

        assert Path("before.key").read_bytes() != Path("recovery.key").read_bytes()
        os.environ["STUDIO_KEY_FILE"] = str(Path(home) / "before.key")
        result = subprocess.run(
            ["agent-studio", "backup-key", "lab", "--output", "unexpected"],
            check=False,
            capture_output=True,
        )
        assert result.returncode == 2 and b"Cannot open history" in result.stderr
        assert not Path("unexpected").exists()
        with storage(Path("previous")) as (db, encrypted):
            assert encrypted and db.execute("SELECT count(*) FROM runs").fetchone()[0] == 1

        os.environ["STUDIO_KEY_FILE"] = str(Path(home) / "recovery.key")
        studio = Workspace(LAB)
        try:
            (saved,) = studio.history()
            assert (
                studio.encrypted and saved["change"] == "linux-smoke" and saved["verdict"] == "pass"
            )
        finally:
            asyncio.run(studio.stop())
    print("Linux Secret Service passed. Studio recovered the saved run without the session bus.")


if __name__ == "__main__":
    if Path(__file__) != Path("/studio/secret_service.py"):
        sys.exit("Run the Secret Service Docker targets described in CONTRIBUTING.md")
    if len(sys.argv) == 1:
        main()
    else:
        with keyring_session():
            if sys.argv[1] == "demo":
                asyncio.run(demo())
                # A different D-Bus session must unlock without asking again.
                with storage(REMEMBERED) as (_, encrypted):
                    assert encrypted
            elif sys.argv[1] == "init":
                subprocess.run(["agent-studio", "init", "lab", "--examples", "--legacy"], check=True)
                with (
                    patch.dict(os.environ, STUDIO_KEY_STORE="passphrase"),
                    patch("getpass.getpass", return_value="disposable test passphrase"),
                    patch.object(sys.stdin, "isatty", return_value=True),
                    patch("builtins.input", return_value="yes") as consent,
                ):
                    init(REMEMBERED)
                    consent.assert_called_once()
            elif sys.argv[1] == "rotate":
                subprocess.run(
                    ["agent-studio", "backup-key", "lab", "--output", "before.key"], check=True
                )
                subprocess.run(
                    ["agent-studio", "rotate-key", "lab", "--backup", "previous"], check=True
                )
            else:
                subprocess.run(
                    ["agent-studio", "backup-key", "lab", "--output", "recovery.key"], check=True
                )

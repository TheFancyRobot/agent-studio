"""Start explicitly provisioned local Wyoming recognizers with the Studio server."""

import asyncio
import errno
import fcntl
import os
from contextlib import suppress
from importlib.util import find_spec
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .adapters import speech_profiles
from .startup import check_directory, data_home, studio_port

START_TIMEOUT = 20


def _ports(active, role):
    profiles = [active[role]] if role in active else speech_profiles(role.upper()).values()
    for profile in profiles:
        if profile.url.startswith("wyoming://"):
            url = urlsplit(profile.url)
            yield url.hostname, url.port


async def _listening(host, port):
    if host == "localhost":
        return await _listening("127.0.0.1", port) or await _listening("::1", port)
    try:
        async with asyncio.timeout(1):
            _, writer = await asyncio.open_connection(host, port)
    except ConnectionRefusedError:
        return False
    except OSError as error:
        if host == "::1" and error.errno in {
            errno.EAFNOSUPPORT,
            errno.EADDRNOTAVAIL,
            errno.ENETUNREACH,
        }:
            return False
        raise
    writer.close()
    with suppress(OSError):
        await writer.wait_closed()
    return True


async def _stop(child):
    if child.returncode is None:
        with suppress(ProcessLookupError):
            child.terminate()
        try:
            await asyncio.wait_for(child.wait(), 3)
        except TimeoutError:
            with suppress(ProcessLookupError):
                child.kill()
            await child.wait()


async def _start(host, port, services):
    home = data_home()
    root = home / "agent-studio" / "wyoming" / str(port)
    for path in (home, root.parent.parent, root.parent):
        check_directory(path, 0o022)
    check_directory(root, 0o077)
    if not all(
        (root / "base" / file).is_file()
        for file in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
    ):
        return False

    # Serialize cold starts across local servers. Never take ownership of an existing listener.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    child = None
    try:
        async with asyncio.timeout(START_TIMEOUT):
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    await asyncio.sleep(0.1)
            if await _listening(host, port):
                return True
            if host != "localhost" and await _listening(
                "::1" if host == "127.0.0.1" else "127.0.0.1", port
            ):
                return False
            address = "[::1]" if host == "::1" else "127.0.0.1"
            # Batch recognition stages WAVs even with Studio recording off.
            scratch = services.enter_context(TemporaryDirectory(prefix="studio-speech-"))
            env = {k: os.environ[k] for k in ("HOME", "LANG", "PATH") if k in os.environ}
            env.update(TMPDIR=scratch, HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
            child = await asyncio.create_subprocess_exec(
                root / "bin/python",
                "-I",
                "-m",
                "wyoming_faster_whisper",
                "--uri",
                f"tcp://{address}:{port}",
                "--model",
                "base",
                "--language",
                "en",
                "--device",
                "cpu",
                "--data-dir",
                ".",
                "--local-files-only",
                cwd=root,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                # The recognizer can log full transcripts.
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            while child.returncode is None:
                if await _listening(host, port):
                    services.push_async_callback(_stop, child)
                    child = None
                    return True
                await asyncio.sleep(0.1)
            return False
    finally:
        os.close(fd)
        if child is not None:
            await _stop(child)


async def check(active, services=None):
    """Only server startup supplies a child lifetime. Settings checks are read-only."""
    try:
        endpoints = set(_ports(active, "stt"))
        synthesis_ports = {port for _, port in _ports(active, "tts")}
    except ValueError:
        return ["Check the server speech profiles."]

    async def issue(host, port):
        if port == studio_port():
            return f"Choose a Wyoming transcription port other than Studio’s port {port}."
        if not find_spec("wyoming"):
            return "Install the voice extra and restart Studio to use Wyoming transcription."
        try:
            if await _listening(host, port):
                return
            if (
                services is not None
                and port not in synthesis_ports
                and await _start(host, port, services)
            ):
                return
        except (OSError, ValueError):
            pass
        return (
            f"Wyoming reply transcription is unavailable on port {port}. "
            "Start the speech service or check its local setup and restart Studio."
        )

    results = await asyncio.gather(*(issue(*endpoint) for endpoint in sorted(endpoints)))
    if studio_port() in synthesis_ports:
        results.append(
            f"Choose a Wyoming caller voice port other than Studio’s port {studio_port()}."
        )
    return list(dict.fromkeys(message for message in results if message))

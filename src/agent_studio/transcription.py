"""Manage loopback Wyoming recognizers. Only an explicit Settings approval can install one."""

import asyncio
import errno
import fcntl
import os
from contextlib import asynccontextmanager, suppress
from importlib.util import find_spec
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from . import whisper_setup
from .adapters import speech_profiles
from .startup import studio_port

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


async def _other_family(host, port):
    return host != "localhost" and await _listening(
        "::1" if host == "127.0.0.1" else "127.0.0.1", port
    )


async def _recognizer(host, port):
    from .wyoming import recognizer_available

    address = "[::1]" if host == "::1" else host
    return await recognizer_available(f"wyoming://{address}:{port}")


@asynccontextmanager
async def _locked(root, *, wait):
    # Serialize setup and cold starts across servers. Never own an existing listener.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        async with asyncio.timeout(START_TIMEOUT):
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if not wait:
                        raise ValueError(
                            "Faster Whisper setup is already in progress. Reopen Settings shortly."
                        ) from None
                    await asyncio.sleep(0.1)
        yield
    finally:
        os.close(fd)


async def _start(host, port, services, *, approval=None, current=None):
    root = whisper_setup.directory(port, create=approval == "install")
    async with _locked(root, wait=approval is None):
        if await _listening(host, port):
            return await _recognizer(host, port)
        if await _other_family(host, port):
            return False
        if approval:
            if await whisper_setup.action(root) != approval or not current():
                raise ValueError(
                    "Transcription setup changed. Reopen Settings and review it again."
                )
            if approval == "install":
                await whisper_setup.install(root)
                if await _listening(host, port):
                    return await _recognizer(host, port)
                if await _other_family(host, port):
                    return False
        if current and not current():
            raise ValueError("Settings changed during setup. Reopen Settings before starting.")
        async with asyncio.timeout(START_TIMEOUT):
            return await _launch(root, host, port, services, current)


async def _launch(root, host, port, services, current):
    child = None
    try:
        address = "[::1]" if host == "::1" else "127.0.0.1"
        # Batch recognition stages WAVs even with Studio recording off.
        scratch = services.enter_context(TemporaryDirectory(prefix="studio-speech-"))
        env = {k: os.environ[k] for k in ("HOME", "LANG", "PATH") if k in os.environ}
        env.update(TMPDIR=scratch, HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        child = await asyncio.create_subprocess_exec(
            whisper_setup.interpreter(root),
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
                if not await _recognizer(host, port) or (current and not current()):
                    return False
                services.push_async_callback(_stop, child)
                child = None
                return True
            await asyncio.sleep(0.1)
        return False
    finally:
        if child is not None:
            await _stop(child)


async def setup(active, port, action, services, current):
    """An approval selects a configured port, never a command, path or download URL."""
    hosts = [host for host, p in _ports(active, "stt") if p == port]
    if not hosts or port == studio_port() or any(p == port for _, p in _ports(active, "tts")):
        raise ValueError("Choose a dedicated local Wyoming transcription port in Settings.")
    try:
        if await _start(hosts[0], port, services, approval=action, current=current):
            return
    except OSError:
        raise ValueError(
            "Could not prepare Faster Whisper. Check the port, disk space and permissions "
            "in the Studio data directory, then try again."
        ) from None
    raise ValueError("Faster Whisper could not start. Check the port and local installation.")


async def check(active, services=None, *, offers=None):
    """Startup may run an existing helper. Readiness checks never install or download."""
    try:
        endpoints = set(_ports(active, "stt"))
        synthesis_ports = {port for _, port in _ports(active, "tts")}
    except ValueError:
        return ["Check the server speech profiles."]

    async def issue(host, port):
        if port == studio_port():
            return f"Choose a Wyoming transcription port other than Studio’s port {port}."
        if not find_spec("wyoming"):
            return "Reinstall Studio with its Wyoming client and restart to use transcription."
        try:
            if await _listening(host, port):
                if await _recognizer(host, port):
                    return
                return (
                    f"Port {port} is in use but did not advertise Wyoming transcription. "
                    "Check the service or choose another port."
                )
            if ("::1", port) in endpoints and len([p for _, p in endpoints if p == port]) > 1:
                return f"Choose a single loopback address for Wyoming transcription on port {port}."
            if port not in synthesis_ports and not await _other_family(host, port):
                root = whisper_setup.directory(port)
                action = await whisper_setup.action(root)
                if (
                    services is not None
                    and action == "start"
                    and await _start(host, port, services)
                ):
                    return
                if offers is not None:
                    offers[port] = action
                return (
                    f"Wyoming reply transcription is offline on port {port}. "
                    "Start your service or set up Faster Whisper under Reply transcription."
                )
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

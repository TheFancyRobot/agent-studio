"""On-device macOS reply recognition over a private, single-use Unix socket."""

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import wave
from io import BytesIO
from pathlib import Path


class AppleSpeechError(ValueError):
    """Fixed diagnostics safe to include in run history."""


def _environment():
    return {k: os.environ[k] for k in ("HOME", "LANG", "TMPDIR", "PATH") if k in os.environ}


def build(directory):
    if sys.platform != "darwin":
        raise ValueError("Apple speech recognition requires macOS")
    source = Path(__file__).with_name("AppleSpeech.swift")
    app = Path(directory) / "Agent Studio Speech.app"
    executable = app / "Contents/MacOS/AppleSpeech"
    executable.parent.mkdir(parents=True)
    shutil.copyfile(source.with_suffix(".plist"), app / "Contents/Info.plist")
    env = _environment()
    try:
        subprocess.run(
            ["/usr/bin/swiftc", source, "-o", executable], env=env, check=True, timeout=60
        )
        subprocess.run(
            ["/usr/bin/codesign", "--force", "--sign", "-", app],
            env=env,
            check=True,
            timeout=10,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError(
            "Cannot build Apple speech helper. Check the Xcode Command Line Tools."
        ) from None
    return str(app)


async def _connect(server, helper, locale, rate, size):
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/open",
        "-n",
        "-g",
        helper,
        "--args",
        server.getsockname(),
        locale,
        str(rate),
        str(size),
        env=_environment(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        if await proc.wait():
            raise AppleSpeechError("Cannot start the Apple speech helper.")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    loop = asyncio.get_running_loop()
    connection, _ = await loop.sock_accept(server)
    return connection


async def _exchange(helper, locale, rate, pcm):
    # Keep paths short enough for sockaddr_un even when TMPDIR is long.
    with tempfile.TemporaryDirectory(dir="/tmp") as folder, socket.socket(socket.AF_UNIX) as server:
        path = folder + "/speech"
        server.bind(path)
        server.listen(1)
        server.setblocking(False)
        try:
            async with asyncio.timeout(10):
                connection = await _connect(server, helper, locale, rate, len(pcm))
        except TimeoutError:
            raise AppleSpeechError("Cannot start the Apple speech helper.") from None
        with connection:
            async with asyncio.timeout(45):
                loop = asyncio.get_running_loop()
                await loop.sock_sendall(connection, pcm)
                response = bytearray()
                while chunk := await loop.sock_recv(connection, 8192):
                    response.extend(chunk)
                    if len(response) > 1 + 4 * 64000:  # Status byte and UTF-8 event text.
                        raise AppleSpeechError("Apple transcript exceeded the size limit.")
                return response


async def recognize(helper, locale, audio=None):
    rate, pcm = 0, b""
    if audio is not None:
        with wave.open(BytesIO(audio)) as wav:
            rate, frames = wav.getframerate(), wav.getnframes()
            if (
                wav.getnchannels() != 1
                or wav.getsampwidth() != 2
                or not 8000 <= rate <= 96000
                or not 0 < frames <= rate * 60
            ):
                raise AppleSpeechError("Expected up to 60 seconds of mono PCM16 at 8–96 kHz.")
            pcm = wav.readframes(frames)
            if len(pcm) != frames * 2:
                raise AppleSpeechError("Incomplete Apple speech segment.")
    try:
        response = await _exchange(helper, locale, rate, pcm)
    except TimeoutError:
        if audio is not None:
            raise AppleSpeechError("Apple speech recognition timed out.") from None
        raise AppleSpeechError(
            "Apple speech timed out. Check the macOS permission prompt."
        ) from None
    if response == b"\x02":
        raise AppleSpeechError("On-device recognition unavailable. Check the Apple speech locale.")
    if response == b"\x03":
        raise AppleSpeechError("Allow Speech Recognition in macOS Privacy & Security.")
    if response == b"\x06":
        raise AppleSpeechError(
            "Apple speech unavailable. Check Dictation in macOS Keyboard settings."
        )
    if not response.startswith(b"\x00"):
        raise AppleSpeechError("Apple speech recognition failed.")
    text = response[1:].decode().strip()
    if audio is not None and (not text or len(text) > 64000):
        raise AppleSpeechError("Missing or oversized Apple transcript.")
    return text

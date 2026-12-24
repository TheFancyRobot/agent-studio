"""Install only the operator-approved local Wyoming runtime and pinned base model."""

import asyncio
import hashlib
import os
import shutil
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

import httpx

from .startup import check_directory, data_home

REQUIREMENTS = Path(__file__).with_name("wyoming-requirements.txt")
MODEL = "https://huggingface.co/Systran/faster-whisper-base/resolve/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
FILES = {
    "config.json": (2309, "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a"),
    "tokenizer.json": (2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    "vocabulary.txt": (459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
    "model.bin": (145217532, "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"),
}


def directory(port, *, create=False):
    home = data_home()
    root = home / "agent-studio" / "wyoming" / str(port)
    for path in (home, root.parent.parent, root.parent, root):
        if create:
            path.mkdir(mode=0o700, parents=path == home, exist_ok=True)
        if os.path.lexists(path):
            check_directory(path, 0o077 if path == root else 0o022)
    for path in (root / "base", root / "runtime", root / "bin"):
        if os.path.lexists(path):
            check_directory(path, 0o022)
    return root


def interpreter(root):
    # Preserve environments prepared with the original manual setup guide.
    legacy = root / "bin/python"
    if legacy.is_file() and not (root / "runtime").exists():
        return legacy
    return root / "runtime/bin/python"


def _runtime_ready(root):
    python = interpreter(root)
    return python.is_file() and (
        python == root / "bin/python"
        or any(
            (root / "runtime/lib").glob("python*/site-packages/wyoming_faster_whisper/__main__.py")
        )
    )


def _missing(root):
    managed = interpreter(root) != root / "bin/python"
    for name, (size, checksum) in FILES.items():
        path = root / "base" / name
        if not path.is_file():
            yield name
        elif managed:
            with path.open("rb") as file:
                if (
                    path.stat().st_size != size
                    or hashlib.file_digest(file, "sha256").hexdigest() != checksum
                ):
                    yield name


async def action(root):
    if not _runtime_ready(root) or await asyncio.to_thread(lambda: any(_missing(root))):
        return "install"
    return "start"


async def _runtime(stage):
    uv = shutil.which("uv")
    if not uv:
        raise ValueError("Install uv and restart Studio to set up Faster Whisper.")

    async def run(*args):
        process = await asyncio.create_subprocess_exec(
            uv,
            "--no-config",
            "--no-python-downloads",
            "--no-cache",
            *args,
            cwd=stage,
            env={"HOME": str(stage), "PATH": os.defpath},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            if await process.wait():
                raise ValueError(
                    "Faster Whisper installation failed. Check PyPI access, available disk space "
                    "and wheel support for your platform, then try again."
                )
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()

    await run("venv", "--relocatable", "--python", sys.executable, "runtime")
    await run(
        "pip",
        "install",
        "--python",
        "runtime/bin/python",
        "--only-binary=:all:",
        "--default-index",
        "https://pypi.org/simple",
        "--require-hashes",
        "-r",
        REQUIREMENTS,
    )


async def _download(client, path):
    size, checksum = FILES[path.name]
    digest = hashlib.sha256()
    url = httpx.URL(f"{MODEL}/{path.name}")
    for _ in range(5):
        if url.scheme != "https" or not (
            url.host == "huggingface.co" or url.host.endswith((".huggingface.co", ".hf.co"))
        ):
            break
        async with client.stream("GET", url) as response:
            if response.is_redirect:
                url = url.join(response.headers["location"])
                continue
            response.raise_for_status()
            with path.open("xb") as file:
                async for chunk in response.aiter_bytes():
                    if file.tell() + len(chunk) > size:
                        break
                    digest.update(chunk)
                    file.write(chunk)
                else:
                    if file.tell() == size and digest.hexdigest() == checksum:
                        return
            break
    raise ValueError("The Faster Whisper model failed verification. Try the download again.")


async def install(root):
    """Caller holds the port lock. Publish only complete components and reuse them on retry."""
    try:
        async with asyncio.timeout(600):
            with TemporaryDirectory(dir=root) as tmp:
                stage = Path(tmp)
                if not _runtime_ready(root):
                    await _runtime(stage)
                    runtime = root / "runtime"
                    if runtime.exists():
                        # Preserve an incomplete installation rather than deleting user data.
                        runtime.rename(Path(mkdtemp(dir=root, prefix="previous-")) / "runtime")
                    (stage / "runtime").rename(runtime)
                base = root / "base"
                base.mkdir(mode=0o700, exist_ok=True)
                async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
                    for name in await asyncio.to_thread(list, _missing(root)):
                        await _download(client, stage / name)
                        (stage / name).rename(base / name)
    except (httpx.HTTPError, httpx.InvalidURL, KeyError):
        raise ValueError(
            "Model download failed. Check access to Hugging Face and try again."
        ) from None
    except TimeoutError:
        raise ValueError(
            "Faster Whisper setup timed out. Check your connection and retry."
        ) from None

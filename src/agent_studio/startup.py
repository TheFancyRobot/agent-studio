"""Prepare the browser and default workspace for the ags quickstart."""

import fcntl
import json
import os
import shutil
import stat
import subprocess
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

STATIC = Path(__file__).resolve().with_name("static")


def studio_port():
    return int(os.getenv("STUDIO_PORT", "8765"))


def data_home():
    path = Path(os.environ.get("XDG_DATA_HOME") or "~/.local/share").expanduser()
    return (path if path.is_absolute() else Path.home() / ".local/share").resolve()


def check_directory(path, forbidden_mode):
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & forbidden_mode
    ):
        raise ValueError(
            f"Unsafe default workspace location at {path}. Pass a trusted path to ags serve."
        )


def _user_directory(path, forbidden_mode):
    try:
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
    except FileExistsError:
        pass
    check_directory(path, forbidden_mode)


def has_definition(root):
    return any(os.path.lexists(root / name) for name in ("studio.yaml", "studio.config.yml"))


def workspace_directory():
    from .checkouts import initialize
    from .workspace import init

    cwd = Path.cwd()
    if has_definition(cwd):
        return cwd, None
    home = data_home()
    app_data = home / "agent-studio"
    root = app_data / "workspace"
    _user_directory(home, 0o022)
    _user_directory(app_data, 0o022)
    _user_directory(root, 0o077)
    if has_definition(root):
        return root, None
    print(f"Creating an empty workspace at {root}", flush=True)
    initialize(root)
    return root, init(root, split=True)


def _editable_web():
    checkout = STATIC.parents[2]
    web = checkout / "web"
    try:
        source = json.loads(distribution("agent-studio").read_text("direct_url.json") or "{}")
    except (PackageNotFoundError, ValueError):
        return None
    if (
        source.get("dir_info", {}).get("editable")
        and source.get("url") == checkout.as_uri()
        and web.resolve() == web
        and (web / "package-lock.json").is_file()
    ):
        return web
    return None


def _built_since():
    try:
        return min(
            (STATIC / name).stat().st_mtime_ns
            for name in ("index.html", "team.html", "third-party.txt")
        )
    except FileNotFoundError:
        return 0


def prepare_frontend():
    web = _editable_web()
    if web is None:
        if not _built_since():
            raise ValueError(
                "Browser assets are missing. Use an editable checkout or a built wheel."
            )
        return
    if STATIC.is_symlink():
        raise ValueError("Refusing to build into a linked browser assets directory.")
    # Two simultaneous quickstarts share the same installed dependencies and output.
    fd = os.open(web, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        built = _built_since()
        sources = (
            *web.glob("*.html"),
            *web.glob("*.json"),
            web / "vite.config.ts",
            web / "notices.mjs",
            *web.joinpath("src").rglob("*"),
            *web.joinpath("public").rglob("*"),
        )
        if built and not any(p.stat().st_mtime_ns > built for p in sources if p.is_file()):
            return
        npm = shutil.which("npm")
        if not npm:
            raise ValueError("Install Node.js and npm to build the browser app from source.")
        print("Building the Agent Studio browser app…", flush=True)
        env = {name: value for name, value in os.environ.items() if not name.startswith("STUDIO_")}
        try:
            subprocess.run(
                [npm, "ci", "--include=dev", "--ignore-scripts", "--no-audit", "--no-fund"],
                cwd=web,
                env=env,
                check=True,
            )
            subprocess.run([npm, "run", "build"], cwd=web, env=env, check=True)
        except subprocess.CalledProcessError:
            raise ValueError(
                "Browser build failed. Check the npm output above and try again."
            ) from None
        if not _built_since():
            raise ValueError("Browser build did not produce the expected files.")
    finally:
        os.close(fd)

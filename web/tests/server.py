import os
import subprocess
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as temp:
    exe = Path("../.venv/bin/agent-studio")
    env = {k: v for k, v in os.environ.items() if not k.startswith("STUDIO_")}
    env["STUDIO_KEY_FILE"] = str(Path(temp) / "key")
    root = Path(temp) / "workspace"
    subprocess.run([exe, "keygen", env["STUDIO_KEY_FILE"]], env=env, check=True)
    subprocess.run([exe, "init", root], env=env, check=True)
    subprocess.run([exe, "serve", root], env={**env, "STUDIO_PORT": "18765"}, check=True)

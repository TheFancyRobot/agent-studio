import os
import subprocess
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as temp:
    exe = Path("../.venv/bin/agent-studio")
    subprocess.run([exe, "init", temp], check=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("STUDIO_")}
    subprocess.run([exe, "serve", temp], env={**env, "STUDIO_PORT": "18765"}, check=True)

import runpy
import site
import subprocess
import sys
from pathlib import Path

import pytest

from agent_studio import workspace

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_upgrade.py"


async def test_seed_booking_history(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(tmp_path / "original.key"))
    await runpy.run_path(str(SCRIPT))["exercise"]("original")
    assert (tmp_path / "recovery.key").is_file()


def test_reject_same_upgrade_environment(tmp_path):
    alias = tmp_path / "same-environment"
    alias.symlink_to(sys.prefix, target_is_directory=True)
    result = subprocess.run(
        [sys.executable, SCRIPT, sys.executable, alias / "bin" / Path(sys.executable).name],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert "Use two different virtual environments" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("layout", ["shared", "editable", "nested"])
def test_reject_environments_without_their_own_wheel(tmp_path, layout):
    previous = tmp_path / "previous"
    candidate = (previous if layout == "nested" else tmp_path) / "candidate"
    environments = [previous, candidate]
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", *environments],
        check=True,
        timeout=30,
    )
    shared = [*site.getsitepackages(), str(Path(workspace.__file__).resolve().parents[1])]
    interpreters = []
    for environment in environments:
        python = environment / "bin/python"
        library = Path(
            subprocess.check_output(
                [python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                text=True,
                timeout=10,
            ).strip()
        )
        if layout == "shared":
            (library / "shared.pth").write_text("\n".join(shared) + "\n")
        elif layout == "nested" and environment == previous:
            (library / "shared.pth").write_text(
                str(candidate / library.relative_to(previous)) + "\n"
            )
        else:
            package = library / "agent_studio"
            package.mkdir()
            (package / "__init__.py").touch()
            (package / "workspace.py").touch()
            info = library / "agent_studio-0.0.dist-info"
            info.mkdir()
            (info / "METADATA").write_text("Name: agent-studio\nVersion: 0.0\n")
            if layout == "editable":
                (info / "direct_url.json").write_text('{"dir_info":{"editable":true}}')
        interpreters.append(python)
    result = subprocess.run(
        [sys.executable, SCRIPT, *interpreters],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert "Install a separate Agent Studio wheel in each virtual environment" in result.stderr
    assert not result.stdout

import subprocess
import sys
from pathlib import Path


def test_reject_same_upgrade_environment(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/check_upgrade.py"
    alias = tmp_path / "same-environment"
    alias.symlink_to(Path(sys.executable).parent, target_is_directory=True)
    result = subprocess.run(
        [sys.executable, script, sys.executable, alias / Path(sys.executable).name],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert "Use two different virtual environments" in result.stderr
    assert not result.stdout

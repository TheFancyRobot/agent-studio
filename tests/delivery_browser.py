"""Fictional provider transport for the browser's real CLI and workspace service."""

import sys
from pathlib import Path

import pytest
from test_delivery import Vapi, authored, install, policy, settings, setup

from agent_studio.cli import main


def serve():
    with pytest.MonkeyPatch.context() as patch:
        root = setup(
            Path(sys.argv[1]),
            patch,
            {"voice": {"type": "vapi", "environments": {"dev": {"org": "desk-dev"}}}},
        )
        authored(root)
        path = policy(root, settings(root))
        install(patch, Vapi())
        sys.argv = ["ags", "open", str(root), "--delivery-policy", str(path)]
        return main()


if __name__ == "__main__":
    sys.exit(serve())

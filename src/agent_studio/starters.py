"""Build a provider starter in a new checkout. Never execute the starter's code."""

import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from . import checkouts
from .layouts import ELEVENLABS, RETELL, VAPI

VAPI_GITOPS = "https://github.com/VapiAI/gitops.git"
VAPI_COMMIT = "8f2dbb7b5d74b9a1891eea3ed0c9fe8670f035eb"


def _vapi_gitops(root, cache):
    # Keep the upstream history and any remote configuration out of the new repository.
    def git(*args):
        return checkouts.git(
            root, f"--git-dir={cache}", f"--work-tree={root}", *args, isolated=True
        )

    try:
        git("init", "-q", "--template=", "--object-format=sha1")
        git(
            "fetch",
            "--quiet",
            "--no-tags",
            "--depth=1",
            "--no-recurse-submodules",
            VAPI_GITOPS,
            VAPI_COMMIT,
        )
        git("read-tree", "--reset", "-u", VAPI_COMMIT)
    except ValueError:
        raise ValueError(
            "Could not download the pinned Vapi GitOps starter. Check Git and GitHub access "
            "or use --template lightweight for offline setup."
        ) from None


def prepare(root, provider, template, org):
    if org is not None and (
        provider != "vapi" or not re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?", org)
    ):
        raise ValueError("Use a lowercase Vapi --org slug, for example staging.")
    if provider == "retell" and template == "full":
        raise ValueError("Retell has a lightweight starter only.")
    if os.path.lexists(root) or checkouts.repository(root.resolve()):
        raise ValueError(
            "Use a new directory outside Git for a starter. Inspect existing repositories instead."
        )
    connection = {"type": provider}
    root.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root.parent) as temporary:
        stage = Path(temporary).resolve() / "checkout"
        checkouts.initialize(stage)
        ignore = stage / ".gitignore"
        if provider == "vapi":
            org = org or "dev"
            connection["environments"] = {"dev": {"org": org}}
            if template == "full":
                _vapi_gitops(stage, stage.parent / "upstream")
                # Vapi setup needs resources/<org> to be absent on the first pull.
            else:
                for folder in VAPI.values():
                    (stage / "resources" / org / folder).mkdir(parents=True)
                (stage / "state" / org).mkdir(parents=True)
                ignore.write_text(
                    "state/*/local/\n.vapi-state.*.snapshots/\n.vapi-state-hash/\n*.bkp.*\n"
                )
        elif provider == "elevenlabs":
            # The data layout produced by elevenlabs agents init (CLI 1.21.0).
            for kind, folder in ELEVENLABS.items():
                (stage / folder).mkdir()
                if template != "lightweight":
                    (stage / f"{kind}.json").write_text(json.dumps({kind: []}, indent=4))
            ignore.write_text(".elevenlabs/\n")
            if template != "lightweight":
                (stage / ".env.example").write_text(
                    "# ElevenLabs API Key\nELEVENLABS_API_KEY=your_api_key_here\n"
                )
        else:
            for folder in RETELL:
                (stage / "resources" / "dev" / folder).mkdir(parents=True)
        if (stage / ".env.example").is_file():
            with ignore.open("a") as rules:
                rules.write("\n.env*\n!/.env.example\n")
        stage.rename(root)
    return {provider: connection}

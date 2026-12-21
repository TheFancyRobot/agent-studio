import json

import pytest
from fastapi.testclient import TestClient

from agent_studio import plugins
from agent_studio.adapters import adapters, configured_model
from agent_studio.api import create_app
from agent_studio.workspace import init


@pytest.fixture
def package(tmp_path, monkeypatch):
    name = "studio_contract_test"
    folder = tmp_path / name
    folder.mkdir()
    (folder / "__init__.py").write_text(
        "from pathlib import Path\nPath(__file__).with_name('loaded').touch()\n"
        "raise RuntimeError('never expose this secret')"
    )
    dist = tmp_path / "studio_contract_test-1.2.0.dist-info"
    dist.mkdir()
    (dist / "RECORD").write_text("studio_contract_test/agent-studio.json,,\n")
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: studio-contract-test\nVersion: 1.2.0\n"
    )
    (dist / "entry_points.txt").write_text(
        "[agent_studio.manifests]\nprobe = studio_contract_test\n"
        "[agent_studio.targets]\nprobe = studio_contract_test:target\n"
        "[agent_studio.inference]\nprobe = studio_contract_test:model\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("STUDIO_PLUGINS", "")

    def write(**options):
        manifest = {
            "id": "probe",
            "version": "1.2.0",
            "sdk_min": 1,
            "sdk_max": 1,
            "capabilities": ["target", "inference"],
            "settings": {"provider_key": "secret"},
            "access": ["credentials"],
            "dependencies": [],
        }
        manifest.update(options)
        (folder / "agent-studio.json").write_text(json.dumps(manifest))
        return manifest

    return write


def test_discover_without_activation(package, tmp_path, monkeypatch):
    manifest = package()
    assert {"manifest": manifest, "status": "compatible"} in plugins.discover()
    init(tmp_path / "lab")
    with TestClient(create_app(tmp_path / "lab"), base_url="http://127.0.0.1") as client:
        assert "probe" not in client.get("/api/project").json()["targets"]
        assert {"manifest": manifest, "status": "compatible"} in client.get("/api/plugins").json()
    assert not (tmp_path / "studio_contract_test/loaded").exists()
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="Cannot load target plugin") as e:
        adapters()
    assert "secret" not in str(e.value)
    assert (tmp_path / "studio_contract_test/loaded").exists()


def test_manifest_must_belong_to_package(package, tmp_path, monkeypatch):
    package()
    (tmp_path / "studio_contract_test-1.2.0.dist-info/RECORD").write_text("unrelated,,\n")
    assert {"status": "invalid"} in plugins.discover()
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="Invalid plugin manifest"):
        adapters()
    assert not (tmp_path / "studio_contract_test/loaded").exists()


@pytest.mark.parametrize(
    ("options", "status"),
    [
        ({"sdk_min": 2, "sdk_max": 3}, "incompatible"),
        ({"dependencies": ["uninstalled-fixture-8fdb7"]}, "missing dependency"),
        ({"version": "1.0"}, "invalid"),
        ({"sdk_max": 0}, "invalid"),
        ({"id": "other"}, "invalid"),
        ({"access": ["network", "network"]}, "invalid"),
        ({"settings": {"key": "never expose this secret"}}, "invalid"),
        ({"capabilities": ["unknown"]}, "invalid"),
    ],
)
def test_manifest_blocks_both_factories_before_import(package, options, status, monkeypatch):
    package(**options)
    rows = plugins.discover()
    assert any(r["status"] == status for r in rows)
    assert "never expose" not in str(rows)
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    match = "manifest" if status == "invalid" else status
    with pytest.raises(ValueError, match=match):
        adapters()
    monkeypatch.setenv("STUDIO_JUDGE_URL", "plugin:probe")
    monkeypatch.setenv("STUDIO_JUDGE_MODEL", "test")
    with pytest.raises(ValueError, match=match):
        configured_model("JUDGE")


def test_duplicate_or_wrong_capability(package, monkeypatch):
    package(capabilities=["reporter"])
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="does not match"):
        adapters()
    original = plugins.entry_points
    monkeypatch.setattr(plugins, "entry_points", lambda **kwargs: list(original(**kwargs)) * 2)
    assert any(r["status"] == "duplicate" for r in plugins.discover())
    with pytest.raises(ValueError, match="Duplicate plugin manifest"):
        adapters()

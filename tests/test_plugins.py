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


@pytest.mark.parametrize("bad", ["duplicate", "nested", "record", "metadata", "oversized", "link"])
def test_broken_declaration_is_isolated(package, tmp_path, monkeypatch, bad):
    valid = package()
    good = tmp_path / "independent"
    good.mkdir()
    valid["id"] = "independent"
    (good / "__init__.py").touch()
    (good / "agent-studio.json").write_text(json.dumps(valid))
    info = tmp_path / "independent-1.2.0.dist-info"
    info.mkdir()
    (info / "RECORD").write_text("independent/agent-studio.json,,\n")
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: independent\nVersion: 1.2.0\n")
    (info / "entry_points.txt").write_text("[agent_studio.manifests]\nindependent = independent\n")
    manifest = tmp_path / "studio_contract_test/agent-studio.json"
    dist = tmp_path / "studio_contract_test-1.2.0.dist-info"
    if bad == "duplicate":
        manifest.write_text('{"access": [],' + manifest.read_text()[1:])
    elif bad == "nested":
        manifest.write_text(
            manifest.read_text().replace(
                '{"provider_key":', '{"provider_key":"string","provider_key":'
            )
        )
    elif bad == "record":
        (dist / "RECORD").write_text("studio_contract_test/agent-studio.json,,,unexpected\n")
    elif bad == "metadata":
        (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: studio-contract-test\n")
    elif bad == "oversized":
        manifest.write_text(manifest.read_text().ljust(65537))
    else:
        other = manifest.rename(tmp_path / "external.json")
        manifest.symlink_to(other)

    rows = plugins.discover()
    assert {"status": "compatible", "manifest": valid} in rows
    assert {"status": "invalid"} in rows
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="Invalid plugin manifest"):
        adapters()
    assert not (tmp_path / "studio_contract_test/loaded").exists()


def test_shadowed_factory_is_not_activated(package, tmp_path, monkeypatch):
    package()
    folder = tmp_path / "shadow/studio_contract_test"
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text(
        "from pathlib import Path\nPath(__file__).with_name('loaded').touch()\n"
        "raise RuntimeError('wrong package')"
    )
    monkeypatch.syspath_prepend(str(folder.parent))
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="manifest"):
        adapters()
    assert not (folder / "loaded").exists()


def test_misplaced_entry_point_is_not_activated(package, tmp_path, monkeypatch):
    package()
    points = tmp_path / "studio_contract_test-1.2.0.dist-info/entry_points.txt"
    points.write_text(
        points.read_text().replace("studio_contract_test:target", "other_package:target")
    )
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="manifest"):
        adapters()


def test_legacy_package_still_activates(package, tmp_path, monkeypatch):
    points = tmp_path / "studio_contract_test-1.2.0.dist-info/entry_points.txt"
    points.write_text("[agent_studio.targets]\nprobe = studio_contract_test:target\n")
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="Cannot load target plugin"):
        adapters()
    assert (tmp_path / "studio_contract_test/loaded").exists()


@pytest.mark.parametrize("version,api", [("2.0.0", 1), ("1.2.0", True)])
def test_factory_must_match_declaration(package, monkeypatch, version, api):
    from importlib.metadata import EntryPoint

    from agent_studio.sdk import Adapter, Inference

    package()

    def load(entry):
        if entry.group == "agent_studio.targets":
            return lambda: Adapter(object, version, api=api)
        return lambda **kwargs: Inference(object, version, api=api)

    monkeypatch.setattr(EntryPoint, "load", load)
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="Incompatible plugin"):
        adapters()
    monkeypatch.setenv("STUDIO_JUDGE_URL", "plugin:probe")
    monkeypatch.setenv("STUDIO_JUDGE_MODEL", "test")
    with pytest.raises(ValueError, match="Incompatible inference plugin"):
        configured_model("JUDGE")


@pytest.mark.parametrize("source", ["invalid", "zip"])
def test_unreadable_neighbor_does_not_break_plugins(package, tmp_path, monkeypatch, source):
    from zipfile import ZipFile

    valid = package()
    metadata = "Metadata-Version: 2.1\nName: neighbor\nVersion: 1.2.0\n"
    if source == "invalid":
        dist = tmp_path / "neighbor-1.2.0.dist-info"
        dist.mkdir()
        (dist / "METADATA").write_text(metadata)
        (dist / "entry_points.txt").write_bytes(b"[agent_studio.manifests]\nneighbor = \xff\n")
    else:
        archive = tmp_path / "neighbor.zip"
        with ZipFile(archive, "w") as z:
            z.writestr("neighbor/__init__.py", "raise RuntimeError('do not import')")
            z.writestr("neighbor/agent-studio.json", json.dumps(dict(valid, id="neighbor")))
            z.writestr("neighbor-1.2.0.dist-info/METADATA", metadata)
            z.writestr("neighbor-1.2.0.dist-info/RECORD", "neighbor/agent-studio.json,,\n")
            z.writestr(
                "neighbor-1.2.0.dist-info/entry_points.txt",
                "[agent_studio.manifests]\nneighbor = neighbor\n"
                "[agent_studio.targets]\nneighbor = neighbor:register\n",
            )
        monkeypatch.syspath_prepend(str(archive))
    rows = plugins.discover()
    assert {"status": "compatible", "manifest": valid} in rows
    assert not (tmp_path / "studio_contract_test/loaded").exists()
    if source == "zip":
        assert {"status": "invalid"} in rows
        monkeypatch.setenv("STUDIO_PLUGINS", "neighbor")
        with pytest.raises(ValueError, match="Invalid plugin manifest"):
            adapters()
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="Cannot load target plugin"):
        adapters()
    assert (tmp_path / "studio_contract_test/loaded").exists()


@pytest.mark.parametrize("header", ["Name: studio_contract_test", "", "Name: incorrect"])
def test_unreadable_entries_do_not_unmask_shadowed_package(package, tmp_path, monkeypatch, header):
    package()
    first = tmp_path / "first"
    info = first / "studio_contract_test-2.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"{header}\nVersion: 2.0\n")
    (info / "entry_points.txt").write_bytes(b"\xff")
    monkeypatch.syspath_prepend(str(first))
    assert not list(plugins.entry_points(group=plugins.GROUP, name="probe"))

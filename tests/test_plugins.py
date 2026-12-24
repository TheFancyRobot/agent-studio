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


def test_unverified_distribution_is_withheld(package, tmp_path):
    package(id="private")
    info = tmp_path / "studio_contract_test-1.2.0.dist-info/METADATA"
    info.write_text("Name: unrelated-package\nVersion: 1.2.0\n")
    assert {"status": "invalid"} in plugins.discover()
    assert not (tmp_path / "studio_contract_test/loaded").exists()


def test_manifest_must_belong_to_package(package, tmp_path, monkeypatch):
    package()
    (tmp_path / "studio_contract_test-1.2.0.dist-info/RECORD").write_text("unrelated,,\n")
    assert {"status": "invalid", "distribution": "studio-contract-test"} in plugins.discover()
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
    for name in ("independent", "another"):
        good = tmp_path / name
        good.mkdir()
        (good / "__init__.py").touch()
        (good / "agent-studio.json").write_text(json.dumps(dict(valid, id=name)))
        info = tmp_path / f"{name}-1.2.0.dist-info"
        info.mkdir()
        (info / "RECORD").write_text(f"{name}/agent-studio.json,,\n")
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.2.0\n")
        (info / "entry_points.txt").write_text(
            f"[agent_studio.manifests]\n{name} = {name}\n"
            f"[agent_studio.targets]\n{name} = {name}:target\n"
            f"[agent_studio.inference]\n{name} = {name}:model\n"
        )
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
    for name in ("independent", "another"):
        assert {"status": "compatible", "manifest": dict(valid, id=name)} in rows
    assert {"status": "invalid", "distribution": "studio-contract-test"} in rows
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


@pytest.mark.parametrize("source", ["invalid", "zip", "bad-crc"])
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
        if source == "bad-crc":
            # Alter only the stored entry point contents, leaving the ZIP index readable.
            data = archive.read_bytes()
            assert data.count(b"neighbor:register") == 1
            archive.write_bytes(data.replace(b"neighbor:register", b"neighbor:register".upper()))
        monkeypatch.syspath_prepend(str(archive))
    result = run_validator(monkeypatch)
    assert result.returncode == 0, result.stderr
    assert "probe 1.2.0 compatible" in result.stdout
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


@pytest.mark.parametrize(
    ("role", "group", "capability"),
    [("JUDGE", "judges", "judge"), ("CALLER", "simulators", "simulator")],
)
def test_role_requires_an_explicit_matching_declaration(
    package, tmp_path, monkeypatch, role, group, capability
):
    points = tmp_path / "studio_contract_test-1.2.0.dist-info" / "entry_points.txt"
    factory = f"[agent_studio.{group}]\nprobe = studio_contract_test:role\n"
    original = points.read_text()
    points.write_text(factory)
    monkeypatch.setenv(f"STUDIO_{role}_PLUGIN", "probe")
    for setting in ["KEY", "MODEL", "KEY_SOURCE", "URL"]:
        monkeypatch.delenv(f"STUDIO_{role}_" + setting, raising=False)
    with pytest.raises(ValueError, match="Missing plugin manifest"):
        configured_model(role)
    package()
    points.write_text(original + factory)
    with pytest.raises(ValueError, match="does not match"):
        configured_model(role)
    package(capabilities=[capability], access=[])
    with pytest.raises(ValueError, match="must declare evidence"):
        configured_model(role)
    package(capabilities=[capability], access=["evidence"])
    for setting in ["KEY", "MODEL", "KEY_SOURCE", "URL"]:
        monkeypatch.setenv(f"STUDIO_{role}_" + setting, "workspace")
        with pytest.raises(ValueError, match="Choose either"):
            configured_model(role)
        monkeypatch.delenv(f"STUDIO_{role}_" + setting)
    loaded = tmp_path / "studio_contract_test" / "loaded"
    assert not loaded.exists()
    with pytest.raises(ValueError, match="Cannot load") as exc:
        configured_model(role)
    assert "never expose" not in str(exc.value)
    assert loaded.exists()


async def test_judge_plugin_cannot_rewrite_evidence_or_cite_another_turn():
    from agent_studio.evaluation import check
    from agent_studio.schema import Check
    from agent_studio.sdk import Judgment

    async def judge(criterion, events):
        assert criterion == "Confirm time"
        assert [e["id"] for e in events] == [2]
        events[0]["data"]["time"] = "rewritten"
        return result

    plugin = plugins.RolePlugin("probe", "judge", "1", judge)
    rule = Check(kind="judge", name="Check", expect="Confirm time", turn=2)
    original = {
        "events": [
            {"id": 1, "turn": 1, "kind": "caller"},
            {"id": 2, "turn": 2, "kind": "agent", "data": {"time": "10"}},
        ]
    }
    for result in [
        Judgment(outcome="pass", reason="Other turn", evidence=[1]),
        Judgment(outcome="pass", reason="Empty", evidence=[]),
        Judgment.model_construct(outcome="pass", reason="Invalid", evidence=[True]),
        {"outcome": "pass", "reason": "Not a judgment", "evidence": [2]},
    ]:
        decision = await check(rule, original, False, plugin)
        assert decision["outcome"] == "inconclusive" and not decision["evidence"]
    result = Judgment(outcome="pass", reason="At 10", evidence=[2])
    assert (await check(rule, original, False, plugin))["outcome"] == "pass"
    assert original["events"][1]["data"]["time"] == "10"


async def test_simulator_validates_output_and_redacts_errors():
    async def next_turn(persona, events):
        events.clear()
        if isinstance(result, Exception):
            raise result
        return result

    plugin = plugins.RolePlugin("probe", "simulator", "1", next_turn)
    events = [{"id": 1, "text": "Opening"}]
    for result in ["", "  ", "x" * 8001, {"duration_ms": 1}, RuntimeError("secret")]:
        with pytest.raises(ValueError, match="simulator plugin failed") as exc:
            await plugin.apply("Persona", events)
        assert "secret" not in str(exc.value)
    for result in [None, "Friday"]:
        assert await plugin.apply("Persona", events) == result
    assert len(events) == 1


def test_evaluator_must_declare_evidence(package, tmp_path):
    package(capabilities=["evaluator"], access=[])
    points = tmp_path / "studio_contract_test-1.2.0.dist-info" / "entry_points.txt"
    points.write_text(
        points.read_text() + "[agent_studio.evaluators]\nprobe = studio_contract_test:evaluator\n"
    )
    with pytest.raises(ValueError, match="must declare evidence"):
        plugins.load_role("probe", "evaluator")
    assert not (tmp_path / "studio_contract_test" / "loaded").exists()


async def test_evaluator_scope_history_and_rejudge_preview(tmp_path):
    from agent_studio.sdk import Judgment
    from agent_studio.workspace import Workspace

    seen = []

    async def evaluate(rule, events):
        seen.append([e["turn"] for e in events])
        rule["expect"] = "rewritten"
        events.clear()
        return Judgment(outcome="pass", reason="Matches", evidence=[citation])

    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        p = w.project()
        p["definition"]["scenarios"][0]["checks"] = [
            {"name": "Check", "kind": "evaluator", "expect": "Friday", "turn": 2}
        ]
        w.save(p["revision"], None, p["definition"])
        (id,) = w.launch("reschedule", "", None, False, None)
        await w.jobs[id]
        original = w.get(id)
        assert original["verdict"] == "inconclusive"
        old_token = w.project()["rejudge_revision"]
        missing = w.launch_grades(id)
        assert missing["evaluator"] is None and missing["evaluator_checks"] == 1
        w.evaluator = plugins.RolePlugin("probe", "evaluator", "1", evaluate)
        with pytest.raises(ValueError, match="expired"):
            w.launch_grades(id, missing["revision"])
        with pytest.raises(ValueError, match="Grading settings changed"):
            w.rejudge(id, old_token)
        preview = w.launch_grades(id)
        assert preview["evaluator"] == w.project()["evaluator"] and not seen
        citation = 1
        w.launch_grades(id, preview["revision"])
        await w.jobs[id]
        assert w.get(id)["verdict"] == "inconclusive"
        citation = 4
        w.rejudge(id, w.project()["rejudge_revision"])
        await w.jobs[id]
        result = w.get(id)
        assert result["verdict"] == "pass"
        assert all(set(turns) == {2} for turns in seen) and len(seen) == 2
        assert result["attempts"] == original["attempts"]
        assert result["grades"][0] == original["grades"][0]
        grade = result["grades"][-1]
        assert grade["policy"]["evaluator"]["plugin"] == "probe"
        assert grade["policy"]["checks"][0]["expect"] == "Friday"
        assert grade["revision"] != original["grades"][0]["revision"]
    finally:
        await w.stop()


@pytest.mark.parametrize(
    ("registration", "access", "status"),
    [
        ("", ["evidence"], "missing evaluator factory"),
        ("probe = wrong_package:build", ["evidence"], "invalid evaluator registration"),
        ("probe = studio_contract_test", ["evidence"], "invalid evaluator registration"),
        ("probe = studio_contract_test:", ["evidence"], "invalid evaluator registration"),
        ("probe = studio_contract_test:build", [], "invalid evaluator registration"),
        ("probe = studio_contract_test.lib:build [extra]", ["evidence"], "compatible"),
        (
            "probe = studio_contract_test:a\nprobe = studio_contract_test:b",
            ["evidence"],
            "duplicate evaluator factory",
        ),
    ],
)
def test_registration_status_before_import(package, tmp_path, registration, access, status):
    manifest = package(capabilities=["target", "evaluator"], access=access)
    points = tmp_path / "studio_contract_test-1.2.0.dist-info/entry_points.txt"
    points.write_text(points.read_text() + "[agent_studio.evaluators]\n" + registration + "\n")
    assert {"manifest": manifest, "status": status} in plugins.discover()
    assert not (tmp_path / "studio_contract_test/loaded").exists()


def run_validator(monkeypatch):
    import os
    import subprocess
    import sys

    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(sys.path))
    monkeypatch.delenv("PYDANTIC_DISABLE_PLUGINS", raising=False)
    return subprocess.run(
        [sys.executable, "-m", "agent_studio.plugins", "probe"],
        check=False,
        capture_output=True,
        text=True,
    )


def test_offline_plugin_validation(package, tmp_path, monkeypatch):
    points = tmp_path / "studio_contract_test-1.2.0.dist-info/entry_points.txt"
    points.write_text(points.read_text() + "[pydantic]\nprobe = studio_contract_test:instrument\n")
    for options, result, message in [
        ({}, 0, "probe 1.2.0 compatible with SDK 1"),
        ({"capabilities": ["reporter"]}, 1, "missing reporter factory"),
        ({"settings": {"key": "private-value"}}, 1, "missing or invalid"),
    ]:
        package(**options)
        proc = run_validator(monkeypatch)
        assert proc.returncode == result
        assert message in proc.stdout + proc.stderr
        assert "private-value" not in proc.stdout + proc.stderr
        assert not (tmp_path / "studio_contract_test/loaded").exists()


def test_same_distribution_metadata_cannot_supply_another_packages_factory(
    package, tmp_path, monkeypatch
):
    manifest = package(capabilities=["target"])
    owner = tmp_path / "studio_contract_test-1.2.0.dist-info"
    (owner / "entry_points.txt").write_text(
        "[agent_studio.manifests]\nprobe = studio_contract_test\n"
    )
    other = tmp_path / "unrelated-1.2.0.dist-info"
    other.mkdir()
    (other / "METADATA").write_bytes((owner / "METADATA").read_bytes())
    (other / "entry_points.txt").write_text(
        "[agent_studio.targets]\nprobe = studio_contract_test:target\n"
    )
    assert {"manifest": manifest, "status": "invalid target registration"} in plugins.discover()
    monkeypatch.setenv("STUDIO_PLUGINS", "probe")
    with pytest.raises(ValueError, match="manifest does not match"):
        adapters()
    assert not (tmp_path / "studio_contract_test/loaded").exists()

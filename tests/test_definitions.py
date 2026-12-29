import json
import os
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from mcp import Client

from agent_studio import checkouts, cli, definitions
from agent_studio.api import create_app
from agent_studio.layouts import CONFIG, SINGLE, config, dump
from agent_studio.schema import digest, parse
from agent_studio.workspace import Workspace, init
from agent_studio.worktree import Tree


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    path = tmp_path / "repo"
    checkouts.initialize(path)
    return path


def put(repo, relative, source):
    file = repo / relative
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(source)
    return file


def snapshot(repo):
    return {
        str(p.relative_to(repo)): p.read_bytes()
        for p in repo.rglob("*")
        if ".git" not in p.parts and p.is_file()
    }


def test_discover_save_and_reopen_mixed_native_checkout(repo):
    assistant = put(repo, "resources/dev/assistants/desk/welcome.md", "---\nname: Desk\n---\nHello")
    put(repo, "resources/dev/simulations/tests/hours.yml", "scenarioId: hours\n")
    put(repo, "resources/prod/squads/support.yaml", "name: Support\n")
    put(repo, "resources/dev/tools/task.ts", "throw Error('never run this')")
    put(repo, "state/dev/state.json", '{"ignored":"secret-marker"}')
    put(repo, ".env.dev", "SECRET=secret-marker")
    put(
        repo,
        "agents.json",
        json.dumps(
            {
                "agents": [
                    {
                        "config": "agent_configs/help.json",
                        "id": "agent_01",
                        "branch_id": "main_01",
                        "branches": {"beta": {"config": "other/beta.yaml", "branch_id": "beta_01"}},
                    }
                ]
            }
        ),
    )
    put(repo, "agent_configs/help.json", '{"name":"desk"}')
    put(repo, "other/beta.yaml", "name: beta\n")
    put(
        repo,
        "tools.json",
        '{"tools":[{"config":"tool_configs/test.json","id":"tool_01","type":"webhook"}]}',
    )
    put(repo, "tool_configs/test.json", '{"name":"demo"}')
    before = snapshot(repo)
    result = definitions.inspect_checkout(repo)
    assert not result["configured"] and snapshot(repo) == before
    assert "secret-marker" not in json.dumps(result)
    assert str(repo) not in json.dumps(result)
    assert set(result["config"]["providers"]) == {"vapi", "elevenlabs"}
    entries = {r["id"]: r for r in result["resources"]}
    assert entries["desk/welcome"]["kind"] == "assistants"
    assert entries["support"]["environment"] == "prod"
    assert entries["task"]["read_only"] and entries["hours"]["kind"] == "simulations"
    assert entries["beta"]["branch"] == "beta" and entries["beta"]["branch_id"] == "beta_01"
    assert entries["help"]["remote_id"] == "agent_01" and entries["test"]["remote_id"] == "tool_01"
    assistant.write_text("Edited externally")
    with pytest.raises(ValueError, match="changed"):
        definitions.inspect_checkout(repo, result["mapping_revision"])
    assert not (repo / CONFIG).exists()
    before = snapshot(repo)
    token = definitions.inspect_checkout(repo)["mapping_revision"]
    assert definitions.inspect_checkout(repo, token)["configured"]
    assert snapshot(repo) == {**before, str(CONFIG): (repo / CONFIG).read_bytes()}
    with pytest.raises(ValueError, match="already exists"):
        definitions.inspect_checkout(repo, token)
    with TestClient(create_app(repo), base_url="http://127.0.0.1") as api:
        assert api.get("/api/resources").json()["mapping_revision"] == token
        assert api.get("/api/project").json()["definition"]["scenarios"] == []


@pytest.mark.parametrize("resources", ["file", "link", "mixed"])
def test_discovery_skips_unrelated_resources_without_weakening_mappings(repo, resources):
    outside = put(repo.parent, "external/assistants/outside.md", "private")
    folder = repo / "resources"
    if resources == "file":
        folder.write_text("unrelated")
    elif resources == "link":
        folder.symlink_to(outside.parent.parent)
    else:
        for name in ("[example]", "odd*name", "bad?name", "bad:name", "other folder"):
            put(repo, f"resources/{name}/assistants/ignored.md", "unrelated")
        (folder / "link").symlink_to(outside.parent.parent)
        put(repo, "resources/nested/.git", "gitdir: anywhere")
        put(repo, "resources/nested/assistants/ignored.md", "unrelated")
        put(repo, "resources/dev/assistants/desk.md", "use this one")

    expected = ["desk"] if resources == "mixed" else []
    before = definitions.inspect_checkout(repo)
    assert [r["id"] for r in before["resources"]] == expected
    put(repo, SINGLE, "version: 1\nproject: Desk\nscenarios: []\n")
    assert definitions.split_checkout(repo)["diff"]
    (repo / SINGLE).unlink()
    init(repo, plaintext=True, split=True)
    assert [r["id"] for r in definitions.inspect_checkout(repo)["resources"]] == expected
    if resources == "mixed":
        (folder / "dev/assistants/link.md").symlink_to(outside)
        with pytest.raises(ValueError, match="linked"):
            definitions.inspect_checkout(repo)


@pytest.mark.parametrize(
    ("kind", "mapping"),
    [
        ("scenarios", None),
        ("scenarios", ["scenarios/reschedule.yaml", "scenarios/confirm.yaml"]),
        ("scenarios", "scenarios/*.yaml"),
        ("scenarios", "drafts/"),
        ("suites", None),
        ("suites", "suites/*.yaml"),
    ],
)
def test_rename_can_reuse_a_path_released_in_the_same_edit(repo, kind, mapping):
    init(repo, examples=True, split=True)
    scenario = repo / "studio/scenarios/confirm.yaml"
    suite = repo / "studio/suites/booking.yaml"
    if mapping:
        if mapping == "drafts/":
            scenario.parent.rename(repo / "studio/drafts")
            target = repo / "studio/drafts/extra/confirm.yml"
            target.parent.mkdir()
            (repo / "studio/drafts/confirm.yaml").rename(target)
            scenario = target
        put(
            repo,
            CONFIG,
            dump({"version": 1, "name": "Agent tests", "studio": {"paths": {kind: mapping}}}),
        )
    if kind == "scenarios":
        scenario.write_text(scenario.read_text().replace("id: confirm", "id: confirm-visit"))
        suite.write_text(suite.read_text().replace("confirm", "confirm-visit"))
    suite.write_text("# Staff note\n" + suite.read_text())
    suite.chmod(0o640)
    w = Workspace(repo)
    try:
        current = w.project()
        draft = deepcopy(current["definition"])
        if kind == "scenarios":
            draft["scenarios"][1]["id"] = "confirm"
            draft["suites"]["booking"][1] = "confirm"
        else:
            draft["suites"]["Booking"] = draft["suites"].pop("booking")
        before = snapshot(repo)
        preview = w.preview(current["revision"], None, draft)
        assert snapshot(repo) == before
        result = w.save(current["revision"], None, draft)
        assert result["source"] == preview["source"] and result["definition"] == draft
        if kind == "scenarios":
            assert "id: confirm\n" in scenario.read_text()
        else:
            assert [p.name for p in suite.parent.iterdir()] == ["Booking.yaml"]
            renamed = suite.parent / "Booking.yaml"
            assert renamed.stat().st_mode & 0o777 == 0o640
            assert renamed.read_bytes() == before["studio/suites/booking.yaml"]
            assert "booking.yaml" in preview["diff"] and "Booking.yaml" in preview["diff"]
    finally:
        w.resources.close()


def test_custom_mappings_retain_defaults_and_native_identifiers(repo):
    put(
        repo,
        CONFIG,
        """version: 1
name: Help
providers:
  support:
    type: vapi
    root: services/voice
    environments:
      dev:
        org: sandbox
        paths:
          assistants: prompts/**/*.md
          tools: functions/
          evals: [quality/evals/, regression/refunds.yml]
  bot:
    type: retell
    root: workers/chat
  runner:
    type: custom
    environments:
      test:
        paths: {skills: skills/*.toml}
studio:
  root: testing
  paths:
    scenarios: conversations/
    suites: suite.yaml
    fixtures: shared/fixtures/
    rubrics: shared/checks/
    caller_profiles: personas/
""",
    )
    for key in (
        "prompts/sub/desk.md",
        "prompts/start.md",
        "functions/ask.yaml",
        "resources/sandbox/squads/inbound.yml",
        "quality/evals/quality.yml",
        "regression/refunds.yml",
        "resources/sandbox/assistants/unused.md",
    ):
        put(repo, "services/voice/" + key, "name: Demo\n")
    put(repo, "workers/chat/resources/dev/conversationFlows/desk.json", "{}")
    put(repo, "skills/book.toml", 'name="book"')
    put(
        repo,
        "testing/conversations/greet.yaml",
        "id: greet\nname: Greet\ntarget: demo\nturns: hello\nchecks: accuracy\ncaller_profile: guest\n",
    )
    put(repo, "testing/suite.yaml", "- greet\n")
    fixture = put(repo, "testing/shared/fixtures/hello.yml", "# Keep formatting\n- Hi!\n")
    put(
        repo,
        "testing/shared/checks/accuracy.yml",
        "- {name: Hello, kind: contains, expect: Hello}\n",
    )
    put(repo, "testing/personas/guest.yml", "goal: Say hello\nbehavior: brevity\n")
    result = definitions.inspect_checkout(repo)
    assert {r["id"] for r in result["resources"]} == {
        "sub/desk",
        "start",
        "ask",
        "inbound",
        "quality",
        "refunds",
        "desk",
        "book",
    }
    w = Workspace(repo)
    try:
        before = snapshot(repo)
        current = w.project()
        assert current["split"] and current["revision"] == result["revision"]
        assert "greet" in current["resolved_callers"]
        assert parse(current["source"]).resolved["greet"].turns == ["Hi!"]
        draft = current["definition"]
        draft["scenarios"][0]["name"] = "New greeting"
        preview = w.preview(current["revision"], None, draft)
        assert "testing/conversations/greet.yaml" in preview["diff"]
        assert "hello.yml" not in preview["diff"] and snapshot(repo) == before
        saved = w.save(current["revision"], preview["source"], None)
        assert saved["definition"] == draft
        after = snapshot(repo)
        assert [key for key in before if before[key] != after[key]] == [
            "testing/conversations/greet.yaml"
        ]
        fixture.write_text(fixture.read_text() + "# changed outside Studio\n")
        with pytest.raises(ValueError, match="changed"):
            w.save(saved["revision"], None, draft)
        with pytest.raises(ValueError, match="changed"):
            w._plan("greet", "team", saved["revision"])
        assert w.project()["revision"] != saved["revision"]
        fixture.unlink()
        with pytest.raises(ValueError, match="Unknown fixture"):
            w.project()
    finally:
        w.resources.close()


@pytest.mark.parametrize(
    "unsafe",
    [
        "../secrets",
        "/etc/passwd",
        "C:/tools",
        "a\\b",
        ".git/config",
        "x/../../other",
        ".env.dev",
        "private.key",
        ".agent-studio/",
        "",
    ],
)
def test_private_paths_and_authority_are_rejected(repo, unsafe):
    mapping = {
        "version": 1,
        "name": "Tests",
        "providers": {
            "demo": {"type": "custom", "environments": {"dev": {"paths": {"tools": unsafe}}}}
        },
    }
    with pytest.raises(ValueError):
        config(dump(mapping))
    with pytest.raises(ValueError, match="Invalid"):
        config("version: 1\nname: Demo\nrun: curl\n")
    with pytest.raises(ValueError, match="duplicate"):
        config("version: 1\nname: A\nname: B\n")


def test_reject_escape_ambiguous_mappings_and_hardlinks(repo):
    path = put(repo, CONFIG, "version: 1\nname: Help\nstudio: {paths: {scenarios: tests/}}\n")
    outside = put(repo.parent, "external/test.yaml", "private")
    linked = repo / "studio/tests"
    linked.parent.mkdir()
    linked.symlink_to(outside.parent)
    with pytest.raises(ValueError, match="unlinked|linked"):
        definitions.inspect_checkout(repo)
    linked.unlink()
    linked.mkdir()
    os.link(outside, linked / "test.yaml")
    with pytest.raises(ValueError, match="linked"):
        definitions.inspect_checkout(repo)
    (linked / "test.yaml").unlink()
    checkouts.git(linked, "init", "-q", "--template=")
    with pytest.raises(ValueError, match="nested"):
        definitions.inspect_checkout(repo)
    path.write_text(
        "version: 1\nname: Help\nproviders:\n  bot:\n    type: vapi\n    environments:\n      dev:\n        paths:\n          tools: [x/, x/*.yml]\n"
    )
    put(repo, "x/one.yml", "{}")
    with pytest.raises(ValueError, match="Overlapping"):
        definitions.inspect_checkout(repo)
    path.write_text(path.read_text().replace("x/*.yml", "y/"))
    put(repo, "y/one.yaml", "{}")
    with pytest.raises(ValueError, match="Ambiguous"):
        definitions.inspect_checkout(repo)


@pytest.mark.parametrize(
    ("first", "second"),
    [("café.yaml", "cafe\u0301.yaml"), ("α\u0345\u0300.yaml", "α\u0300\u0345.yaml")],
)
def test_equivalent_unicode_paths_cannot_have_two_owners(repo, first, second):
    put(
        repo,
        first,
        "id: one\nname: Demo\ntarget: demo\nturns: [hello]\n"
        "checks: [{name: greeting, kind: contains, expect: hi}]\n",
    )
    if not (repo / second).exists():
        put(repo, second, "id: two\n")
    put(
        repo,
        CONFIG,
        f"""version: 1
name: Desk
providers:
  phone:
    type: custom
    environments:
      dev:
        paths: {{evals: {second}}}
studio:
  root: .
  paths: {{scenarios: {first}}}
""",
    )
    with pytest.raises(ValueError, match="Overlapping"):
        definitions.inspect_checkout(repo)


def test_delete_rollback_preserves_file_mode(repo):
    original = put(repo, SINGLE, "project: Demo\n")
    original.chmod(0o755)
    put(repo, CONFIG, "outside edit")
    tree = Tree(repo, checkouts.identity_of(repo))
    changes = {SINGLE: (original.read_text(), None), CONFIG: ("before", "after")}
    with pytest.raises(ValueError, match="changed"), tree.edit(changes):
        pytest.fail("Stale file should block the edit")
    assert original.read_text() == "project: Demo\n"
    assert original.stat().st_mode & 0o777 == 0o755
    assert (repo / CONFIG).read_text() == "outside edit"


def test_reviewed_conversion_preserves_history_and_order(repo, monkeypatch):
    init(repo, examples=True)
    w = Workspace(repo)
    initial = w.project()
    directory = w.directory
    w.resources.close()
    before = snapshot(repo)
    preview = definitions.split_checkout(repo)
    assert not preview["applied"] and snapshot(repo) == before
    assert (
        "studio/scenarios/reschedule.yaml" in preview["diff"]
        and "--- studio.yaml" in preview["diff"]
    )
    (repo / SINGLE).write_text(initial["source"] + "# editing\n")
    with pytest.raises(ValueError, match="changed"):
        definitions.split_checkout(repo, preview["revision"])
    revision = definitions.split_checkout(repo)["revision"]
    before = snapshot(repo)
    replace = Tree.replace

    def fail(self, path, old, new):
        if path == CONFIG and new:
            raise OSError("out of space")
        return replace(self, path, old, new)

    with monkeypatch.context() as patch:
        patch.setattr(Tree, "replace", fail)
        with pytest.raises(OSError, match="out of space"):
            definitions.split_checkout(repo, revision)
    assert snapshot(repo) == before
    assert definitions.split_checkout(repo, revision)["applied"]
    assert not (repo / SINGLE).exists()
    w = Workspace(repo)
    try:
        project = w.project()
        assert project["definition"] == initial["definition"] and w.directory == directory
        assert project["revision"] != initial["revision"]
        with pytest.raises(ValueError, match="changed"):
            w.save(initial["revision"], initial["source"], None)
    finally:
        w.resources.close()


async def test_flattened_revision_matches_across_clients_and_launch(repo, monkeypatch):
    init(repo, examples=True, split=True)
    with TestClient(create_app(repo), base_url="http://127.0.0.1") as api:

        def get(method, path):
            return api.request(method, "/api/" + path).raise_for_status().json()

        monkeypatch.setattr(cli, "call", get)
        initial = cli.project()
        assert (
            initial["revision"]
            == cli.resources()["revision"]
            == digest(definitions.read_checkout(repo))
        )
        async with Client(cli.mcp_server()) as mcp:
            for tool in ("project", "resources"):
                result = await mcp.call_tool(tool, {})
                assert json.loads(result.content[0].text)["revision"] == initial["revision"]
        assert not (repo / SINGLE).exists()
        current = {"revision": initial["revision"], "definition": deepcopy(initial["definition"])}
        updated = current["definition"]
        updated["project"] = "Revised"
        updated["scenarios"].reverse()
        updated["fixtures"] = {"new": ["Hello"]}
        updated["suites"]["more"] = ["confirm"]
        preview = api.post("/api/project/preview", json=current).raise_for_status().json()
        assert "studio/fixtures/new.yaml" in preview["diff"]
        response = api.put("/api/project", json=current).raise_for_status().json()
        assert response["definition"] == updated
        assert (
            api.post(
                "/api/runs", json={"selection": "confirm", "revision": initial["revision"]}
            ).status_code
            == 422
        )
        launch = (
            api.post("/api/runs", json={"selection": "confirm", "revision": response["revision"]})
            .raise_for_status()
            .json()
        )
        assert api.get("/api/runs/" + launch["ids"][0]).json()["revision"] == response["revision"]
        updated["fixtures"].clear()
        current["revision"] = response["revision"]
        api.put("/api/project", json=current).raise_for_status()
        assert not (repo / "studio/fixtures/new.yaml").exists()


async def test_documented_example_keeps_provider_files_out_of_runs(repo):
    from shutil import copytree

    copytree("examples/workspace", repo, dirs_exist_ok=True)
    catalog = definitions.inspect_checkout(repo)
    (entry,) = catalog["resources"]
    assert entry["path"] == "services/phone/prompts/desk.md"
    assert entry["kind"] == "assistants" and entry["id"] == "desk"
    w = Workspace(repo)
    try:
        (run,) = w.launch("repair", "", None, False, None, revision=catalog["revision"])
        await w.jobs[run]
        assert w.get(run)["verdict"] == "pass"
        (repo / entry["path"]).write_text("Changed externally")
        updated = w.resources_catalog()
        assert updated["mapping_revision"] != catalog["mapping_revision"]
        assert updated["revision"] == catalog["revision"]
    finally:
        await w.stop()


def test_moving_mapped_directory_during_read_cannot_redirect_save(repo, monkeypatch):
    from shutil import copytree

    path = put(repo, "nested/item.yaml", "initial")
    moved = repo.parent / "moved"
    tree = Tree(repo, checkouts.identity_of(repo))
    read = tree.read

    def swap(*args, **kwargs):
        path.parent.rename(moved)
        copytree(moved, path.parent)
        return read(*args, **kwargs)

    monkeypatch.setattr(tree, "read", swap)
    with pytest.raises(ValueError, match="changed"):
        tree.replace(path.relative_to(repo), "initial", "changed")
    assert path.read_text() == (moved / path.name).read_text() == "initial"


@pytest.mark.parametrize("selector", ["studio/scenarios/", "STUDIO/scenarios/", "*.yaml"])
def test_preview_rejects_conversion_over_provider_paths(repo, selector):
    init(repo, examples=True)
    put(repo, "also.yaml", "name: Provider eval")
    put(
        repo,
        CONFIG,
        """version: 1
name: Desk
studio: {file: studio.yaml}
providers:
  phone:
    type: vapi
    environments:
      dev:
        paths: {evals: studio/scenarios/}
""",
    )
    path = repo / CONFIG
    path.write_text(path.read_text().replace("studio/scenarios/", f"'{selector}'"))
    before = snapshot(repo)
    with pytest.raises(ValueError, match="Overlapping"):
        definitions.split_checkout(repo)
    assert snapshot(repo) == before


def test_mock_json_change_keeps_boolean_and_integer_distinct(repo):
    init(repo, examples=True, split=True)
    w = Workspace(repo)
    try:
        current = w.project()
        for value in (True, 1, False, 0):
            draft = current["definition"]
            draft["scenarios"][0]["mocks"] = {"lookup": {"value": value}}
            preview = w.preview(current["revision"], None, draft)
            assert preview["files"] == ["studio/scenarios/reschedule.yaml"]
            current = w.save(current["revision"], preview["source"], None)
            assert current["source"] == preview["source"]
            result = current["definition"]["scenarios"][0]["mocks"]["lookup"]["value"]
            assert result == value and type(result) is type(value)
    finally:
        w.resources.close()


def test_changed_single_file_mapping_cannot_overwrite_provider_resource(repo):
    init(repo, examples=True)
    w = Workspace(repo)
    try:
        project = w.project()
        path = put(
            repo,
            CONFIG,
            """version: 1
name: Desk
studio: {file: studio.yaml}
providers:
  phone:
    type: vapi
    environments:
      dev:
        paths: {evals: studio.yaml}
""",
        )
        draft = project["definition"]
        draft["project"] = "Changed"
        with pytest.raises(ValueError, match="Overlapping"):
            w.save(project["revision"], None, draft)
        assert (repo / SINGLE).read_text() == project["source"]
        path.write_text(path.read_text().replace("evals: studio.yaml", "evals: [one/, two/]"))
        assert not w.resources_catalog()["resources"]
        assert w.save(project["revision"], None, draft)["definition"] == draft
    finally:
        w.resources.close()


def test_inspection_does_not_echo_invalid_values(repo, monkeypatch, capsys):
    put(repo, CONFIG, "version: 1\nname: Test\n")
    put(repo, "studio/scenarios/invalid.yml", "id: one\nunknown_key: private-marker")
    monkeypatch.setattr("sys.argv", ["ags", "workspace", "inspect", str(repo)])
    assert cli.ags() == 2
    output = capsys.readouterr()
    assert not output.out and "private-marker" not in output.err
    assert "scenarios.0" in output.err and "Traceback" not in output.err


def test_dropping_all_scenarios_cannot_erase_dual_owned_files(repo):
    init(repo, examples=True, split=True)
    put(
        repo,
        CONFIG,
        """version: 1
name: Help
providers:
  support:
    type: vapi
    environments:
      dev:
        paths: {evals: studio/scenarios/}
""",
    )
    w = Workspace(repo)
    try:
        before = snapshot(repo)
        current = w.project()
        empty = {"version": 1, "project": "Help", "scenarios": []}
        for action in (w.preview, w.save):
            with pytest.raises(ValueError, match="Overlapping"):
                action(current["revision"], None, empty)
        assert snapshot(repo) == before
    finally:
        w.resources.close()

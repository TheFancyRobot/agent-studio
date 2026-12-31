import asyncio
import json
import re
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import yaml
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, SecretStr, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    checkouts,
    git_actions,
    git_remote,
    provider_files,
    transcription,
    workspace_add,
    workspace_git,
    workspace_sessions,
)
from .cases import (
    CaseRevision,
    Curation,
    CurationCommit,
    DatasetCommit,
    DatasetImport,
    PlanSelection,
    PlanStart,
)
from .integrations import Integration, IntegrationConnection, IntegrationRef
from .model_catalog import list_models
from .plugins import discover
from .providers import KEY_ROLE, Account, AccountRef, RealtimeLookup
from .realtime import INSTRUCTION_BYTES
from .schema import Name, Schema, Text
from .storage import set_keychain_prompt
from .traces import TRACE_LIMIT, TraceId, read_trace
from .verification import Incomplete
from .workspace import LaunchRejected, Workspace


class ProjectRevision(Schema):
    revision: str


class Write(ProjectRevision):
    source: str | None = None
    definition: dict | None = None


class Rejudge(Schema):
    revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RejudgeLaunch(Schema):
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    baseline: str = Field(default="", pattern="^([a-f0-9]{32})?$")


class Launch(Schema):
    integration_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    required_policy: Incomplete | None = None
    revision: str | None = Field(default=None, max_length=128)
    selection: Name
    change: str = Field(default="", max_length=200)
    commit: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{40}([a-fA-F0-9]{24})?$")
    edits: Literal["clean", "modified"] | None = None
    deployment: Name | None = None
    target: Name | None = None
    tts: Name | None = None
    stt: Name | None = None
    manual: bool = False
    record: bool = Field(default=False, strict=True)
    key: Name | None = None


Reference = Literal["pass", "fail", "inconclusive", "unset"]


class FailureDraft(Schema):
    grade: int = Field(ge=1)
    attempt: int = Field(ge=1)
    include_caller: bool = False


class ManualGrade(Schema):
    grade: int = Field(ge=1)
    attempt: int = Field(ge=1)
    check: Text
    outcome: Literal["pass", "fail", "inconclusive"]
    reason: Text
    event: int = Field(default=0, ge=0)


class Publish(Schema):
    token: str = Field(pattern=r"^[0-9a-f]{32}$")


class Triage(Schema):
    revision: int = Field(ge=0)
    grade: int = Field(ge=0)
    disposition: Literal["investigating", "confirmed", "expected", "resolved"]
    owner: str = Field(default="", max_length=80)
    note: Text


class ChangeReview(Schema):
    change: str = Field(min_length=1, max_length=200)
    revision: int = Field(ge=0, le=2**53 - 2)
    decision: Literal["pass", "needs_work", "inconclusive", "cleared"]
    note: str = Field(default="", max_length=2000)
    reviewer: str = Field(default="", max_length=80)
    run_ids: list[Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]] = Field(
        default_factory=list, max_length=10
    )


class Calibration(Schema):
    grade: int = Field(ge=1)
    attempt: int = Field(ge=1)
    check: Text
    expected: Reference
    previous: Reference = "unset"


class ToggleSetting(Schema):
    enabled: bool


class TranscriptionSetup(Schema):
    integration_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    port: int = Field(ge=1, le=65535)
    action: Literal["install", "start"]
    approved: bool


class KeyRef(Schema):
    role: str = Field(pattern=KEY_ROLE)
    provider: str = Field(min_length=1, max_length=128)
    revision: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")


class InferenceKey(KeyRef):
    key: SecretStr


class AudioTurn(Schema):
    turn: int = Field(ge=1, le=50)
    pcm: str = Field(min_length=4, max_length=1_280_000)
    window: str = Field(default="waiting", pattern=r"^(waiting|[0-9a-f]{32})$")


class Turn(Schema):
    text: Text | None


def create_app(
    root: Path,
    *,
    created_key=None,
    port=None,
    expected_id=None,
    remote_name=None,
    browser=None,
    worker=None,
):
    remote = git_remote.bind(root.resolve(), remote_name)
    w = Workspace(root, created_key=created_key, expected_id=expected_id, browser=browser)
    sessions = worker or workspace_sessions.Sessions(
        {
            "id": w.directory.parent.name if w.registered else "",
            "name": w.checkout_name or "Local workspace",
            "port": port,
        }
    )
    writes = 0

    checkout_lock = asyncio.Lock()

    async def checkout_access():
        async with checkout_lock:
            yield

    checkout_writers = [Depends(checkout_access, scope="function")]

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as services:
            if worker is None:
                services.push_async_callback(sessions.stop)
            try:
                w.recover()
                await w.recheck_settings(services)
                if w.registered and port:
                    stack = w.resources
                    if worker is not None:
                        stack = stack.enter_context(worker.advertisement)
                    stack.enter_context(checkouts.advertise(w.directory.parent, port))
                yield {"services": services}
            finally:
                await w.stop()

    app = FastAPI(title="Agent Studio", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def local(request: Request, call_next):
        nonlocal writes
        origin = request.headers.get("origin")
        if (origin and origin != "http://" + request.headers["host"]) or request.headers.get(
            "sec-fetch-site"
        ) == "cross-site":
            return JSONResponse({"detail": "Local requests only"}, 403)
        if (
            request.method != "GET"
            and request.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            return JSONResponse({"detail": "Expected JSON"}, 415)
        writing = worker is not None and request.method != "GET"
        if worker is not None and worker.should_exit:
            return JSONResponse({"detail": "Workspace is closing."}, 409)
        writes += writing
        try:
            res = await call_next(request)
        finally:
            writes -= writing
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Cache-Control"] = "no-store"
        return res

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # CLI and MCP may log these responses. Never echo submitted values.
        errors = [{k: e[k] for k in ("loc", "msg", "type")} for e in exc.errors()]
        return JSONResponse({"detail": errors}, 422)

    @app.exception_handler(yaml.YAMLError)
    @app.exception_handler(ValueError)
    @app.exception_handler(RecursionError)
    @app.exception_handler(TypeError)
    async def invalid(request, exc):
        if isinstance(exc, LaunchRejected):
            return JSONResponse({"detail": str(exc), "reason": exc.reason}, 422)
        if isinstance(exc, ValidationError):
            msg = " | ".join(
                ".".join(map(str, e["loc"])) + " " + e["msg"] for e in exc.errors()[:4]
            )
        elif type(exc) is ValueError:
            msg = str(exc)
        else:
            msg = "Invalid YAML or unsupported value"
            if mark := getattr(exc, "problem_mark", None):
                msg += f" at line {mark.line + 1}"
        if (
            request.url.path in ("/api/project", "/api/project/preview")
            and type(exc) is not ValueError
        ):
            return JSONResponse({"detail": msg, "reason": "invalid_project"}, 422)
        return JSONResponse({"detail": msg}, 422)

    @app.get("/api/plugins")
    def plugins():
        return discover()

    @app.get("/api/workspaces")
    def workspaces(browser: bool = False):
        rows = checkouts.picker(w.directory.parent if w.registered else None)
        if worker is not None:
            if not worker.home["id"]:
                rows.insert(0, {**worker.home, "current": False})
            for row in rows:
                if row["current"]:
                    row["can_close"] = True
        elif not w.registered and (w.checkout_name or browser):
            rows.insert(
                0,
                {
                    "name": w.checkout_name or "Local workspace",
                    "id": "",
                    "current": True,
                    "port": None,
                },
            )
        return rows

    def require_browser(request: Request):
        if (
            request.headers.get("x-studio-client") != "web"
            or request.headers.get("origin") != "http://" + request.headers["host"]
        ):
            raise HTTPException(403, "Use the local Studio workspace menu.")

    @app.post("/api/workspaces/open", dependencies=[Depends(require_browser)])
    async def open_workspace(request: Request):
        data = await limited_body(request, 128 * 1024, "Workspace request too large")
        try:
            selection = workspace_sessions.Open.model_validate_json(data)
        except ValidationError:
            raise ValueError("Check your workspace and passphrase fields.") from None
        finally:
            data.clear()
        result = await sessions.open(selection.message())
        if "error" in result:
            raise ValueError(result["error"])
        return result

    @app.post("/api/workspaces/close", dependencies=[Depends(require_browser)])
    async def close_workspace(body: workspace_sessions.Selection):
        if not worker or body.id != w.directory.parent.name:
            raise ValueError("Choose the current browser-opened workspace.")
        if writes > 1 or w.jobs or w.publishing or w.preparing_speech or w.transcription_pending:
            raise HTTPException(
                409, "Finish active runs and changes before closing this workspace."
            )
        worker.request_close()
        return {"port": worker.home["port"]}

    @app.post("/api/workspaces")
    def add_workspace(body: workspace_add.Local):
        return workspace_add.add(body)

    @app.get("/api/workspaces/clone-directory")
    def clone_directory():
        return workspace_add.settings()

    @app.put("/api/workspaces/clone-directory")
    def save_directory(body: workspace_add.Directory):
        return workspace_add.settings(body)

    @app.post("/api/workspaces/clone")
    def clone_workspace(body: workspace_add.Remote):
        return workspace_add.clone(body)

    @app.get("/api/git")
    def git_status():
        return {**workspace_git.status(w), "remote": remote}

    @app.post("/api/git/fetch", dependencies=checkout_writers)
    def fetch_branch(body: git_remote.Fetch):
        return git_remote.exchange(w, remote, body)

    @app.post("/api/git/transfer", dependencies=checkout_writers)
    def transfer_branch(body: git_remote.Transfer):
        return git_remote.exchange(w, remote, body)

    @app.get("/api/git/diff")
    def git_diff(path: str, revision: str):
        return workspace_git.review(w, path, revision)

    @app.post("/api/git/index", dependencies=checkout_writers)
    def index_file(body: git_actions.FileAction):
        return git_actions.stage(w, body)

    @app.post("/api/git/commit/preview")
    def review_commit(body: git_actions.Commit):
        return git_actions.commit(w, body)

    @app.post("/api/git/commit", dependencies=checkout_writers)
    def create_commit(body: git_actions.CreateCommit):
        return git_actions.commit(w, body)

    @app.get("/api/git/branches")
    def local_branches():
        return git_actions.branches(w)

    @app.post("/api/git/branches", dependencies=checkout_writers)
    def switch_branch(body: git_actions.Branch):
        return git_actions.switch(w, body)

    @app.get("/api/resources")
    async def resources():
        return w.resources_catalog()

    @app.get("/api/resources/source")
    async def resource_source(path: str, edit_revision: str):
        return provider_files.read(w, path, edit_revision)

    @app.post("/api/resources/preview")
    async def preview_resource(body: provider_files.Edit):
        return provider_files.edit(w, body)

    @app.put("/api/resources", dependencies=checkout_writers)
    async def save_resource(body: provider_files.Save):
        return provider_files.edit(w, body)

    @app.get("/api/project")
    async def project(settings: bool = False):
        if settings or w.transcription_issues is None:
            await w.recheck_settings()
        return w.project()

    @app.post("/api/project/preview")
    async def preview(body: Write):
        return w.preview(**body.model_dump())

    @app.post("/api/project/examples", dependencies=checkout_writers)
    async def examples(body: ProjectRevision):
        return w.add_examples(body.revision)

    @app.put("/api/project", dependencies=checkout_writers)
    async def save(body: Write):
        return w.save(**body.model_dump())

    @app.get("/api/datasets")
    async def datasets():
        return w.datasets.list()

    @app.get("/api/datasets/{name}")
    async def dataset(name: Name, revision: CaseRevision | Literal[""] = ""):
        return w.datasets.get(name, revision)

    @app.post("/api/datasets/{name}/preview")
    async def dataset_preview(name: Name, body: DatasetImport):
        return w.datasets.preview(name, body)

    @app.put("/api/datasets/{name}")
    async def dataset_commit(name: Name, body: DatasetCommit):
        return w.datasets.commit(name, body)

    @app.post("/api/datasets/{name}/curation/preview")
    async def curation_preview(name: Name, body: Curation):
        return w.datasets.curate_preview(name, body, w.valid_case_source)[0]

    @app.post("/api/datasets/{name}/curation")
    async def curation_commit(name: Name, body: CurationCommit):
        return w.datasets.curate_commit(name, body, w.valid_case_source)

    @app.get("/api/datasets/{name}/sources")
    async def case_sources(name: Name, revision: CaseRevision, traces: bool = False):
        return w.datasets.sources(name, revision, traces=traces)

    async def limited_body(request, limit, detail):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                raise HTTPException(413, detail)
            data.extend(chunk)
        return data

    async def account_body(request, model, *, stores_credentials=False):
        # FastAPI's default validation responses can echo a rejected key or request.
        if (
            (stores_credentials or model in (Account, InferenceKey, Integration))
            and not w.encrypted
            and request.headers.get("x-studio-storage") != "plaintext"
        ):
            raise ValueError(
                "Encrypt this workspace or explicitly allow plaintext storage in Settings."
            )
        # JSON can escape each byte of the Realtime key and instructions as six bytes.
        limit = 8192
        if model in (Account, RealtimeLookup):
            limit += 6 * (4096 + (INSTRUCTION_BYTES if model is Account else 0))
        data = await limited_body(request, limit, "Account data too large")
        try:
            body = model.model_validate_json(data)
        except ValidationError:
            if len(data) > 8192:
                raise HTTPException(413, "Account data too large") from None
            if model in (Integration, IntegrationConnection, IntegrationRef):
                raise ValueError("Check the integration, model, voice and key.") from None
            if model in (KeyRef, InferenceKey):
                raise ValueError("Check the role, provider, revision and private key.") from None
            raise ValueError("Check the provider, profile name and account details.") from None
        if model is Account and body.provider != "openai-realtime" and len(data) > 8192:
            raise HTTPException(413, "Account data too large")
        return body

    @app.post("/api/settings/keychain-prompt")
    async def keychain_prompt(body: ToggleSetting):
        return set_keychain_prompt(w.directory, body.enabled)

    @app.post("/api/settings/plaintext")
    async def plaintext(body: ToggleSetting):
        return w.plaintext_consent(body.enabled)

    @app.post("/api/integrations")
    async def integration(request: Request):
        result = w.change_integration(await account_body(request, Integration))
        await w.prepare_speech()
        return result

    @app.post("/api/integrations/models")
    async def integration_models(request: Request):
        setting = await account_body(request, IntegrationConnection)
        return await list_models(w.integration_connection(setting))

    @app.post("/api/integrations/transcription")
    async def setup_transcription(request: Request, body: TranscriptionSetup):
        if (
            not body.approved
            or request.headers.get("x-studio-client") != "web"
            or request.headers.get("origin") != "http://" + request.headers["host"]
        ):
            raise HTTPException(403, "Approve local transcription setup in Settings first.")

        def current():
            return body.integration_revision == w.integration_revision()

        offer = {"port": body.port, "action": body.action}
        if w.transcription_pending is not None:
            raise HTTPException(409, "Transcription setup is already in progress.")
        if not current() or offer not in w.transcription_setup:
            raise HTTPException(409, "Transcription setup changed. Reopen Settings to review.")
        w.transcription_pending = body.port
        try:
            await transcription.setup(
                w.active, body.port, body.action, request.state.services, current
            )
        finally:
            w.transcription_pending = None
            await w.recheck_settings()
        return w.project()

    @app.post("/api/integrations/remove")
    async def remove_integration(request: Request):
        result = w.change_integration(await account_body(request, IntegrationRef))
        await w.prepare_speech()
        return result

    @app.post("/api/accounts/realtime-models")
    async def realtime_models(request: Request):
        return await w.realtime_models(await account_body(request, RealtimeLookup))

    @app.post("/api/accounts")
    async def save_account(request: Request):
        result = await w.save_account(await account_body(request, Account))
        await w.prepare_speech()
        return result

    @app.post("/api/accounts/remove")
    async def remove_account(request: Request):
        return w.remove_account(await account_body(request, AccountRef))

    @app.post("/api/accounts/refresh")
    async def refresh_account(request: Request):
        result = await w.refresh_account(
            await account_body(request, AccountRef, stores_credentials=True)
        )
        await w.prepare_speech()
        return result

    @app.post("/api/inference-keys")
    async def save_key(request: Request):
        return w.change_key(**(await account_body(request, InferenceKey)).model_dump())

    @app.post("/api/inference-keys/remove")
    async def remove_key(request: Request):
        return w.change_key(**(await account_body(request, KeyRef)).model_dump())

    @app.get("/api/release-trends")
    async def release_trends():
        return w.release_trends()

    async def trace_file(request):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > TRACE_LIMIT:
                raise HTTPException(413, "Trace files must be 64 KiB or smaller.")
            data.extend(chunk)
        try:
            return read_trace(data)
        except (ValueError, RecursionError):
            raise ValueError(
                "Expected a version 1 workspace trace with redacted event fields."
            ) from None

    @app.post("/api/trace-files/preview")
    async def preview_trace_file(request: Request):
        return w.trace_import(await trace_file(request))

    @app.put("/api/trace-files")
    async def import_trace_file(
        request: Request,
        revision: Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")],
    ):
        return w.trace_import(await trace_file(request), revision)

    @app.get("/api/trace-files/{id}")
    async def saved_trace_file(id: TraceId):
        return w.saved_trace(id)

    @app.get("/api/runs/{id}/trace-files/{attempt}")
    async def run_trace_file(id: str, attempt: int):
        return w.trace_report(id, attempt)

    @app.get("/api/changes")
    async def changes(offset: int = 0, search: str = ""):
        return w.changes(offset, search)

    @app.get("/api/runs")
    async def runs(
        offset: int = 0,
        change: str | None = None,
        metric: Literal["pass", "fail", "inconclusive", "error", "cancelled"] | None = None,
        search: Annotated[str, Query(max_length=200)] = "",
        inbox: bool = False,
    ):
        return w.history(offset, change, metric, search, inbox=inbox)

    def client_name(request):
        actor = request.headers.get("x-studio-client")
        return actor if actor in {"web", "cli", "mcp"} else "api"

    @app.get("/api/change-review")
    async def change_review(change: Annotated[str, Query(min_length=1, max_length=200)]):
        return w.change_review(change)

    @app.post("/api/change-review")
    async def save_change_review(body: ChangeReview, request: Request):
        return w.save_change_review(**body.model_dump(), actor=client_name(request))

    @app.post("/api/runs", dependencies=checkout_writers, status_code=202)
    async def launch(body: Launch, request: Request):
        return {"ids": w.launch(actor=client_name(request), **body.model_dump())}

    @app.post("/api/launch-plans/preview")
    async def launch_plan_preview(body: PlanSelection):
        return w.plan_preview(body)

    @app.post("/api/launch-plans", dependencies=checkout_writers, status_code=202)
    async def launch_plan_start(body: PlanStart, request: Request):
        return w.start_plan(body, client_name(request))

    @app.get("/api/launch-plans/{key}")
    async def launch_plan_status(key: Name):
        return w.plan_status(key)

    @app.post("/api/launch-plans/{key}/cancel")
    async def launch_plan_cancel(key: Name):
        return w.cancel_plan(key)

    @app.get("/api/launches/{key}")
    async def launch_status(key: Name):
        return {"ids": w.launch_ids(key)}

    @app.get("/api/runs/{id}/baselines")
    async def baselines(id: str):
        return w.baselines(id)

    @app.get("/api/runs/{id}/regressions")
    async def regressions(id: str, baseline: str = ""):
        return w.regression_report(id, baseline)

    @app.post("/api/runs/{id}/report-preview")
    async def preview_report(id: str):
        return await w.preview_report(id)

    @app.post("/api/runs/{id}/publish-report")
    async def publish_report(id: str, body: Publish):
        return await w.publish_report(id, body.token)

    @app.get("/api/runs/{id}/verification")
    async def verification(id: str):
        return w.verification(id)

    @app.get("/api/runs/{id}")
    async def show(id: str):
        return w.snapshot(id)

    readers = Counter()

    async def playback(id: str, attempt: int):
        path = w.recording(id, attempt)
        readers[id, attempt] += 1
        try:
            yield path
        finally:
            readers[id, attempt] -= 1
            if not readers[id, attempt]:
                del readers[id, attempt]

    @app.get("/api/runs/{id}/recordings/{attempt}")
    async def recording(request: Request, path: Annotated[Path, Depends(playback)]):
        if w.encrypted:
            rowid, size = w.db.execute(
                "SELECT rowid,length(audio) FROM recordings WHERE name=?", (path.name,)
            ).fetchone()
            headers = {
                "Cross-Origin-Resource-Policy": "same-origin",
                "Accept-Ranges": "bytes",
                "Content-Disposition": f'inline; filename="{path.name}"',
            }
            start, end, status = 0, size, 200
            # Browsers seek with single byte ranges. Serve the whole WAV for other units.
            match = re.fullmatch(
                r"bytes=([0-9]{0,19})-([0-9]{0,19})", request.headers.get("range", "")
            )
            if match and any(match.groups()):
                first, last = match.groups()
                start = int(first) if first else max(0, size - int(last))
                if first and last:
                    end = min(size, int(last) + 1)
                if start >= end:
                    return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
                headers["Content-Range"] = f"bytes {start}-{end - 1}/{size}"
                status = 206
            headers["Content-Length"] = str(end - start)

            async def chunks():
                for pos in range(start, end, 65536):
                    with w.db.open_blob("recordings", "audio", rowid, True) as audio:
                        audio.seek(pos)
                        chunk = audio.read(min(65536, end - pos))
                    yield chunk

            return StreamingResponse(chunks(), status, headers, media_type="audio/wav")
        return FileResponse(
            path,
            media_type="audio/wav",
            filename=path.name,
            content_disposition_type="inline",
            headers={"Cross-Origin-Resource-Policy": "same-origin"},
        )

    @app.post("/api/runs/{id}/recordings/{attempt}/delete")
    async def delete_recording(id: str, attempt: int):
        if readers[id, attempt]:
            raise ValueError("Recording in use. Retry when playback or download finishes.")
        w.recording(id, attempt, delete=True)
        return {"deleted": True}

    @app.get("/api/runs/{id}/events")
    async def events(id: str, request: Request):
        """Send full snapshots on change, including the latest state on reconnect."""
        w.get(id)

        async def stream():
            previous = None
            while not (worker and worker.should_exit) and not await request.is_disconnected():
                run = w.snapshot(id)
                if previous != run:
                    yield "data: " + json.dumps(run) + "\n\n"
                    previous = run
                if not run["busy"]:
                    break
                await asyncio.sleep(0.15)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post(
        "/api/runs/{id}/audio-turn",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": AudioTurn.model_json_schema()}},
            }
        },
    )
    async def audio_turn(id: str, request: Request):
        # Bound the upload before decoding and keep samples out of validation responses.
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > 1_281_024:
                return JSONResponse({"detail": "Audio exceeds 30 seconds"}, 413)
            data.extend(chunk)
        try:
            body = AudioTurn.model_validate_json(data)
        except ValidationError:
            raise ValueError("Expected a turn number and up to 30 seconds of base64 PCM") from None
        return await w.send_audio(id, body.turn, body.pcm, body.window)

    @app.post("/api/runs/{id}/turn")
    async def turn(id: str, body: Turn):
        return w.send(id, body.text)

    @app.post("/api/runs/{id}/attempts/{attempt}/refresh-call")
    async def refresh_call(id: str, attempt: int):
        return await w.refresh_call(id, attempt)

    @app.post("/api/runs/{id}/attempts/{attempt}/call-outputs")
    async def call_outputs(id: str, attempt: int):
        return await w.refresh_call(id, attempt, outputs_only=True)

    @app.post("/api/runs/{id}/cancel")
    async def cancel(id: str):
        w.cancel(id)
        return {"id": id}

    @app.get("/api/runs/{id}/launch-grades")
    async def launch_grades(id: str, baseline: str = ""):
        return w.launch_grades(id, baseline=baseline)

    @app.post("/api/runs/{id}/rejudge-launch", dependencies=checkout_writers, status_code=202)
    async def rejudge_launch(id: str, body: RejudgeLaunch):
        return w.launch_grades(id, body.revision, body.baseline)

    @app.post("/api/runs/{id}/rejudge", dependencies=checkout_writers, status_code=202)
    async def rejudge(id: str, body: Rejudge | None = None):
        return w.rejudge(id, body.revision if body else None)

    @app.post("/api/runs/{id}/failure-draft")
    async def failure_draft(id: str, body: FailureDraft):
        return w.failure_draft(id, **body.model_dump())

    @app.post("/api/runs/{id}/manual-grade")
    async def manual_grade(id: str, body: ManualGrade, request: Request):
        return w.manual_grade(id, actor=client_name(request), **body.model_dump())

    @app.post("/api/runs/{id}/triage")
    async def triage(id: str, body: Triage, request: Request):
        return w.triage(id, actor=client_name(request), **body.model_dump())

    @app.post("/api/runs/{id}/calibration")
    async def calibrate(id: str, body: Calibration):
        return w.calibrate(id, **body.model_dump())

    @app.post("/api/runs/{id}/pin")
    async def pin(id: str, grade: int = 0):
        return w.pin(id, grade)

    @app.get("/api/runs/{id}/compare")
    async def compare(id: str, baseline: str | None = None, grade: int = 0):
        return w.compare(id, baseline, grade)

    static = Path(__file__).with_name("static")
    if static.exists():
        app.mount("/", StaticFiles(directory=static, html=True))
    return app

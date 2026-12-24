"""One-process WebAuthn ceremonies and PostgreSQL-backed team sessions."""

import asyncio
import hashlib
import logging
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    options_to_json_dict,
    parse_authentication_credential_json,
    parse_client_data_json,
    parse_registration_credential_json,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    CredentialDeviceType,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from . import team_jobs, team_projects
from .team import connect, digest
from .team_client import validate_origin

logger = logging.getLogger(__name__)
RETENTION_INTERVAL = 60
RETENTION_TIMEOUT = 10
FLOW_LIMIT = 512
SESSION = "__Host-studio-team"
FLOW = "__Host-studio-flow"
COOKIE = {"secure": True, "httponly": True, "samesite": "strict"}
REQUIRED = UserVerificationRequirement.REQUIRED


def denied():
    return HTTPException(401, "Start again with a valid invitation or passkey.")


def session(request):
    return digest(request.cookies.get(SESSION, ""))


def session_context(request):
    # Bind open tabs to the current sign-in without exposing the cookie or database digest.
    return hashlib.sha256(session(request)).hexdigest()


def registration(code):
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
        raise denied()
    token = digest(code)
    with connect() as db:
        row = db.execute("SELECT * FROM studio.invited(%s)", (token,)).fetchone()
        if not row:
            raise denied()
        handle, name = row
        keys = db.execute("SELECT credential FROM studio.passkeys WHERE handle=%s", (handle,))
        return token, handle, name, [PublicKeyCredentialDescriptor(id=k) for (k,) in keys]


def finish(body, challenge, invitation, rp, origin, old_session):
    try:
        parse = (
            parse_registration_credential_json
            if invitation
            else parse_authentication_credential_json
        )
        credential = parse(body)
        data = parse_client_data_json(credential.response.client_data_json)
        if data.cross_origin:
            raise denied()
        params = {
            "credential": credential,
            "expected_origin": origin,
            "expected_rp_id": rp,
            "expected_challenge": challenge,
            "require_user_verification": True,
        }
        with connect() as db:
            if invitation:
                result = verify_registration_response(**params)
                if credential.raw_id != result.credential_id:
                    raise denied()
                (enrolled,) = db.execute(
                    "SELECT studio.enroll(%s,%s,%s,%s,%s,%s)",
                    (
                        *invitation,
                        result.credential_id,
                        result.credential_public_key,
                        result.credential_device_type == CredentialDeviceType.MULTI_DEVICE,
                        result.sign_count,
                    ),
                ).fetchone()
                if not enrolled:
                    raise denied()
                return None
            row = db.execute(
                "SELECT handle, public_key, counter, backup_eligible FROM studio.passkeys WHERE credential=%s",
                (credential.raw_id,),
            ).fetchone()
            if not row or credential.response.user_handle != row[0].bytes:
                raise denied()
            handle, key, count, eligible = row
            assertion = verify_authentication_response(
                **params, credential_public_key=key, credential_current_sign_count=count
            )
            if eligible != (assertion.credential_device_type == CredentialDeviceType.MULTI_DEVICE):
                raise denied()
            token = secrets.token_urlsafe(32)
            (started,) = db.execute(
                "SELECT studio.start_session(%s,%s,%s,%s,%s)",
                (handle, credential.raw_id, count, assertion.new_sign_count, digest(token)),
            ).fetchone()
            if not started:
                raise denied()
            # Match the principal, credential, session lock order used by disable/reset.
            db.execute("SELECT studio.sign_out(%s)", (old_session,))
        return token
    except psycopg.IntegrityError:
        raise denied() from None
    except psycopg.Error:
        raise
    except Exception:  # noqa: BLE001
        # Parsing and verification errors can contain credential bytes. Never echo them.
        raise denied() from None


async def prune_expired(jobs):
    actions = [("request", "SELECT studio.prune_expired_requests()")]
    if jobs:
        actions.append(("summary", "SELECT studio.prune_expired_summaries()"))
    for name, query in actions:
        try:
            # A server-side statement timeout alone cannot bound a lost connection.
            async with asyncio.timeout(RETENTION_TIMEOUT):
                db = await psycopg.AsyncConnection.connect(
                    service="agent-studio-team",
                    connect_timeout=5,
                    options="-c statement_timeout=5000",
                    autocommit=True,
                )
                try:
                    await db.execute(query)
                finally:
                    await db.close()
        except (psycopg.Error, TimeoutError):
            logger.warning("Team %s cleanup failed. Check database access and migrations.", name)


async def run_retention(jobs):
    while True:
        await prune_expired(jobs)
        await asyncio.sleep(RETENTION_INTERVAL)


def create_app(origin, project_keys=(), jobs=False, retention=False):
    keys = team_projects.runtime_keys(project_keys)
    if jobs and not keys:
        raise ValueError("Enable a project catalog before enabling the team queue.")
    url = validate_origin(origin)
    rp = url.hostname

    @asynccontextmanager
    async def lifespan(app):
        async with asyncio.TaskGroup() as tasks:
            task = tasks.create_task(run_retention(jobs)) if retention else None
            yield
            if task:
                task.cancel()

    app = FastAPI(openapi_url=None, lifespan=lifespan)
    static = Path(__file__).with_name("static")
    pending = {}

    @app.middleware("http")
    async def boundary(request, call_next):
        headers = request.headers
        origins = [] if request.url.path.startswith("/v1/jobs/") else [origin]
        if headers.getlist("host") != [url.netloc] or (
            request.method != "GET"
            and (
                headers.getlist("origin") != origins
                or headers.getlist("content-type") != ["application/json"]
            )
        ):
            return Response(status_code=403)
        if "x-studio-context" in headers and headers["x-studio-context"] != session_context(
            request
        ):
            return Response(status_code=401)
        response = await call_next(request)
        if response.status_code in (401, 413):
            stage = {"/begin": "begin", "/finish": "finish"}.get(request.scope["path"])
            if stage:
                logger.warning("Team sign-in rejected at %s.", stage)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(psycopg.Error)
    async def unavailable(request, exc):
        return JSONResponse({"detail": "Team database unavailable."}, status_code=503)

    @app.get("/")
    def home():
        return FileResponse(static / "team.html")

    def service_token(request):
        headers = request.headers
        authorization = headers.getlist("authorization")
        match = re.fullmatch(
            r"(?i:Bearer) +(ast_[0-9a-f]{32}_[0-9a-f]{64})",
            authorization[0] if len(authorization) == 1 else "",
        )
        if "cookie" in headers or "origin" in headers or not match:
            logger.warning("Team service credential headers rejected.")
            raise HTTPException(
                401, "Use a Studio service key.", headers={"WWW-Authenticate": "Bearer"}
            )
        return digest(match.group(1))

    def read_catalog(token, service, scope):
        result = team_projects.catalog(keys, token, service, scope)
        if result is None:
            raise HTTPException(404, "Project unavailable.")
        return result

    @app.get("/v1/catalog/{org}/{project}/{environment}")
    def service_catalog(request: Request, org: str, project: str, environment: str):
        return read_catalog(service_token(request), True, (org, project, environment))

    @app.post("/catalog/{org}/{project}/{environment}")
    def user_catalog(request: Request, org: str, project: str, environment: str):
        if "authorization" in request.headers or SESSION not in request.cookies:
            raise denied()
        return read_catalog(session(request), False, (org, project, environment))

    @app.get("/v1/access/{org}/{project}/{environment}/{permission}")
    def service_access(request: Request, org: str, project: str, environment: str, permission: str):
        fingerprint = service_token(request)
        with connect() as db:
            return db.execute(
                "SELECT studio.check_access(%s,%s,%s,%s,%s)",
                (fingerprint, org, project, environment, permission),
            ).fetchone()[0]

    @app.post("/session")
    def current(request: Request):
        with connect() as db:
            rows = db.execute(
                "SELECT * FROM studio.visible_scopes(%s)", (session(request),)
            ).fetchall()
        if not rows:
            return None
        org, label, *_ = rows[0]
        return {
            "org": org,
            "label": label,
            "context": session_context(request),
            "catalog": org in keys,
            "jobs": jobs and org in keys,
            "scopes": [(p, e) for _, _, p, e in rows if p],
        }

    @app.post("/sign-out")
    async def logout(request: Request, response: Response):
        def revoke():
            with connect() as db:
                db.execute("SELECT studio.sign_out(%s)", (session(request),))

        await run_in_threadpool(revoke)
        pending.pop(request.cookies.get(FLOW), None)
        response.delete_cookie(SESSION, **COOKIE)
        response.delete_cookie(FLOW, **COOKIE)
        return True

    async def payload(request):
        length = request.headers.get("content-length", "")
        if not re.fullmatch("[0-9]{1,5}", length) or int(length) > 65536:
            raise HTTPException(413)
        try:
            value = await request.json()
        except (ValueError, RecursionError):
            raise denied() from None
        if not isinstance(value, dict):
            raise denied()
        return value

    if jobs:

        @app.post("/v1/jobs/{org}/{project}/{environment}/{action}")
        @app.post("/jobs/{org}/{project}/{environment}/{action}")
        @app.post("/v1/jobs/{org}/{project}/{environment}/{job}/{action}")
        @app.post("/jobs/{org}/{project}/{environment}/{job}/{action}")
        async def job_request(
            request: Request,
            org: str,
            project: str,
            environment: str,
            action: str,
            job: str | None = None,
        ):
            if request.query_params:
                raise HTTPException(400)
            service = request.url.path.startswith("/v1/")
            if service:
                token = service_token(request)
            elif "authorization" in request.headers or SESSION not in request.cookies:
                raise denied()
            else:
                token = session(request)
            body = await payload(request)
            try:
                result = await run_in_threadpool(
                    team_jobs.request,
                    keys,
                    token,
                    service,
                    (org, project, environment),
                    UUID(job) if job is not None else None,
                    action,
                    body,
                )
            except ValueError:
                result = None
            if result is None:
                raise HTTPException(404, "Job unavailable.")
            return result

    @app.post("/begin")
    async def begin(request: Request, response: Response):
        body = await payload(request)
        invitation = None
        if "code" in body:
            token, handle, name, keys = await run_in_threadpool(registration, body["code"])
            invitation = token, handle
            options = generate_registration_options(
                rp_id=rp,
                rp_name="Agent Studio",
                user_id=handle.bytes,
                user_name=name,
                exclude_credentials=keys,
                timeout=120000,
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.REQUIRED, user_verification=REQUIRED
                ),
            )
        else:
            options = generate_authentication_options(
                rp_id=rp, user_verification=REQUIRED, timeout=120000
            )
        now = time.monotonic()
        for key, (expires, *_) in list(pending.items()):
            if expires <= now:
                del pending[key]
        pending.pop(request.cookies.get(FLOW), None)
        # Anonymous sign-in traffic cannot evict a verified invitation.
        same_kind = [
            key for key, (_, _, invite) in pending.items() if bool(invite) == bool(invitation)
        ]
        if len(same_kind) >= FLOW_LIMIT:
            del pending[same_kind[0]]
        flow = secrets.token_urlsafe(32)
        pending[flow] = (now + 120, options.challenge, invitation)
        response.set_cookie(FLOW, flow, max_age=120, **COOKIE)
        return options_to_json_dict(options)

    @app.post("/finish")
    async def complete(request: Request, response: Response):
        body = await payload(request)
        flow = pending.pop(request.cookies.get(FLOW), None)
        if not flow or flow[0] <= time.monotonic():
            raise denied()
        token = await run_in_threadpool(
            finish, body, flow[1], flow[2], rp, origin, session(request)
        )
        response.delete_cookie(FLOW, **COOKIE)
        if token:
            response.set_cookie(SESSION, token, max_age=28800, **COOKIE)
        return True

    app.mount("/assets", StaticFiles(directory=static / "assets", check_dir=False))
    return app

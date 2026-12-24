"""Scoped team client. The operator fixes the origin, key file and trust root at startup."""

import re
import ssl
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from .team import JOB_ACTIONS
from .team_jobs import Cancellation, Queue, Receipt, SharedTrace, Submission
from .team_keys import _token
from .team_projects import Catalog


def validate_origin(origin):
    url = urlsplit(origin)
    rp = url.hostname
    if (
        not rp
        or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*", rp)
        or origin != f"https://{rp}" + (f":{url.port}" if url.port and url.port != 443 else "")
    ):
        raise ValueError("Use a canonical HTTPS origin with no path or trailing slash.")
    return url


def _request(
    origin,
    file,
    ca,
    organization,
    project,
    environment,
    permission=None,
    *,
    job=None,
    action=None,
    body=None,
):
    validate_origin(origin)
    for value in (organization, project, environment):
        if not re.fullmatch("[a-z][a-z0-9_-]{0,62}", value):
            raise ValueError("Invalid team scope.")
    scope = f"{organization}/{project}/{environment}"
    route = f"access/{scope}/{permission}" if permission else f"catalog/{scope}"
    try:
        options = {
            "headers": {"Authorization": "Bearer " + _token(file).decode("ascii")},
            "trust_env": False,
            "verify": ssl.create_default_context(cafile=ca),
            "follow_redirects": False,
            "timeout": 10,
        }
        if action == "recent":
            response = httpx.post(f"{origin}/v1/jobs/{scope}/recent", json={}, **options)
        elif job is not None:
            response = httpx.post(
                f"{origin}/v1/jobs/{scope}/{job.hex}/{action}", json=body, **options
            )
        else:
            response = httpx.get(f"{origin}/v1/{route}", **options)
        media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if response.status_code == 200 and media_type == "application/json":
            if action == "recent":
                return Queue.model_validate_json(response.content)
            if job is not None:
                model = {"cancel": Cancellation, "trace": SharedTrace}.get(action, Receipt)
                receipt = model.model_validate_json(response.content)
                if receipt.id != job.hex:
                    raise ValueError("Wrong job")
                return receipt
            if permission is None:
                return Catalog.model_validate_json(response.content)
            value = response.content.strip(b" \r\n\t")
            if value in (b"true", b"false"):
                return value == b"true"
    except (OSError, ValueError, httpx.HTTPError):
        pass
    if action is not None:
        raise ValueError("Job unavailable. Check access, version and status with the same job ID.")
    if permission is None:
        raise ValueError("Project unavailable. Verify access, publication and team configuration.")
    raise ValueError("Team check unavailable. Verify the origin, TLS certificate and key file.")


def check(origin, file, ca, organization, project, environment, permission):
    if not isinstance(permission, str) or not re.fullmatch("[a-z][a-z.]{0,62}", permission):
        raise ValueError("Invalid permission.")
    return _request(origin, file, ca, organization, project, environment, permission)


def catalog(origin, file, ca, organization, project, environment):
    return _request(origin, file, ca, organization, project, environment)


def job_request(origin, file, ca, organization, project, environment, action, job=None, **data):
    if action not in JOB_ACTIONS:
        raise ValueError("Unknown job operation.")
    if action == "submit":
        try:
            data = Submission.model_validate(data).model_dump()
        except ValueError:
            raise ValueError("Use the published selection, version and revision.") from None
    return _request(
        origin, file, ca, organization, project, environment, job=job, action=action, body=data
    )


def mcp_server(origin, file, ca):
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    read = ToolAnnotations(read_only_hint=True, destructive_hint=False)
    adds = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True)
    removes = ToolAnnotations(read_only_hint=False, destructive_hint=True)
    validate_origin(origin)
    server = MCPServer("Agent Studio team")

    @server.tool(annotations=read)
    def check_access(organization: str, project: str, environment: str, permission: str) -> bool:
        """Check this service's current permission on a team environment. Does not authorize future requests."""
        try:
            return check(origin, file, ca, organization, project, environment, permission)
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(annotations=read)
    def project_catalog(organization: str, project: str, environment: str) -> Catalog:
        """Get the latest published version, revision, scenario IDs and suite membership."""
        try:
            return catalog(origin, file, ca, organization, project, environment)
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    def job_action(action, org, project, env, job=None, **data):
        try:
            return job_request(
                origin,
                file,
                ca,
                org,
                project,
                env,
                action,
                UUID(job) if job is not None else None,
                **data,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(annotations=read)
    def recent_jobs(organization: str, project: str, environment: str) -> Queue:
        """List current queue permissions and up to 20 recent jobs."""
        return job_action("recent", organization, project, environment)

    @server.tool(annotations=adds)
    def submit_job(
        organization: str,
        project: str,
        environment: str,
        job: str,
        selection: str,
        version: int,
        revision: str,
    ) -> Receipt:
        """Queue a published selection for operator approval. Reuse the same job UUID on retries."""
        return job_action(
            "submit",
            organization,
            project,
            environment,
            job,
            selection=selection,
            version=version,
            revision=revision,
        )

    @server.tool(annotations=read)
    def job_status(organization: str, project: str, environment: str, job: str) -> Receipt:
        """Read current job status and any permitted outcome summary by job UUID."""
        return job_action("status", organization, project, environment, job)

    @server.tool(annotations=read)
    def job_trace(organization: str, project: str, environment: str, job: str) -> SharedTrace:
        """Read the redacted event lineage explicitly shared for this job."""
        return job_action("trace", organization, project, environment, job)

    @server.tool(annotations=removes)
    def cancel_job(organization: str, project: str, environment: str, job: str) -> Cancellation:
        """Cancel a queued job by UUID. Only job readers receive the version."""
        return job_action("cancel", organization, project, environment, job)

    return server

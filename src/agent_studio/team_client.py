"""Scoped team client. The operator fixes the origin, key file and trust root at startup."""

import re
import ssl
from urllib.parse import urlsplit

import httpx

from .team_keys import _token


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


def check(origin, file, ca, organization, project, environment, permission):
    validate_origin(origin)
    for value in (organization, project, environment):
        if not re.fullmatch("[a-z][a-z0-9_-]{0,62}", value):
            raise ValueError("Invalid team scope.")
    if not re.fullmatch("[a-z][a-z.]{0,62}", permission):
        raise ValueError("Invalid permission.")
    try:
        response = httpx.get(
            f"{origin}/v1/access/{organization}/{project}/{environment}/{permission}",
            headers={"Authorization": "Bearer " + _token(file).decode("ascii")},
            trust_env=False,
            verify=ssl.create_default_context(cafile=ca),
            follow_redirects=False,
            timeout=10,
        )
        media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if response.status_code == 200 and media_type == "application/json":
            value = response.content.strip(b" \r\n\t")
            if value in (b"true", b"false"):
                return value == b"true"
    except (OSError, ValueError, httpx.HTTPError):
        pass
    raise ValueError("Team check unavailable. Verify the origin, TLS certificate and key file.")


def mcp_server(origin, file, ca):
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    validate_origin(origin)
    server = MCPServer("Agent Studio team")

    @server.tool()
    def check_access(organization: str, project: str, environment: str, permission: str) -> bool:
        """Check this service's current permission on a team environment. Does not authorize future requests."""
        try:
            return check(origin, file, ca, organization, project, environment, permission)
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    return server

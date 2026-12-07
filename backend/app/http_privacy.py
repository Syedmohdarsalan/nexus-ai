"""Browser privacy headers and bounded request bodies for the local API."""
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.requests import Request
from ipaddress import ip_address

from .csv_preview import MAX_FILE_BYTES


def _local_address(value):
    if value == "localhost":
        return True
    try:
        return ip_address(value).is_loopback
    except ValueError:
        return False


class WorkspaceHTTP:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                document = path in ("/", "/account", "/intake", "/review", "/assistant", "/support", "/risk-lab")
                headers["Cache-Control"] = "no-store" if document or path.startswith("/api/") else "no-cache"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Frame-Options"] = "DENY"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                if scope.get("scheme") == "https":
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                style = "'self' 'unsafe-inline'" if path == "/docs" else "'self'"
                headers["Content-Security-Policy"] = (
                    "default-src 'self'; script-src 'self'; style-src " + style + "; img-src 'self' data:; "
                    "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
                )
            await send(message)

        if path.startswith("/api/v1/") and scope["scheme"] == "http":
            request = Request(scope)
            local = request.client and _local_address(request.client.host) and _local_address(request.url.hostname)
            if not local:
                return await JSONResponse({"detail": "Use HTTPS to access this workspace across a network."}, status_code=403)(scope, receive, private_send)

        if scope["method"] not in ("POST", "PUT", "PATCH", "DELETE") or not path.startswith("/api/"):
            return await self.app(scope, receive, private_send)

        # Enforce the cap before FastAPI parses multipart files, including chunked requests.
        limit = MAX_FILE_BYTES + 32_768 if path.startswith("/api/v1/invoices/import") else 32_768
        length = Headers(scope=scope).get("content-length", "")
        too_large = JSONResponse({"detail": "This request exceeds the upload limit."}, status_code=413)
        if length.isascii() and length.isdigit() and (len(length) > 12 or int(length) > limit):
            return await too_large(scope, receive, private_send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                return await too_large(scope, receive, private_send)
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, private_send)

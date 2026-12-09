"""Trust the hosting proxy safely.

Uvicorn's --forwarded-allow-ips="*" takes the LEFTMOST X-Forwarded-For entry, which any
client can forge, letting an attacker dodge per-address sign-in limits. Behind a single
managed proxy (Render, Railway, Fly) the proxy appends the real client address, so the
first public address counted from the right is the one to trust. Enabled with NEXUS_TRUST_PROXY=1.
"""
import os
from ipaddress import ip_address


class TrustedProxy:
    def __init__(self, app):
        self.app = app
        self.enabled = os.getenv("NEXUS_TRUST_PROXY", "") == "1"

    async def __call__(self, scope, receive, send):
        if self.enabled and scope["type"] in ("http", "websocket"):
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            proto = headers.get("x-forwarded-proto", "").split(",")[-1].strip().lower()
            if proto in ("http", "https"):
                scope["scheme"] = proto if scope["type"] == "http" else ("wss" if proto == "https" else "ws")
            forwarded = [part.strip() for part in headers.get("x-forwarded-for", "").split(",") if part.strip()]
            # Walk from the right and skip the host's own internal proxy hops (private addresses).
            for entry in reversed(forwarded):
                try:
                    address = ip_address(entry)
                except ValueError:
                    break
                scope["client"] = (str(address), 0)
                if not (address.is_private or address.is_loopback or address.is_link_local):
                    break
            # Remove the forwarding headers so no later code reads forged values.
            scope["headers"] = [(k, v) for k, v in scope["headers"]
                                if k.lower() not in (b"x-forwarded-for", b"x-forwarded-proto", b"forwarded", b"x-real-ip")]
        await self.app(scope, receive, send)

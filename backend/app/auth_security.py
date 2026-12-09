"""Password verification, request-origin checks and bounded SQLite login counters."""
import hashlib
import hmac
import ipaddress
import os
import secrets
import time
from threading import BoundedSemaphore
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .models import LoginThrottle


# scrypt's 32 MiB profile (N=2^15, r=8, p=3). Limit simultaneous memory-hard work.
_HASH_FORMAT = "scrypt$32768$8$3"
_HASH_SLOTS = BoundedSemaphore(4)
_DUMMY_HASH = f"{_HASH_FORMAT}${secrets.token_hex(16)}${secrets.token_hex(32)}"
LOGIN_WINDOW = 300
# Wrong passwords for one username from one address. Other addresses keep their own budget,
# so a stranger cannot lock the real user out with a handful of guesses.
ACCOUNT_LIMIT = 5
# All addresses together for one username: still stops distributed guessing.
ACCOUNT_TOTAL_LIMIT = 50
PEER_LIMIT = 30
MAX_BUCKETS = 4096


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _derive(password: str, salt: bytes) -> str:
    if not _HASH_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Sign-in service is busy. Try again shortly.", headers={"Retry-After": "2"})
    try:
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=32768, r=8, p=3, maxmem=64 * 1024 * 1024, dklen=32,
        ).hex()
    finally:
        _HASH_SLOTS.release()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return "$".join((_HASH_FORMAT, salt.hex(), _derive(password, salt)))


def verify_password(password: str, stored: str | None) -> bool:
    encoded = stored or _DUMMY_HASH
    profile, salt_hex, expected = encoded.rsplit("$", 2)
    if profile != _HASH_FORMAT:
        return False
    return hmac.compare_digest(_derive(password, bytes.fromhex(salt_hex)), expected) and stored is not None


def _origin(value: str):
    try:
        parts = urlsplit(value)
        port = parts.port
        if (parts.scheme in {"http", "https"} and parts.hostname and parts.username is None
                and parts.password is None and not (parts.path or parts.query or parts.fragment)
                and not any(ch.isspace() or ch in "\\%?#" for ch in value)):
            return parts.scheme, parts.hostname, port if port is not None else (443 if parts.scheme == "https" else 80)
    except ValueError:
        pass
    return None


def require_csrf(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    hosts = request.headers.getlist("host")
    expected = _origin(f"{request.scope['scheme']}://{hosts[0]}") if len(hosts) == 1 else None
    origins = request.headers.getlist("origin")
    if (request.headers.getlist("x-nexus-request") != ["1"] or expected is None or
            (origins and (len(origins) != 1 or _origin(origins[0]) != expected))):
        raise HTTPException(403, "Send this request from the NEXUS AI application.")


def _loopback(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def setup_token() -> str:
    """NEXUS_SETUP_TOKEN lets the first administrator be created on a hosted server."""
    return os.environ.get("NEXUS_SETUP_TOKEN", "").strip()


def check_setup_access(request: Request, supplied: str | None) -> None:
    """Allow first-admin setup from localhost, or remotely with the server's setup code."""
    require_csrf(request)
    expected = setup_token()
    if expected and len(expected) >= 16 and supplied is not None:
        if hmac.compare_digest(supplied.strip().encode(), expected.encode()):
            return
        raise HTTPException(403, "That setup code is not correct.")
    try:
        _require_loopback(request)
    except HTTPException:
        if expected:
            raise HTTPException(403, "Enter the setup code from the server settings (NEXUS_SETUP_TOKEN).") from None
        raise


def require_local_setup(request: Request) -> None:
    require_csrf(request)
    _require_loopback(request)


def _require_loopback(request: Request) -> None:
    host = _origin(f"{request.scope['scheme']}://{request.headers['host']}")[1]
    forwarded = any(
        name in {"forwarded", "via", "x-real-ip"} or name.startswith("x-forwarded-")
        for name in request.headers
    )
    if (not request.client or not _loopback(request.client.host) or
            not (host == "localhost" or _loopback(host)) or forwarded):
        raise HTTPException(403, "Open the application on localhost, or set NEXUS_SETUP_TOKEN on the server, to create the first administrator.")


WRITE_LOCK_KEY = 0x4E5855  # "NXU": one app-wide writer lock, released at commit/rollback.


def lock_writes(db: Session):
    connection = db.connection()
    if connection.dialect.name == "sqlite":
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
    elif connection.dialect.name == "postgresql":
        connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({WRITE_LOCK_KEY})")


def reserve_login(db: Session, request: Request, username_key: str, *, namespace: str = "") -> list[tuple[str, int]]:
    """Count the attempt before verification, across all workers. Persist only digests."""
    now = int(time.time())
    peer = request.client.host if request.client else "unknown"
    limits = {
        digest(namespace + "user-peer:" + username_key + "\x00" + peer): ACCOUNT_LIMIT,
        digest(namespace + "user:" + username_key): ACCOUNT_TOTAL_LIMIT,
        digest(namespace + "peer:" + peer): PEER_LIMIT,
    }
    lock_writes(db)
    db.execute(delete(LoginThrottle).where(LoginThrottle.expires_at <= now))
    counters = {item.bucket: item for item in db.scalars(select(LoginThrottle).where(LoginThrottle.bucket.in_(limits)))}
    for key, counter in counters.items():
        if counter.attempts >= limits[key]:
            raise HTTPException(429, "Too many sign-in attempts. Try again later.",
                                headers={"Retry-After": str(counter.expires_at - now)})
    missing = limits.keys() - counters.keys()
    if missing and db.scalar(select(func.count()).select_from(LoginThrottle)) + len(missing) > MAX_BUCKETS:
        raise HTTPException(429, "Too many sign-in attempts. Try again later.", headers={"Retry-After": str(LOGIN_WINDOW)})
    for key in missing:
        counters[key] = LoginThrottle(bucket=key, attempts=0, expires_at=now + LOGIN_WINDOW)
        db.add(counters[key])
    for counter in counters.values():
        counter.attempts += 1
    reservations = [(row.bucket, row.expires_at) for row in counters.values()]
    db.commit()
    return reservations


def refund_successful_login(db: Session, reservations: list[tuple[str, int]]) -> None:
    for key, expires in reservations:
        db.execute(update(LoginThrottle).where(
            LoginThrottle.bucket == key, LoginThrottle.expires_at == expires, LoginThrottle.attempts > 0,
        ).values(attempts=LoginThrottle.attempts - 1))

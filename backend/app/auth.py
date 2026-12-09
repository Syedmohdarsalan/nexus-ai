"""Local installation accounts and revocable cookie sessions."""
import re
import secrets
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .auth_security import (
    digest, hash_password, lock_writes, refund_successful_login, require_csrf,
    check_setup_access, reserve_login, setup_token, verify_password,
)
from .database import get_db
from .models import AppSetting, UserAccount, UserSession


router = APIRouter(prefix="/api/v1/auth", tags=["Accounts"])
TeamRole = Literal["admin", "reviewer", "viewer"]
Role = Literal["admin", "reviewer", "viewer", "customer"]
SESSION_COOKIE = "nexus_session"
SESSION_SECONDS = 8 * 60 * 60
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=64,
                                          pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Username
    password: SecretStr = Field(min_length=15, max_length=128)


class SetupCredentials(Credentials):
    setup_code: SecretStr | None = Field(default=None, max_length=256)


class NewUser(Credentials):
    role: TeamRole


class ChangeUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: TeamRole | None = None
    enabled: bool | None = Field(default=None, strict=True)

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Supply a role or an enabled flag.")
        return self


class UserInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: Role


class AdminUserInfo(UserInfo):
    enabled: bool


class SessionInfo(BaseModel):
    authenticated: bool
    setup_required: bool
    user: UserInfo | None
    signup_enabled: bool = True
    setup_code_required: bool = False


class WorkspaceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signup_enabled: bool = Field(strict=True)


SIGNUP_SETTING = "customer_signup"


def signup_enabled(db: Session) -> bool:
    return db.scalar(select(AppSetting.value).where(AppSetting.key == SIGNUP_SETTING)) != "off"


def _cookie_digest(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    return digest(token) if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else None


def optional_user(request: Request, db: Session = Depends(get_db)) -> UserInfo | None:
    token_hash = _cookie_digest(request)
    if token_hash is None:
        return None
    query = select(UserAccount.id, UserAccount.username, UserAccount.role).join(UserSession).where(
        UserSession.token_hash == token_hash, UserSession.expires_at > int(time.time()), UserAccount.enabled.is_(True),
    )
    row = db.execute(query).one_or_none()
    return UserInfo.model_validate(row) if row else None


def require_authenticated(request: Request, db: Session = Depends(get_db)) -> UserInfo:
    user = optional_user(request, db)
    if user is None:
        raise HTTPException(401, "Sign in to continue.")
    require_csrf(request)
    return user


def require_reader(request: Request, db: Session = Depends(get_db)) -> UserInfo:
    user = require_authenticated(request, db)
    if user.role == "customer":
        raise HTTPException(403, "A team account is required for live invoices.")
    return user


def require_reviewer(request: Request, db: Session = Depends(get_db)) -> UserInfo:
    if request.method not in {"GET", "HEAD", "OPTIONS"} and not request.url.path.endswith("/preview") and _cookie_digest(request):
        require_csrf(request)
        # Check the active session and role in the same write transaction as the invoice or decision.
        lock_writes(db)
    user = require_reader(request, db)
    if user.role not in {"admin", "reviewer"}:
        raise HTTPException(403, "A reviewer account is required.")
    return user


def require_admin(request: Request, db: Session = Depends(get_db)) -> UserInfo:
    if request.method not in {"GET", "HEAD", "OPTIONS"} and _cookie_digest(request) is not None:
        require_csrf(request)
        # Check the acting administrator under the same lock as the account change.
        lock_writes(db)
    user = require_reader(request, db)
    if user.role != "admin":
        raise HTTPException(403, "An administrator account is required.")
    return user


def require_live_reader(
    request: Request, source: Literal["live", "demo"] = "live", db: Session = Depends(get_db),
) -> UserInfo | None:
    if source == "demo" and request.method == "GET":
        return None
    return require_reader(request, db)


def _start_session(db: Session, user: UserAccount, request: Request, response: Response) -> SessionInfo:
    now = int(time.time())
    previous = _cookie_digest(request)
    db.execute(delete(UserSession).where(UserSession.expires_at <= now))
    if previous is not None:
        db.execute(delete(UserSession).where(UserSession.token_hash == previous))
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=digest(token), user_id=user.id, expires_at=now + SESSION_SECONDS))
    info = SessionInfo(authenticated=True, setup_required=False, user=UserInfo.model_validate(user),
                       signup_enabled=signup_enabled(db))
    db.commit()
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS, path="/", httponly=True,
                        secure=request.url.scheme == "https", samesite="strict")
    return info


@router.get("/session", response_model=SessionInfo)
def session_status(request: Request, db: Session = Depends(get_db)):
    user = optional_user(request, db)
    setup_required = user is None and db.scalar(select(UserAccount.id).where(UserAccount.role == "admin").limit(1)) is None
    return SessionInfo(authenticated=user is not None, setup_required=setup_required, user=user,
                       signup_enabled=signup_enabled(db), setup_code_required=setup_required and bool(setup_token()))


@router.post("/setup", response_model=SessionInfo, status_code=201)
def setup(payload: SetupCredentials, request: Request, response: Response, db: Session = Depends(get_db)):
    code = payload.setup_code.get_secret_value() if payload.setup_code else None
    # Wrong setup codes count against the same throttle as passwords.
    reservations = reserve_login(db, request, "setup", namespace="setup") if code is not None else []
    check_setup_access(request, code)
    lock_writes(db)
    if db.scalar(select(UserAccount.id).where(UserAccount.role == "admin").limit(1)) is not None:
        raise HTTPException(409, "This installation already has an administrator.")
    if db.scalar(select(UserAccount.id).where(UserAccount.username_key == payload.username.lower())) is not None:
        raise HTTPException(409, "That username is in use.")
    user = UserAccount(username=payload.username, username_key=payload.username.lower(), role="admin",
                       enabled=True, password_hash=hash_password(payload.password.get_secret_value()))
    db.add(user)
    db.flush()
    refund_successful_login(db, reservations)
    return _start_session(db, user, request, response)


@router.post("/signup", response_model=SessionInfo, status_code=201, dependencies=[Depends(require_csrf)])
def customer_signup(payload: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    if not signup_enabled(db):
        raise HTTPException(403, "Customer sign-up is turned off for this workspace. Ask an administrator for access.")
    key = payload.username.lower()
    # Public registrations have a separate peer budget from existing users' sign-ins.
    reserve_login(db, request, key, namespace="signup")
    password_hash = hash_password(payload.password.get_secret_value())
    lock_writes(db)
    if not signup_enabled(db):
        raise HTTPException(403, "Customer sign-up is turned off for this workspace. Ask an administrator for access.")
    if db.scalar(select(UserAccount.id).where(UserAccount.username_key == key)) is not None:
        raise HTTPException(409, "That username is in use.")
    user = UserAccount(username=payload.username, username_key=key, role="customer", enabled=True, password_hash=password_hash)
    db.add(user)
    db.flush()
    return _start_session(db, user, request, response)


@router.post("/login", response_model=SessionInfo, dependencies=[Depends(require_csrf)])
def login(payload: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    key = payload.username.lower()
    reservations = reserve_login(db, request, key)
    user = db.scalar(select(UserAccount).where(UserAccount.username_key == key))
    encoded = user.password_hash if user and user.enabled else None
    if not verify_password(payload.password.get_secret_value(), encoded):
        raise HTTPException(401, "Invalid username or password.")
    lock_writes(db)
    db.refresh(user)
    if not user.enabled or user.password_hash != encoded:
        raise HTTPException(401, "Invalid username or password.")
    refund_successful_login(db, reservations)
    return _start_session(db, user, request, response)


@router.post("/logout", status_code=204, dependencies=[Depends(require_csrf)])
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token_hash = _cookie_digest(request)
    if token_hash is not None:
        db.execute(delete(UserSession).where(UserSession.token_hash == token_hash))
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=request.url.scheme == "https", samesite="strict")


@router.get("/users", response_model=list[AdminUserInfo], dependencies=[Depends(require_admin)])
def list_users(db: Session = Depends(get_db)):
    return db.scalars(select(UserAccount).order_by(UserAccount.username_key)).all()


@router.post("/users", response_model=AdminUserInfo, status_code=201, dependencies=[Depends(require_admin)])
def create_user(payload: NewUser, db: Session = Depends(get_db)):
    key = payload.username.lower()
    if db.scalar(select(UserAccount.id).where(UserAccount.username_key == key)) is not None:
        raise HTTPException(409, "That username is in use.")
    user = UserAccount(username=payload.username, username_key=key, role=payload.role, enabled=True,
                       password_hash=hash_password(payload.password.get_secret_value()))
    db.add(user)
    db.flush()
    result = AdminUserInfo.model_validate(user)
    db.commit()
    return result


@router.patch("/users/{user_id}", response_model=AdminUserInfo, dependencies=[Depends(require_admin)])
def change_user(user_id: int, payload: ChangeUser, db: Session = Depends(get_db)):
    user = db.get(UserAccount, user_id)
    if user is None:
        raise HTTPException(404, "Account not found.")
    if user.role == "customer" and payload.role is not None:
        raise HTTPException(409, "Create a separate team account to grant team access.")
    role = payload.role if payload.role is not None else user.role
    enabled = payload.enabled if payload.enabled is not None else user.enabled
    if user.enabled and user.role == "admin" and (not enabled or role != "admin"):
        admins = db.scalar(select(func.count()).select_from(UserAccount).where(
            UserAccount.enabled.is_(True), UserAccount.role == "admin",
        ))
        if admins <= 1:
            raise HTTPException(409, "Keep at least one enabled administrator.")
    if (role, enabled) != (user.role, user.enabled):
        user.role, user.enabled = role, enabled
        db.execute(delete(UserSession).where(UserSession.user_id == user_id))
    result = AdminUserInfo.model_validate(user)
    db.commit()
    return result


@router.get("/settings", response_model=WorkspaceSettings, dependencies=[Depends(require_admin)])
def read_settings(db: Session = Depends(get_db)):
    return WorkspaceSettings(signup_enabled=signup_enabled(db))


@router.patch("/settings", response_model=WorkspaceSettings, dependencies=[Depends(require_admin)])
def change_settings(payload: WorkspaceSettings, db: Session = Depends(get_db)):
    setting = db.get(AppSetting, SIGNUP_SETTING)
    value = "on" if payload.signup_enabled else "off"
    if setting is None:
        db.add(AppSetting(key=SIGNUP_SETTING, value=value))
    else:
        setting.value = value
    db.commit()
    return payload

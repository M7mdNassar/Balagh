import asyncio
import hashlib
import hmac
import re
import secrets
from collections import OrderedDict
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import BaseModel, Field, SecretStr

from balagh.core.config import Settings
from balagh.processing.database import Database

COOKIE = "__Host-balagh_staff"
SESSION_HOURS = 8
PASSWORDS = PasswordHasher()
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
Username = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,128}$")]
Role = Literal["ADMIN", "HEAD", "EMPLOYEE"]


class Credentials(BaseModel):
    username: Username
    password: SecretStr = Field(min_length=1, max_length=256)


class Actor(BaseModel):
    id: UUID
    municipality_id: UUID
    department_id: UUID | None
    full_name: str
    role: Role


class Identity(BaseModel):
    staff: Actor
    csrf_token: str
    library_enabled: bool = False
    administration_enabled: bool = False


def session_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def verify_password(hash_: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(hash_, password)
    except (VerificationError, InvalidHashError):
        return False


class StaffService:
    def __init__(self, database: Database, key: str, origins: frozenset[str]) -> None:
        self.database = database
        self.key = key.encode()
        self.origins = origins
        self.dummy = PASSWORDS.hash(secrets.token_urlsafe())
        self.password_slots = asyncio.Semaphore(2)
        self.attempts: OrderedDict[str, tuple[float, int]] = OrderedDict()

    def check_origin(self, request: Request) -> None:
        if request.headers.get("origin") not in self.origins:
            raise HTTPException(403, "Origin denied")

    def throttle(self, request: Request, username: str) -> None:
        now = monotonic()
        peer = request.client.host if request.client else ""
        for key, limit in ((f"peer:{peer}", 30), (f"user:{username}", 10)):
            until, count = self.attempts.get(key, (now + 60, 0))
            if now >= until:
                until, count = now + 60, 0
            if count >= limit:
                raise HTTPException(429, "Try again later")
            self.attempts[key] = (until, count + 1)
            self.attempts.move_to_end(key)
        while len(self.attempts) > 4096:
            self.attempts.popitem(last=False)

    def csrf(self, token: str) -> str:
        return hmac.new(self.key, token.encode("ascii"), hashlib.sha256).hexdigest()

    async def actor(
        self, request: Request, connection: AsyncConnection[DictRow], *, write: bool = False
    ) -> Actor:
        token = request.cookies.get(COOKIE, "")
        if not TOKEN_PATTERN.fullmatch(token):
            raise HTTPException(401, "Staff sign-in required")
        lock = " FOR UPDATE OF s FOR SHARE OF a" if write else " FOR SHARE OF a"
        row = await (
            await connection.execute(
                """
                SELECT a.id,a.municipality_id,a.department_id,a.full_name,a.role
                FROM staff_sessions s JOIN staff_accounts a
                  ON (s.municipality_id,s.staff_id) = (a.municipality_id,a.id)
                JOIN municipalities m ON m.id = a.municipality_id
                WHERE s.session_hash=%s AND s.revoked_at IS NULL AND s.expires_at>now()
                  AND a.is_active AND m.is_active
                """
                + lock,
                (session_hash(token),),
            )
        ).fetchone()
        if row is None:
            raise HTTPException(401, "Staff sign-in required")
        if write:
            self.check_origin(request)
            supplied = request.headers.get("X-CSRF-Token", "")
            if not hmac.compare_digest(supplied.encode(), self.csrf(token).encode()):
                raise HTTPException(403, "CSRF validation failed")
        return Actor.model_validate(row)


def build_staff(settings: Settings) -> StaffService:
    dsn = settings.processing_database_url
    key = settings.session_secret
    origins = frozenset(
        value.strip() for value in settings.allowed_origins.split(",") if value.strip()
    )
    if not dsn or not key or len(key.get_secret_value()) < 32 or not origins:
        raise ValueError(
            "Staff review requires a database DSN, 32-character session key and origins."
        )
    for value in origins:
        parsed = urlsplit(value)
        local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if (parsed.scheme != "https" and not (parsed.scheme == "http" and local)) or not (
            parsed.hostname
            and value == f"{parsed.scheme}://{parsed.netloc}"
            and not parsed.username
            and parsed.password is None
        ):
            raise ValueError("Staff origins must be exact HTTPS origins or local loopback origins.")
    return StaffService(Database(dsn.get_secret_value()), key.get_secret_value(), origins)


def staff_service(request: Request) -> StaffService:
    service: StaffService | None = request.app.state.staff
    if service is None:
        raise HTTPException(503, "Staff review disabled")
    return service


Staff = Annotated[StaffService, Depends(staff_service)]
router = APIRouter(prefix="/auth")


@router.post("/staff/login")
async def login(
    body: Credentials, request: Request, response: Response, service: Staff
) -> Identity:
    service.check_origin(request)
    service.throttle(request, body.username)
    async with service.database.transaction() as connection:
        row = await (
            await connection.execute(
                """
                SELECT a.id,a.municipality_id,a.department_id,a.full_name,a.role,a.password_hash
                FROM staff_accounts a JOIN municipalities m ON m.id=a.municipality_id
                WHERE a.username=%s AND a.is_active AND m.is_active
                """,
                (body.username,),
            )
        ).fetchone()
    async with service.password_slots:
        verified = await asyncio.to_thread(
            verify_password,
            row["password_hash"] if row else service.dummy,
            body.password.get_secret_value(),
        )
    if not row or not verified:
        raise HTTPException(401, "Invalid credentials")
    actor = Actor.model_validate(row)
    token = secrets.token_urlsafe(32)
    async with service.database.transaction() as connection:
        inserted = await connection.execute(
            """
            INSERT INTO staff_sessions (municipality_id,staff_id,session_hash,expires_at)
            SELECT a.municipality_id,a.id,%s,now()+%s*interval '1 hour'
            FROM staff_accounts a JOIN municipalities m ON m.id=a.municipality_id
            WHERE a.id=%s AND a.password_hash=%s AND a.is_active AND m.is_active
            """,
            (session_hash(token), SESSION_HOURS, actor.id, row["password_hash"]),
        )
        if inserted.rowcount != 1:
            raise HTTPException(401, "Invalid credentials")
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_HOURS * 3600,
        secure=True,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return Identity(
        staff=actor,
        csrf_token=service.csrf(token),
        library_enabled=request.app.state.settings.citizen_lifecycle_enabled,
        administration_enabled=actor.role == "ADMIN"
        and request.app.state.settings.citizen_lifecycle_enabled,
    )


@router.get("/me")
async def me(request: Request, service: Staff) -> Identity:
    async with service.database.transaction() as connection:
        actor = await service.actor(request, connection)
    return Identity(
        staff=actor,
        csrf_token=service.csrf(request.cookies[COOKIE]),
        library_enabled=request.app.state.settings.citizen_lifecycle_enabled,
        administration_enabled=actor.role == "ADMIN"
        and request.app.state.settings.citizen_lifecycle_enabled,
    )


@router.post("/logout", status_code=204)
async def logout(request: Request, service: Staff) -> Response:
    async with service.database.transaction() as connection:
        await service.actor(request, connection, write=True)
        await connection.execute(
            "UPDATE staff_sessions SET revoked_at=now() WHERE session_hash=%s",
            (session_hash(request.cookies[COOKIE]),),
        )
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return response

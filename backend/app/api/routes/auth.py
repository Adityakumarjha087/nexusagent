from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Request, status
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import AdminUser, CurrentUser, SessionDep, valid_id
from app.core.config import get_settings
from app.core.errors import AuthError, ConflictError, NotFoundError
from app.core.ratelimit import limiter
from app.core.security import create_token, decode_token, hash_password, hash_token, verify_password
from app.db.models import RefreshToken, User
from app.schemas.auth import (
    AuthResponse,
    LoginIn,
    RefreshIn,
    RegisterIn,
    RoleUpdate,
    TokenPair,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])
users_router = APIRouter(prefix="/users", tags=["users"])
AUTH_LIMIT = get_settings().rate_limit_auth


async def issue_tokens(session: AsyncSession, user: User) -> TokenPair:
    access, _, _ = create_token(user.id, "access", role=user.role.value)
    refresh, jti, expires = create_token(user.id, "refresh")
    session.add(
        RefreshToken(id=jti, user_id=user.id, token_hash=hash_token(refresh), expires_at=expires)
    )
    await session.commit()
    return TokenPair(
        access_token=access,
        refresh_token=refresh,
        expires_in=get_settings().access_token_ttl_minutes * 60,
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(AUTH_LIMIT)
async def register(request: Request, body: RegisterIn, session: SessionDep) -> AuthResponse:
    email = body.email.lower()
    existing = await session.exec(select(User).where(User.email == email))
    if existing.first() is not None:
        raise ConflictError("Email already registered")
    user = User(email=email, full_name=body.full_name, hashed_password=hash_password(body.password))
    session.add(user)
    await session.commit()
    await session.refresh(user)
    tokens = await issue_tokens(session, user)
    return AuthResponse(**tokens.model_dump(), user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthResponse)
@limiter.limit(AUTH_LIMIT)
async def login(request: Request, body: LoginIn, session: SessionDep) -> AuthResponse:
    result = await session.exec(select(User).where(User.email == body.email.lower()))
    user = result.first()
    if user is None or not verify_password(body.password, user.hashed_password):
        raise AuthError("Invalid email or password")
    if not user.is_active:
        raise AuthError("Account disabled")
    tokens = await issue_tokens(session, user)
    return AuthResponse(**tokens.model_dump(), user=UserOut.model_validate(user))


@router.post("/refresh", response_model=TokenPair)
@limiter.limit(AUTH_LIMIT)
async def refresh(request: Request, body: RefreshIn, session: SessionDep) -> TokenPair:
    """Rotate refresh tokens; reuse of a revoked token revokes the whole family for that user."""
    payload = decode_token(body.refresh_token, "refresh")
    stored = await session.get(RefreshToken, payload["jti"])
    if stored is None or stored.token_hash != hash_token(body.refresh_token):
        raise AuthError("Unknown refresh token")
    now = datetime.now(UTC)
    if stored.revoked_at is not None:
        family = await session.exec(
            select(RefreshToken).where(
                RefreshToken.user_id == stored.user_id,
                col(RefreshToken.revoked_at).is_(None),
            )
        )
        for token in family.all():
            token.revoked_at = now
            session.add(token)
        await session.commit()
        raise AuthError("Refresh token reuse detected; please log in again")
    expires = (
        stored.expires_at if stored.expires_at.tzinfo else stored.expires_at.replace(tzinfo=UTC)
    )
    if expires < now:
        raise AuthError("Refresh token expired")
    user = await session.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise AuthError("User not found or inactive")
    stored.revoked_at = now
    session.add(stored)
    return await issue_tokens(session, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(body: RefreshIn, session: SessionDep) -> None:
    try:
        payload = decode_token(body.refresh_token, "refresh")
    except AuthError:
        return
    stored = await session.get(RefreshToken, payload["jti"])
    if stored is not None and stored.revoked_at is None:
        stored.revoked_at = datetime.now(UTC)
        session.add(stored)
        await session.commit()


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user


@users_router.get("", response_model=list[UserOut])
async def list_users(_: AdminUser, session: SessionDep) -> list[User]:
    result = await session.exec(select(User).order_by(User.created_at))  # type: ignore[arg-type]
    return list(result.all())


@users_router.patch("/{user_id}/role", response_model=UserOut)
async def update_role(user_id: str, body: RoleUpdate, _: AdminUser, session: SessionDep) -> User:
    user = await session.get(User, user_id) if valid_id(user_id) else None
    if user is None:
        raise NotFoundError("User not found")
    user.role = body.role
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user

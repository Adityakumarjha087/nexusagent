"""FastAPI dependencies: DB session, current user, RBAC, container."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.errors import AuthError, ForbiddenError, NotFoundError
from app.core.security import decode_token
from app.db.models import ResearchRun, Role, User
from app.db.session import get_sessionmaker
from app.services.container import Container, get_container
from app.services.executor import Executor

bearer = HTTPBearer(auto_error=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def user_from_token(session: AsyncSession, token: str) -> User:
    payload = decode_token(token, "access")
    user = await session.get(User, payload["sub"])
    if user is None or not user.is_active:
        raise AuthError("User not found or inactive")
    return user


async def get_current_user(
    session: SessionDep,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise AuthError("Missing bearer token")
    return await user_from_token(session, creds.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: Role) -> Callable[..., Coroutine[Any, Any, User]]:
    async def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            raise ForbiddenError(f"Requires role: {', '.join(r.value for r in roles)}")
        return user

    return checker


AdminUser = Annotated[User, Depends(require_roles(Role.ADMIN))]
WriterUser = Annotated[User, Depends(require_roles(Role.ADMIN, Role.RESEARCHER))]


def container_dep() -> Container:
    return get_container()


ContainerDep = Annotated[Container, Depends(container_dep)]


def executor_dep(container: ContainerDep) -> Executor:
    assert container.executor is not None, "executor not configured"
    return container.executor


ExecutorDep = Annotated[Executor, Depends(executor_dep)]


def can_read(user: User, run: ResearchRun) -> bool:
    return user.role in (Role.ADMIN, Role.VIEWER) or run.owner_id == user.id


def can_write(user: User, run: ResearchRun) -> bool:
    return user.role == Role.ADMIN or (user.role == Role.RESEARCHER and run.owner_id == user.id)


ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")


def valid_id(value: str) -> bool:
    return bool(ID_PATTERN.fullmatch(value))


async def load_run(
    session: AsyncSession, run_id: str, user: User, *, write: bool = False
) -> ResearchRun:
    run = await session.get(ResearchRun, run_id) if valid_id(run_id) else None
    if run is None or not can_read(user, run):
        raise NotFoundError("Run not found")
    if write and not can_write(user, run):
        raise ForbiddenError("You cannot modify this run")
    return run

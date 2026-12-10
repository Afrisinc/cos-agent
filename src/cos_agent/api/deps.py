"""Shared FastAPI dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from cos_agent.container import Container
from cos_agent.utils.security import constant_time_equals


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


def require_webhook_token(
    container: ContainerDep, authorization: Annotated[str | None, Header()] = None
) -> None:
    expected = container.settings.webhook_token
    token = (authorization or "").removeprefix("Bearer ").strip()
    if expected is None or not constant_time_equals(token, expected.get_secret_value()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")

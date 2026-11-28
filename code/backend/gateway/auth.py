import asyncio
import logging
import secrets

from fastapi import Depends, HTTPException, Request

from gateway.errors import GatewayError

logger = logging.getLogger("llmops.auth")


async def require_api_key(request: Request) -> str:
    """The name of the key that made the request (also kept in `request.state.client`)."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    supplied = token.encode()
    client = None
    # Every key is compared, so the time taken does not tell which one came close.
    for name, key in request.app.state.settings.client_keys().items():
        if secrets.compare_digest(supplied, key.encode()):
            client = name
    if client is None or scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.client = client
    return client


async def require_quota(request: Request, client: str = Depends(require_api_key)) -> str:
    """Authenticate, then count the request against the key's per-minute limit."""
    wait = request.app.state.rate_limiter.acquire(client)
    if wait is not None:
        raise HTTPException(
            status_code=429,
            detail="Rate limit reached for this API key",
            headers={"Retry-After": str(wait)},
        )
    return client


async def require_budget(request: Request, client: str = Depends(require_quota)) -> str:
    """Refuse the request, before anything is called, once the spending limit is reached."""
    budget = request.app.state.budget
    if not budget.enabled:
        return client
    try:
        reached = await asyncio.to_thread(budget.exceeded)
    except Exception:
        # Not knowing what was spent is no reason to keep spending.
        logger.exception("could not check the spending budget")
        raise GatewayError(
            503,
            "The spending budget could not be checked",
            error_type="server_error",
            code="budget_unavailable",
        ) from None
    if reached is not None:
        name = "Daily" if reached.period == "day" else "Monthly"
        raise GatewayError(
            429,
            f"{name} budget reached; new requests are refused until it resets",
            error_type="insufficient_quota",
            code="budget_exceeded",
            headers={"Retry-After": str(reached.seconds_left(budget.clock()))},
        )
    return client

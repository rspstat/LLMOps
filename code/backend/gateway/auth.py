import secrets

from fastapi import Depends, HTTPException, Request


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

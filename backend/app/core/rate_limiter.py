"""
Rate Limiter — slowapi integration with Redis backend.

Layer: Core

Strategy: moving-window (more accurate than fixed-window — no burst at window reset).
Backend: Redis (distributed across workers). Falls back to in-memory (dev only).

Key functions:
  get_remote_address  → identifies by client IP (for public endpoints like /login)
  get_user_id         → identifies by JWT user ID (for authenticated endpoints)

Rate limit tiers (matching Opencode security requirements):
  AUTH_LIMIT          → "5/minute"    login brute-force protection
  REGISTER_LIMIT      → "3/minute"    registration spam prevention
  CHAT_LIMIT          → "20/minute"   LLM call protection (expensive)
  TRANSACTION_LIMIT   → "30/minute"   write operation protection
  ANALYTICS_LIMIT     → "30/minute"   read-heavy analytics
  DEFAULT_LIMIT       → "60/minute"   catch-all
"""

import logging
from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from app.core.config import settings

logger = logging.getLogger("smart_inventory.rate_limit")


# Key functions

def get_client_ip(request: Request) -> str:
    """
    Extract client IP safely. Only trusts X-Forwarded-For / X-Real-IP when the
    direct peer IP belongs to settings.trusted_proxy_ips_list to prevent spoofing.
    """
    peer_ip = request.client.host if (request.client and request.client.host) else "127.0.0.1"
    trusted_proxies = settings.trusted_proxy_ips_list

    if trusted_proxies and (peer_ip in trusted_proxies or "*" in trusted_proxies):
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip.strip()

    return peer_ip


def get_user_id_or_ip(request: Request) -> str:
    """
    Rate limit key function for API endpoints:
    1. If Authorization header contains Bearer token (or cookie), extract user ID.
    2. Fall back to proxy-aware client IP address.
    """
    auth_header = request.headers.get("Authorization", "")
    token = None
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif request.cookies.get("access_token"):
        token = request.cookies.get("access_token")

    if token:
        try:
            from app.core.security import verify_access_token
            payload = verify_access_token(token)
            user_id = payload.get("sub")
            if user_id:
                return f"user:{user_id}"
        except Exception:
            pass

    return get_client_ip(request)


def _get_storage_uri() -> str:
    """
    Build a storage URI for slowapi.

    If REDIS_URL or Upstash REST credentials are set, this resolves to a Redis
    TCP/TLS connection string to share rate limits across worker processes or containers.
    Falls back to in-memory limiting otherwise.
    """
    uri = settings.redis_storage_uri
    if uri.startswith("redis://") or uri.startswith("rediss://"):
        # Mask the credentials for safe startup logging
        masked_url = uri.split("@")[-1] if "@" in uri else "Redis URL configured"
        logger.info("Rate limiter: Using shared Redis backend (%s)", masked_url)
        return uri
    
    logger.warning(
        "Rate limiter: Redis credentials not set — falling back to in-memory limiting (per-worker)"
    )
    return "memory://"


# Limiter instance

limiter = Limiter(
    key_func=get_user_id_or_ip,
    storage_uri=_get_storage_uri(),
    default_limits=[settings.RATE_LIMIT_DEFAULT],
    strategy="moving-window",           # accurate, no burst at window reset
)


# Pre-defined limit strings
# Import these in routes instead of hardcoding strings

AUTH_LIMIT         = settings.RATE_LIMIT_AUTH           # "5/minute"
REGISTER_LIMIT     = "3/minute"
CHAT_LIMIT         = "20/minute"
TRANSACTION_LIMIT  = "30/minute"
REQUISITION_LIMIT  = "20/minute"
ANALYTICS_LIMIT    = "30/minute"
REFRESH_LIMIT      = "10/minute"


# 429 error handler

def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """
    Custom 429 response with Retry-After header.

    Add to FastAPI app:
        from slowapi.errors import RateLimitExceeded
        app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    """
    retry_after = getattr(exc, "retry_after", 60)
    
    # Extract details for diagnostic logging
    ip = request.client.host if request.client else "unknown"
    path = request.url.path
    method = request.method
    
    user_info = ""
    user = getattr(request.state, "user", None)
    if user and hasattr(user, "username"):
        user_info = f" (user: {user.username})"
        
    logger.warning(
        "Rate limit exceeded: %s %s from IP %s%s. Retry after %d seconds.",
        method,
        path,
        ip,
        user_info,
        retry_after,
    )
    
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": str(retry_after)},
        content={
            "success": False,
            "error": "rate_limit_exceeded",
            "message": f"Too many requests. Please retry after {retry_after} seconds.",
            "retry_after": retry_after,
        },
    )

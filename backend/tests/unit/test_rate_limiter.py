"""
Rate limiter tests — slowapi rate limiting.
"""

from fastapi import Request
from slowapi.errors import RateLimitExceeded
from unittest.mock import Mock

from app.core.rate_limiter import limiter, rate_limit_handler


def test_rate_limiter_configuration_and_429_handler():
    """Verify limiter is configured and 429 response structure on limit exceed."""
    assert limiter is not None
    mock_request = Request(scope={"type": "http", "method": "GET", "path": "/test", "headers": []})
    mock_limit = Mock()
    mock_limit.error_message = "Rate limit exceeded"
    mock_limit.limit = Mock(limit="5/minute")

    response = rate_limit_handler(mock_request, RateLimitExceeded(mock_limit))
    assert response.status_code == 429
    assert b"rate limit" in response.body.lower() or b"too many" in response.body.lower()


def test_get_client_ip_ignores_spoofed_headers_from_untrusted_peer(monkeypatch):
    """Untrusted clients must not bypass rate limits by spoofing X-Forwarded-For."""
    from app.core.config import settings
    from app.core.rate_limiter import get_client_ip

    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "")
    req = Request(
        scope={
            "type": "http",
            "method": "GET",
            "path": "/api/auth/login",
            "client": ("203.0.113.5", 12345),
            "headers": [(b"x-forwarded-for", b"10.0.0.99")],
        }
    )
    assert get_client_ip(req) == "203.0.113.5"

    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.1")
    trusted_req = Request(
        scope={
            "type": "http",
            "method": "GET",
            "path": "/api/auth/login",
            "client": ("10.0.0.1", 12345),
            "headers": [(b"x-forwarded-for", b"198.51.100.42, 10.0.0.1")],
        }
    )
    assert get_client_ip(trusted_req) == "198.51.100.42"


def test_production_settings_rejects_weak_secret_and_sqlite():
    """Production validation must reject placeholder secrets, short keys, and SQLite."""
    import pytest
    from app.core.config import Settings

    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="dev-insecure-secret-key-32-chars-minimum-length",
            DATABASE_URL="postgresql://user:pass@localhost:5432/db",
        )

    with pytest.raises(ValueError, match="SQLite"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="a" * 48,
            DATABASE_URL="sqlite:///./prod.db",
        )

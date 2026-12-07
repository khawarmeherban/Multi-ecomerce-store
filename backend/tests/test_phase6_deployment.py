"""Phase 6 deployment readiness, production config validation, and monitoring middleware tests."""

from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402


def test_request_logging_headers_present() -> None:
    """Verify RequestLoggingMiddleware attaches X-Request-ID and timing headers."""
    client = TestClient(fastapi_app)
    resp = client.get("/", headers={"X-Request-ID": "req-smoke-001"})
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-ID") == "req-smoke-001"
    assert float(resp.headers.get("X-Process-Time-Ms", "-1")) >= 0


def test_production_settings_rejects_weak_jwt_or_debug() -> None:
    """Verify production mode refuses default/weak JWT secret or DEBUG=true."""
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            DEBUG=False,
            JWT_SECRET_KEY="dev-only-change-in-production-secret-key-32-chars",
        )

    with pytest.raises(ValueError, match="DEBUG"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            DEBUG=True,
            JWT_SECRET_KEY="a-very-strong-production-secret-key-with-over-32-chars",
        )

    valid_prod = Settings(
        _env_file=None,
        APP_ENV="production",
        DEBUG=False,
        JWT_SECRET_KEY="a-very-strong-production-secret-key-with-over-32-chars",
    )
    assert valid_prod.APP_ENV == "production"


def test_deployment_artifacts_exist() -> None:
    """Verify Dockerfiles, Nginx reverse proxy, Compose file, and production env template exist."""
    expected_files = [
        PROJECT_ROOT / "docker-compose.yml",
        BACKEND_DIR / "Dockerfile",
        BACKEND_DIR / "entrypoint.sh",
        BACKEND_DIR / ".env.production.example",
        PROJECT_ROOT / "frontend" / "Dockerfile",
        PROJECT_ROOT / "frontend" / "nginx.conf",
    ]
    for path in expected_files:
        assert path.exists(), f"Missing deployment artifact: {path}"

"""Pytest configuration for loading .env and adapting Docker hosts for local runs."""

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest


def _rewrite_docker_host(url: str, docker_host: str, local_port: str | None) -> str:
    """Replace a Docker Compose service hostname with 127.0.0.1 for host-side tests."""
    parsed = urlsplit(url)
    if parsed.hostname != docker_host:
        return url

    userinfo = ""
    if parsed.username is not None:
        userinfo = parsed.username
        if parsed.password is not None:
            userinfo = f"{userinfo}:{parsed.password}"
        userinfo = f"{userinfo}@"

    port = local_port or (str(parsed.port) if parsed.port else "")
    netloc = f"{userinfo}127.0.0.1:{port}" if port else f"{userinfo}127.0.0.1"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def _configure_local_test_env() -> None:
    """Load .env when available and map Docker service names when outside Docker."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        try:
            from dotenv import load_dotenv

            load_dotenv(dotenv_path=env_path, override=False)
        except ImportError:
            pass

    if Path("/.dockerenv").exists():
        return

    if os.getenv("POSTGRES_HOST") == "postgres":
        os.environ["POSTGRES_HOST"] = "127.0.0.1"
    if os.getenv("DATABASE_URL"):
        os.environ["DATABASE_URL"] = _rewrite_docker_host(
            os.environ["DATABASE_URL"],
            docker_host="postgres",
            local_port=os.getenv("POSTGRES_PORT"),
        )

    if os.getenv("REDIS_HOST") == "redis":
        os.environ["REDIS_HOST"] = "127.0.0.1"
    if os.getenv("REDIS_URL"):
        os.environ["REDIS_URL"] = _rewrite_docker_host(
            os.environ["REDIS_URL"],
            docker_host="redis",
            local_port=os.getenv("REDIS_PORT"),
        )


_configure_local_test_env()


@pytest.fixture
def client():
    """Yield a FastAPI test client bound to the application under test."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client

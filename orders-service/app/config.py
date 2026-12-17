"""Configuration and secrets of the Orders API.

Non-sensitive settings come from environment variables (.env).
Secrets come ONLY from files mounted by Docker Compose at /run/secrets/.
"""

import os
from pathlib import Path

SECRETS_DIR = Path(os.getenv("SECRETS_DIR", "/run/secrets"))


def read_secret(name: str) -> str:
    """Read a Docker secret; fail fast with an explicit message if absent."""
    path = SECRETS_DIR / name
    try:
        value = path.read_text().strip()
    except OSError as exc:
        raise RuntimeError(
            f"Secret '{name}' is not mounted at {path} - refusing to start."
        ) from exc
    if not value:
        raise RuntimeError(f"Secret '{name}' at {path} is empty - refusing to start.")
    return value


# --- non-sensitive configuration ------------------------------------------
POSTGRES_USER = os.getenv("POSTGRES_USER", "orders")
POSTGRES_DB = os.getenv("POSTGRES_DB", "orders")
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "postgres")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))

FORECAST_URL = os.getenv("FORECAST_URL", "http://forecast-api:8001")
FORECAST_TIMEOUT = float(os.getenv("FORECAST_TIMEOUT", "3.0"))

ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
JWT_ALGORITHM = "HS256"

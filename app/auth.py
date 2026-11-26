import secrets

from fastapi import Header, HTTPException

from app.config import API_KEY


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if x_api_key is None or not secrets.compare_digest(x_api_key.encode(), API_KEY.encode()):
        raise HTTPException(status_code=401, detail="Missing or invalid X-API-Key header")

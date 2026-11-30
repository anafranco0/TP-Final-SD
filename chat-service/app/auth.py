from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import current_app, g, jsonify, request


class AuthError(Exception):
    """Raised when JWT authentication fails."""


def generate_jwt_token(
    user_id: int | str,
    username: str,
    secret: str,
    expires_in_seconds: int = 3600,
) -> str:
    """Generate an HS256 JWT matching the Parte A authentication contract."""
    now = datetime.now(timezone.utc)
    payload = {
        "user_id": user_id,
        "username": username,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in_seconds),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_jwt_token(token: str, secret: str) -> dict[str, str]:
    """Validate an HS256 JWT and extract normalized user_id and username."""
    if not token or not isinstance(token, str):
        raise AuthError("Token ausente ou inválido.")

    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Token expirado.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError("Token inválido.") from exc

    raw_user_id = payload.get("user_id")
    if isinstance(raw_user_id, bool) or raw_user_id is None:
        raise AuthError("Claim obrigatória 'user_id' ausente ou inválida.")

    if isinstance(raw_user_id, int):
        user_id = str(raw_user_id)
    elif isinstance(raw_user_id, str) and raw_user_id.strip():
        user_id = raw_user_id.strip()
    else:
        raise AuthError("Claim obrigatória 'user_id' ausente ou inválida.")

    raw_username = payload.get("username")
    if not isinstance(raw_username, str) or not raw_username.strip():
        raise AuthError("Claim obrigatória 'username' ausente ou inválida.")

    return {
        "user_id": user_id,
        "username": raw_username.strip(),
    }


def extract_bearer_token(auth_header: str | None) -> str | None:
    """Extract bearer token from an Authorization header."""
    if not auth_header:
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def jwt_required(fn):
    """Protect REST routes using Authorization: Bearer <token>."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = extract_bearer_token(request.headers.get("Authorization"))
        if not token:
            return jsonify({"error": "Token de autenticação não fornecido."}), 401

        try:
            user = decode_jwt_token(token, current_app.config["JWT_SECRET"])
        except AuthError as exc:
            return jsonify({"error": str(exc)}), 401

        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper

"""A stand-in for Supabase sign-in that issues real HS256 tokens. Test only.

The API under test verifies them with its normal verifier (hs256 is refused outside dev and test).
Every email signs in; the part before "@" picks the scenario.
"""

import base64
import json
import time
import uuid
from collections.abc import Callable
from typing import Any

import jwt
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

SECRET = "e2e-only-secret-that-is-long-enough-for-hs256"  # noqa: S105 - test server only


def user_id(email: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"e2e:{email}"))


def _session(issuer: str, email: str) -> dict[str, Any]:
    now = int(time.time())
    uid = user_id(email)
    token = jwt.encode(
        {
            "sub": uid,
            "email": email,
            "aud": "authenticated",
            "iss": issuer,
            "role": "authenticated",
            "iat": now,
            "exp": now + 3600,
        },
        SECRET,
        algorithm="HS256",
    )
    user = {
        "id": uid,
        "email": email,
        "aud": "authenticated",
        "role": "authenticated",
        "email_confirmed_at": "2026-12-01T00:00:00Z",
        "app_metadata": {},
        "user_metadata": {},
        "identities": [{"id": uid}],
        "created_at": "2026-12-01T00:00:00Z",
    }
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": 3600,
        "expires_at": now + 3600,
        "refresh_token": "refresh." + base64.urlsafe_b64encode(email.encode()).decode(),
        "user": user,
    }


def auth_router(issuer: str, on_sign_in: Callable[[str, str], None]) -> APIRouter:
    router = APIRouter(prefix="/auth/v1")

    @router.post("/token")
    async def token(request: Request, grant_type: str = "password") -> JSONResponse:
        body = json.loads(await request.body() or b"{}")
        if grant_type == "password":
            email = str(body.get("email", ""))
        else:
            raw = str(body.get("refresh_token", "")).split(".", 1)[-1]
            email = base64.urlsafe_b64decode(raw.encode()).decode()
        on_sign_in(user_id(email), email)
        return JSONResponse(_session(issuer, email))

    @router.get("/user")
    async def user(request: Request) -> JSONResponse:
        bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
        try:
            claims = jwt.decode(bearer, SECRET, algorithms=["HS256"], audience="authenticated")
        except jwt.PyJWTError:
            return JSONResponse({"error_code": "bad_jwt"}, status_code=401)
        return JSONResponse(_session(issuer, claims["email"])["user"])

    @router.post("/logout")
    async def logout() -> JSONResponse:
        return JSONResponse({})

    return router

"""Who is calling. Every call carries the user's access token (Authorization: Bearer <jwt>).

Live: a Supabase token, checked against the project's JWKS (ES256/RS256), or SUPABASE_JWT_SECRET (HS256, older
projects), or by asking Supabase Auth (GET /auth/v1/user).
Local development (DEV_AUTH=true, no Supabase): the backend signs demo users in itself and checks its own HS256 tokens.

`current_me` then loads the person's profile and organization from the database. Every rule in app/services starts
from this: which org you belong to and whether you're an organizer or a sponsor.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from functools import lru_cache

import httpx
import jwt
from fastapi import Header, HTTPException

from . import db
from .config import settings


@dataclass(frozen=True)
class User:
    id: str
    token: str
    email: str = ""
    name: str = ""          # from the sign-in provider (e.g. Google's full name), used to prefill set-up


def _name_from(meta: dict | None) -> str:
    meta = meta or {}
    return str(meta.get("full_name") or meta.get("name") or "").strip()[:120]


@dataclass(frozen=True)
class Me:
    user_id: str
    org_id: str
    role: str          # organizer | sponsor
    name: str
    email: str
    token: str = ""

    @property
    def is_sponsor(self) -> bool:
        return self.role == "sponsor"


@lru_cache(maxsize=1)
def _jwks() -> jwt.PyJWKClient | None:
    if not settings.supabase_url:
        return None
    return jwt.PyJWKClient(f"{settings.supabase_url}/auth/v1/.well-known/jwks.json", cache_keys=True, lifespan=600)


async def _ask_supabase(token: str) -> dict | None:
    if not settings.supabase_url:
        return None
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(f"{settings.supabase_url}/auth/v1/user", headers={"Authorization": f"Bearer {token}", "apikey": settings.supabase_anon_key})
    return r.json() if r.status_code == 200 else None


def dev_token(user_id: str, email: str, hours: int = 12) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user_id, "email": email, "role": "authenticated", "aud": "authenticated", "iss": "roksponsor-dev",
                       "iat": now, "exp": now + hours * 3600}, settings.dev_jwt_secret, algorithm="HS256")


_seen: dict[str, tuple[float, "User"]] = {}   # token → (checked until, user): a checked sign-in is reused for a minute


async def verify_token(token: str) -> User:
    hit = _seen.get(token)
    if hit and hit[0] > time.time():
        return hit[1]
    user = await _verify(token)
    if len(_seen) > 2000:
        _seen.clear()
    exp = jwt.decode(token, options={"verify_signature": False}).get("exp", 0)
    _seen[token] = (min(time.time() + 60, exp or time.time() + 60), user)
    return user


async def _verify(token: str) -> User:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise HTTPException(401, "Sign in again: your session token isn't valid.")
    claims = None
    try:
        if settings.dev_auth and header.get("alg") == "HS256" and jwt.decode(token, options={"verify_signature": False}).get("iss") == "roksponsor-dev":
            claims = jwt.decode(token, settings.dev_jwt_secret, algorithms=["HS256"], audience="authenticated")
        elif header.get("alg") == "HS256" and settings.supabase_jwt_secret:
            claims = jwt.decode(token, settings.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated")
        elif header.get("alg") in ("ES256", "RS256") and _jwks():
            key = _jwks().get_signing_key_from_jwt(token)
            claims = jwt.decode(token, key.key, algorithms=[header["alg"]], audience="authenticated")
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Your session has expired. Sign in again.")
    except jwt.PyJWTError:
        claims = None
    if claims is None:
        u = await _ask_supabase(token)
        if not u or not u.get("id"):
            raise HTTPException(401, "Sign in again: your session isn't valid.")
        return User(id=u["id"], token=token, email=u.get("email", ""), name=_name_from(u.get("user_metadata")))
    if claims.get("role") != "authenticated" or not claims.get("sub"):
        raise HTTPException(401, "Sign in first.")
    return User(id=claims["sub"], token=token, email=claims.get("email", ""), name=_name_from(claims.get("user_metadata")))


async def current_user(authorization: str = Header(default="")) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Sign in first.")
    return await verify_token(authorization[7:].strip())


_profiles: dict[str, tuple[float, dict]] = {}   # user id → (until, profile): organization and role rarely change


async def me_for(user: User) -> Me:
    hit = _profiles.get(user.id)
    p = hit[1] if hit and hit[0] > time.time() else None
    if p is None:
        p = await db.one("select id, org_id, role::text as role, name, email from profiles where id = %s", (user.id,))
        if p:
            if len(_profiles) > 2000:
                _profiles.clear()
            _profiles[user.id] = (time.time() + 30, p)
    if not p:
        raise HTTPException(403, "Your account has no organization yet. Sign up again, or ask us for help.")
    return Me(user_id=p["id"], org_id=p["org_id"], role=p["role"], name=p["name"], email=p["email"] or user.email, token=user.token)


def forget_profile(user_id: str) -> None:
    _profiles.pop(user_id, None)


async def current_me(authorization: str = Header(default="")) -> Me:
    return await me_for(await current_user(authorization))


async def optional_me(authorization: str = Header(default="")) -> Me | None:
    if not authorization.startswith("Bearer "):
        return None
    try:
        return await current_me(authorization)
    except HTTPException:
        return None

"""LinkedIn OAuth 2.0 helper for OpenExplee (approved scopes & API access only).

Strict compliance:
- Uses only explicit approved OAuth scopes (e.g., openid profile email) and
  official LinkedIn OAuth/OIDC endpoints.
- Never scrapes authenticated LinkedIn pages, reads browser cookies, or automates CAPTCHAs.
- Validates single-use CSRF OAuth state tokens with bounded TTL storage.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

LINKEDIN_AUTHORIZE_URL = "https://www.linkedin.com/oauth/v2/authorization"
LINKEDIN_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
LINKEDIN_USERINFO_URL = "https://api.linkedin.com/v2/userinfo"

DEFAULT_LINKEDIN_SCOPES = ("openid", "profile", "email")
_STATE_TTL_SECONDS = 600
_MAX_PENDING_STATES = 500
_PENDING_STATES: Dict[str, Dict[str, Any]] = {}


class LinkedInOAuthError(RuntimeError):
    """Structured error for LinkedIn OAuth configuration, permission, or token issues."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def resolve_linkedin_credentials(
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
    scopes: Optional[str] = None,
) -> Dict[str, Any]:
    cid = (client_id or os.environ.get("LINKEDIN_CLIENT_ID") or "").strip()
    csec = (client_secret or os.environ.get("LINKEDIN_CLIENT_SECRET") or "").strip()
    raw_scopes = (scopes or os.environ.get("LINKEDIN_OAUTH_SCOPES") or " ".join(DEFAULT_LINKEDIN_SCOPES)).strip()
    scope_list = [s for s in raw_scopes.replace(",", " ").split() if s]
    return {
        "configured": bool(cid and csec),
        "client_id": cid,
        "client_secret": csec,
        "scopes": scope_list or list(DEFAULT_LINKEDIN_SCOPES),
    }


def _prune_expired_states(now: Optional[float] = None) -> None:
    ts = now if now is not None else time.time()
    expired = [k for k, v in _PENDING_STATES.items() if v["expires_at"] <= ts]
    for k in expired:
        _PENDING_STATES.pop(k, None)
    while len(_PENDING_STATES) >= _MAX_PENDING_STATES:
        oldest = next(iter(_PENDING_STATES), None)
        if not oldest:
            break
        _PENDING_STATES.pop(oldest, None)


def create_oauth_state(nonce: Optional[str] = None) -> Dict[str, str]:
    _prune_expired_states()
    state = secrets.token_urlsafe(32)
    raw_nonce = nonce or secrets.token_urlsafe(32)
    nonce_hash = hashlib.sha256(raw_nonce.encode("utf-8")).hexdigest()
    _PENDING_STATES[state] = {
        "nonce_hash": nonce_hash,
        "expires_at": time.time() + _STATE_TTL_SECONDS,
    }
    return {"state": state, "nonce": raw_nonce}


def consume_oauth_state(state: Optional[str], nonce: Optional[str] = None) -> bool:
    if not state:
        return False
    entry = _PENDING_STATES.pop(state, None)
    if not entry or entry["expires_at"] <= time.time():
        return False
    if nonce is not None:
        actual_hash = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
        return hmac.compare_digest(entry["nonce_hash"], actual_hash)
    return True


def build_linkedin_authorize_url(
    redirect_uri: str,
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
    scopes: Optional[str] = None,
    nonce: Optional[str] = None,
) -> Dict[str, Any]:
    creds = resolve_linkedin_credentials(client_id, client_secret, scopes)
    if not creds["configured"]:
        raise LinkedInOAuthError(
            "MISSING_CREDENTIALS",
            "LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET must be configured in Settings before connecting LinkedIn OAuth.",
            status_code=400,
        )
    pair = create_oauth_state(nonce=nonce)
    params = urlencode({
        "response_type": "code",
        "client_id": creds["client_id"],
        "redirect_uri": redirect_uri,
        "scope": " ".join(creds["scopes"]),
        "state": pair["state"],
    })
    return {
        "url": f"{LINKEDIN_AUTHORIZE_URL}?{params}",
        "state": pair["state"],
        "nonce": pair["nonce"],
        "scopes": creds["scopes"],
    }


async def exchange_code_for_token(
    code: str,
    redirect_uri: str,
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
    client: Any = None,
) -> Dict[str, Any]:
    creds = resolve_linkedin_credentials(client_id, client_secret)
    if not creds["configured"]:
        raise LinkedInOAuthError(
            "MISSING_CREDENTIALS",
            "LinkedIn OAuth credentials are not configured.",
            status_code=400,
        )

    owns_client = client is None
    if owns_client:
        import httpx
        client = httpx.AsyncClient(timeout=12.0)

    try:
        resp = await client.post(
            LINKEDIN_TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": creds["client_id"],
                "client_secret": creds["client_secret"],
            },
        )
    except Exception as exc:
        raise LinkedInOAuthError("NETWORK_ERROR", f"Unable to reach LinkedIn OAuth token endpoint: {exc}", status_code=502) from exc
    finally:
        if owns_client:
            await client.aclose()

    try:
        payload = resp.json()
    except Exception:
        payload = {}

    if resp.status_code >= 400 or not payload.get("access_token"):
        err_desc = payload.get("error_description") or payload.get("error") or f"HTTP {resp.status_code}"
        code_name = "PERMISSION_DENIED" if resp.status_code in (401, 403) else "TOKEN_EXCHANGE_FAILED"
        raise LinkedInOAuthError(code_name, f"LinkedIn token exchange failed: {err_desc}", status_code=resp.status_code if resp.status_code >= 400 else 400)

    raw_scope = str(payload.get("scope") or " ".join(creds["scopes"]))
    granted_scopes: List[str] = [s for s in raw_scope.replace(",", " ").split() if s]
    return {
        "access_token": str(payload["access_token"]),
        "expires_in": int(payload.get("expires_in") or 3600),
        "granted_scopes": granted_scopes,
    }


async def fetch_authorized_member_profile(
    access_token: str,
    granted_scopes: Optional[List[str]] = None,
    client: Any = None,
) -> Dict[str, Any]:
    """Fetches only OIDC profile info explicitly granted by OAuth scopes."""
    if not access_token:
        raise LinkedInOAuthError("NOT_CONNECTED", "LinkedIn OAuth session is not connected.", status_code=401)

    scopes_set = set(granted_scopes or [])
    if scopes_set and not ({"openid", "profile", "r_liteprofile"} & scopes_set):
        raise LinkedInOAuthError(
            "INSUFFICIENT_SCOPE",
            "Current LinkedIn OAuth token lacks approved profile scope (openid/profile).",
            status_code=403,
        )

    owns_client = client is None
    if owns_client:
        import httpx
        client = httpx.AsyncClient(timeout=12.0)

    try:
        resp = await client.get(
            LINKEDIN_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
    except Exception as exc:
        raise LinkedInOAuthError("NETWORK_ERROR", f"Unable to reach LinkedIn profile API: {exc}", status_code=502) from exc
    finally:
        if owns_client:
            await client.aclose()

    try:
        payload = resp.json()
    except Exception:
        payload = {}

    if resp.status_code in (401, 403):
        msg = payload.get("message") or "LinkedIn API permission denied for requested resource."
        raise LinkedInOAuthError("PERMISSION_DENIED", msg, status_code=resp.status_code)
    if resp.status_code >= 400:
        raise LinkedInOAuthError("UPSTREAM_ERROR", f"LinkedIn API error (HTTP {resp.status_code})", status_code=resp.status_code)

    return {
        "sub": str(payload.get("sub") or ""),
        "name": str(payload.get("name") or "").strip(),
        "given_name": str(payload.get("given_name") or "").strip(),
        "family_name": str(payload.get("family_name") or "").strip(),
        "email": str(payload.get("email") or "").strip() if "email" in (granted_scopes or ["email"]) else "",
        "source": "linkedin_oauth_api",
    }

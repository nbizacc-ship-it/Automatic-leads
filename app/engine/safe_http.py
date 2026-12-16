"""Redirect-validating HTTP GET helper for OpenExplee.

Never enables blind follow_redirects=True: validates the initial URL and every
redirect Location destination via validate_company_website_url() BEFORE issuing
the next network request.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional
from urllib.parse import urljoin

from app.engine.research_policy import DisallowedResearchUrlError, validate_company_website_url

if TYPE_CHECKING:
    import httpx

DEFAULT_MAX_REDIRECTS = 5
DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MB cap for tablet RAM safety
_REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}


async def safe_get(
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    max_bytes: int = DEFAULT_MAX_BYTES,
    client: Optional[Any] = None,
) -> "httpx.Response":
    """Performs an HTTP GET while validating the start URL and every redirect hop."""
    current_url = validate_company_website_url(url)
    owns_client = client is None
    if owns_client:
        import httpx
        active_client = httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            headers=headers,
        )
    else:
        active_client = client

    try:
        for _hop in range(max_redirects + 1):
            resp = await active_client.get(
                current_url,
                headers=headers if client is not None else None,
                follow_redirects=False,
            )
            if resp.status_code in _REDIRECT_STATUS_CODES:
                location = resp.headers.get("location")
                if not location:
                    return resp
                next_url = urljoin(current_url, location)
                current_url = validate_company_website_url(next_url)
                continue

            if len(resp.content) > max_bytes:
                raise ValueError(
                    f"Response from {current_url} exceeded maximum allowed size ({max_bytes} bytes)."
                )
            return resp

        raise DisallowedResearchUrlError(
            f"Too many redirects (>{max_redirects}) while fetching {url}."
        )
    finally:
        if owns_client:
            await active_client.aclose()

"""Android WebView scraper adapter for OpenExplee.

Bridges Chaquopy Python backend calls to Kotlin's AndroidPageRenderer (one hidden
WebView, sequential execution, finite timeout, max 4 internal subpages). Also
extracts canonical company URL and outbound LinkedIn links from company-site HTML
without ever navigating to or fetching LinkedIn URLs.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

from app.engine.research_policy import (
    validate_company_website_url,
    extract_canonical_url_from_html,
    extract_linkedin_links_from_html,
)

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
IGNORED_EMAIL_PATTERNS = (".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif", "sentry", "example", "wixpress")
SUBPAGE_KEYWORDS = (
    "about", "team", "leadership", "founder", "contact",
    "product", "feature", "pricing", "platform", "careers", "people",
)

RendererFn = Callable[[str, int], Any]
_registered_renderer: Optional[RendererFn] = None
_render_lock = asyncio.Lock()


def register_android_page_renderer(renderer: Optional[RendererFn]) -> None:
    """Registers the Kotlin AndroidPageRenderer callback at app startup."""
    global _registered_renderer
    _registered_renderer = renderer


def _clean_emails(raw_text: str) -> Set[str]:
    valid: Set[str] = set()
    for match in EMAIL_REGEX.findall(raw_text or ""):
        m_lower = match.lower()
        if not any(bad in m_lower for bad in IGNORED_EMAIL_PATTERNS):
            valid.add(m_lower)
    return valid


async def _invoke_renderer(url: str, timeout_ms: int = 15000) -> Optional[Dict[str, Any]]:
    if _registered_renderer is None:
        return None
    async with _render_lock:
        if hasattr(_registered_renderer, "renderPageJson"):
            result = _registered_renderer.renderPageJson(url, timeout_ms)
        else:
            result = _registered_renderer(url, timeout_ms)
        if asyncio.iscoroutine(result) or isinstance(result, Awaitable):
            result = await asyncio.wait_for(result, timeout=(timeout_ms / 1000.0) + 5.0)
        if not result:
            return None
        if isinstance(result, str):
            parsed = json.loads(result)
            return dict(parsed) if isinstance(parsed, dict) else None
        if hasattr(result, "entrySet"):
            return {str(entry.getKey()): entry.getValue() for entry in result.entrySet()}
        return dict(result)


def extract_company_intel_from_html(
    url: str,
    html: str,
    *,
    final_url: Optional[str] = None,
    crawler: str = "android_webview",
) -> Dict[str, Any]:
    """Parses rendered company-site HTML into OpenExplee's standard intel dictionary."""
    effective_url = validate_company_website_url(final_url or url)
    parsed = urlparse(effective_url)
    domain = parsed.netloc.replace("www.", "").lower()

    soup = BeautifulSoup(html or "", "html.parser")
    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    meta_desc = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    description = meta_desc["content"].strip() if meta_desc and meta_desc.get("content") else ""

    headlines: List[str] = []
    for h in soup.find_all(["h1", "h2", "h3"])[:8]:
        txt = h.get_text(strip=True)
        if txt and len(txt) > 3:
            headlines.append(txt)

    paragraphs = [p.get_text(strip=True) for p in soup.find_all(["p", "li"]) if len(p.get_text(strip=True)) > 20]
    content_summary = " ".join(paragraphs[:12])[:4500]
    found_emails = sorted(_clean_emails(html or ""))

    canonical_url = extract_canonical_url_from_html(html or "", effective_url)
    linkedin_links = extract_linkedin_links_from_html(html or "", effective_url)

    subpage_candidates: List[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(strip=True).lower()
        full_url = urljoin(effective_url, href)
        try:
            clean_sub = validate_company_website_url(full_url)
        except Exception:
            continue
        sub_parsed = urlparse(clean_sub)
        if sub_parsed.netloc.replace("www.", "").lower() == domain:
            if clean_sub != effective_url and clean_sub not in subpage_candidates:
                if any(kw in text or kw in sub_parsed.path.lower() for kw in SUBPAGE_KEYWORDS):
                    subpage_candidates.append(clean_sub)

    return {
        "domain": domain,
        "url": effective_url,
        "canonical_url": canonical_url,
        "title": title,
        "description": description,
        "headlines": headlines,
        "content_summary": content_summary,
        "found_emails": found_emails,
        "linkedin_profile_links": linkedin_links,
        "team_leads": [],
        "subpages": [],
        "_subpage_candidates": subpage_candidates[:4],
        "crawler": crawler,
    }


async def scrape_with_android_webview(url: str, max_depth: int = 1) -> Dict[str, Any]:
    """Renders a company website sequentially using Kotlin's AndroidPageRenderer."""
    clean_url = validate_company_website_url(url)
    rendered = await _invoke_renderer(clean_url, timeout_ms=15000)
    if not rendered or not rendered.get("html"):
        raise RuntimeError("Android WebView renderer unavailable or returned empty HTML.")

    intel = extract_company_intel_from_html(
        clean_url,
        rendered["html"],
        final_url=rendered.get("final_url") or clean_url,
        crawler="android_webview",
    )

    candidates = intel.pop("_subpage_candidates", [])
    emails: Set[str] = set(intel["found_emails"])
    linkedin_links: List[str] = list(intel["linkedin_profile_links"])

    if max_depth > 0 and candidates:
        for sub_url in candidates[:4]:
            try:
                sub_rendered = await _invoke_renderer(sub_url, timeout_ms=12000)
                if sub_rendered and sub_rendered.get("html"):
                    sub_intel = extract_company_intel_from_html(
                        sub_url,
                        sub_rendered["html"],
                        final_url=sub_rendered.get("final_url") or sub_url,
                        crawler="android_webview",
                    )
                    intel["subpages"].append(sub_intel["url"])
                    if sub_intel["content_summary"]:
                        intel["content_summary"] = (
                            intel["content_summary"]
                            + f"\n\n--- Subpage: {sub_intel['url']} ---\n"
                            + sub_intel["content_summary"][:1500]
                        )[:6500]
                    emails.update(sub_intel["found_emails"])
                    for lnk in sub_intel["linkedin_profile_links"]:
                        if lnk not in linkedin_links and len(linkedin_links) < 20:
                            linkedin_links.append(lnk)
            except Exception:
                continue

    intel["found_emails"] = sorted(emails)
    intel["linkedin_profile_links"] = linkedin_links
    return intel

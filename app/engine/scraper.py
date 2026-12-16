import os
import re
from typing import Dict, Any, List, Set
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

from app.engine.research_policy import (
    DisallowedResearchUrlError,
    extract_canonical_url_from_html,
    extract_linkedin_links_from_html,
    validate_company_website_url,
)
from app.engine.safe_http import safe_get

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

SUBPAGE_KEYWORDS = (
    "about",
    "team",
    "leadership",
    "founder",
    "contact",
    "product",
    "feature",
    "pricing",
    "platform",
    "careers",
    "people",
)

IGNORED_EMAIL_PATTERNS = (".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif", "sentry", "example", "wixpress")


def _clean_emails(raw_text: str) -> Set[str]:
    """Finds and filters valid email addresses from text or markup."""
    valid = set()
    for match in EMAIL_REGEX.findall(raw_text or ""):
        m_lower = match.lower()
        if not any(bad in m_lower for bad in IGNORED_EMAIL_PATTERNS):
            valid.add(m_lower)
    return valid


async def _scrape_crawl4ai(url: str, max_depth: int = 1) -> Dict[str, Any]:
    """
    Crawls a target website using Crawl4AI on desktop.
    Produces clean LLM-friendly markdown, metadata, contact emails, canonical URL,
    and outbound LinkedIn anchors (never fetched).
    """
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode

    url = validate_company_website_url(url)
    parsed = urlparse(url)
    domain = parsed.netloc.replace("www.", "")

    intel: Dict[str, Any] = {
        "domain": domain,
        "url": url,
        "canonical_url": None,
        "title": "",
        "description": "",
        "headlines": [],
        "content_summary": "",
        "found_emails": set(),
        "linkedin_profile_links": [],
        "team_leads": [],
        "subpages": [],
        "crawler": "crawl4ai",
    }

    config = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS,
        word_count_threshold=5,
        page_timeout=15000,
    )

    browser_config = BrowserConfig(browser_type="chromium", channel="chrome", headless=True)
    async with AsyncWebCrawler(config=browser_config, verbose=False) as crawler:
        result = await crawler.arun(url=url, config=config)

        if not result.success:
            raise RuntimeError(f"Crawl4AI failed for {url}: {result.error_message}")

        final_url = validate_company_website_url(getattr(result, "url", None) or url)
        intel["url"] = final_url

        if result.metadata:
            intel["title"] = (result.metadata.get("title") or "").strip()
            intel["description"] = (result.metadata.get("description") or "").strip()

        raw_md = result.markdown or ""
        intel["content_summary"] = raw_md[:4500]

        headlines = re.findall(r"^#{1,3}\s+(.+)$", raw_md, flags=re.MULTILINE)
        intel["headlines"] = [h.strip() for h in headlines if len(h.strip()) > 3][:8]

        intel["found_emails"].update(_clean_emails(raw_md))
        raw_html = getattr(result, "html", None) or result.cleaned_html or ""
        if raw_html:
            intel["found_emails"].update(_clean_emails(raw_html))
            intel["canonical_url"] = extract_canonical_url_from_html(raw_html, final_url)
            intel["linkedin_profile_links"] = extract_linkedin_links_from_html(raw_html, final_url)

        subpage_candidates: List[str] = []
        internal_links = result.links.get("internal", []) if result.links else []
        for link in internal_links:
            href = link.get("href") or ""
            link_text = (link.get("text") or "").lower()
            if not href.startswith("http"):
                href = urljoin(final_url, href)

            try:
                clean_sub = validate_company_website_url(href)
            except DisallowedResearchUrlError:
                continue

            dest_parsed = urlparse(clean_sub)
            if dest_parsed.netloc.replace("www.", "") == domain:
                href_clean = f"{dest_parsed.scheme}://{dest_parsed.netloc}{dest_parsed.path}"
                if href_clean != final_url and href_clean not in subpage_candidates:
                    if any(kw in link_text or kw in dest_parsed.path.lower() for kw in SUBPAGE_KEYWORDS):
                        subpage_candidates.append(href_clean)

        if max_depth > 0 and subpage_candidates:
            for sub_url in subpage_candidates[:4]:
                try:
                    sub_res = await crawler.arun(url=sub_url, config=config)
                    if sub_res.success:
                        intel["subpages"].append(sub_url)
                        sub_md = sub_res.markdown or ""
                        intel["content_summary"] += f"\n\n--- Subpage: {sub_url} ---\n" + sub_md[:2000]
                        intel["found_emails"].update(_clean_emails(sub_md))
                        sub_html = getattr(sub_res, "html", None) or sub_res.cleaned_html or ""
                        if sub_html:
                            intel["found_emails"].update(_clean_emails(sub_html))
                            for lnk in extract_linkedin_links_from_html(sub_html, sub_url):
                                if lnk not in intel["linkedin_profile_links"] and len(intel["linkedin_profile_links"]) < 20:
                                    intel["linkedin_profile_links"].append(lnk)
                except Exception:
                    pass

    intel["found_emails"] = sorted(list(intel["found_emails"]))
    return intel


async def _scrape_httpx_fallback(url: str, max_depth: int = 1) -> Dict[str, Any]:
    """
    Safe HTTP fallback using safe_get() (validating every redirect hop) + BeautifulSoup.
    """
    import httpx

    url = validate_company_website_url(url)
    parsed = urlparse(url)
    domain = parsed.netloc.replace("www.", "")

    intel: Dict[str, Any] = {
        "domain": domain,
        "url": url,
        "canonical_url": None,
        "title": "",
        "description": "",
        "headlines": [],
        "content_summary": "",
        "found_emails": set(),
        "linkedin_profile_links": [],
        "team_leads": [],
        "subpages": [],
        "crawler": "httpx_fallback",
    }

    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False, headers=DEFAULT_HEADERS) as client:
        resp = await safe_get(url, headers=DEFAULT_HEADERS, timeout=10.0, client=client)
        if resp.status_code >= 400:
            intel["error"] = f"HTTP {resp.status_code}"
            intel["found_emails"] = []
            return intel

        final_url = validate_company_website_url(str(resp.url))
        final_parsed = urlparse(final_url)
        intel["url"] = final_url
        intel["domain"] = final_parsed.netloc.replace("www.", "")

        soup = BeautifulSoup(resp.text, "html.parser")
        if soup.title and soup.title.string:
            intel["title"] = soup.title.string.strip()

        meta_desc = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
        if meta_desc and meta_desc.get("content"):
            intel["description"] = meta_desc["content"].strip()

        for h in soup.find_all(["h1", "h2"])[:6]:
            txt = h.get_text(strip=True)
            if txt and len(txt) > 5:
                intel["headlines"].append(txt)

        paragraphs = [p.get_text(strip=True) for p in soup.find_all("p") if len(p.get_text(strip=True)) > 20]
        intel["content_summary"] = " ".join(paragraphs[:8])[:2500]
        intel["found_emails"].update(_clean_emails(resp.text))
        intel["canonical_url"] = extract_canonical_url_from_html(resp.text, final_url)
        intel["linkedin_profile_links"] = extract_linkedin_links_from_html(resp.text, final_url)

        about_urls: List[str] = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            text = a.get_text(strip=True).lower()
            full_url = urljoin(final_url, href)
            try:
                clean_sub = validate_company_website_url(full_url)
            except DisallowedResearchUrlError:
                continue
            if urlparse(clean_sub).netloc == final_parsed.netloc:
                if any(kw in text or kw in href.lower() for kw in SUBPAGE_KEYWORDS):
                    if clean_sub not in about_urls and clean_sub != final_url:
                        about_urls.append(clean_sub)

        if max_depth > 0:
            for sub_url in about_urls[:4]:
                try:
                    sub_resp = await safe_get(sub_url, headers=DEFAULT_HEADERS, timeout=10.0, client=client)
                    if sub_resp.status_code == 200:
                        sub_soup = BeautifulSoup(sub_resp.text, "html.parser")
                        sub_text = " ".join([p.get_text(strip=True) for p in sub_soup.find_all(["p", "li"]) if len(p.get_text(strip=True)) > 20])
                        intel["content_summary"] += f"\n[{sub_url}]: {sub_text[:1500]}"
                        intel["subpages"].append(str(sub_resp.url))
                        intel["found_emails"].update(_clean_emails(sub_resp.text))
                        for lnk in extract_linkedin_links_from_html(sub_resp.text, str(sub_resp.url)):
                            if lnk not in intel["linkedin_profile_links"] and len(intel["linkedin_profile_links"]) < 20:
                                intel["linkedin_profile_links"].append(lnk)
                except DisallowedResearchUrlError:
                    continue
                except Exception:
                    pass

    intel["found_emails"] = sorted(list(intel["found_emails"]))
    return intel


def _is_android_runtime() -> bool:
    return os.environ.get("OPENEXPLEE_ANDROID", "").lower() in ("1", "true", "yes")


async def scrape_company_website(url: str, max_depth: int = 1) -> Dict[str, Any]:
    """
    Validates URL against Research Lab policy before any network I/O, then crawls:
    - Android: Android WebView renderer -> safe_get() HTTPX fallback
    - Desktop: Crawl4AI -> safe_get() HTTPX fallback
    """
    url = validate_company_website_url(url)

    if _is_android_runtime():
        try:
            from app.engine.android_webview_scraper import scrape_with_android_webview
            return await scrape_with_android_webview(url, max_depth=max_depth)
        except DisallowedResearchUrlError:
            raise
        except Exception as exc:
            print(f"[Scraper] Android WebView attempt on {url} encountered: {exc}. Falling back to safe HTTP.")
    else:
        try:
            return await _scrape_crawl4ai(url, max_depth=max_depth)
        except DisallowedResearchUrlError:
            raise
        except Exception as exc:
            print(f"[Scraper] Crawl4AI attempt on {url} encountered: {exc}. Falling back to safe HTTP.")

    try:
        return await _scrape_httpx_fallback(url, max_depth=max_depth)
    except DisallowedResearchUrlError:
        raise
    except Exception as e:
        return {
            "domain": urlparse(url).netloc.replace("www.", ""),
            "url": url,
            "canonical_url": None,
            "title": "",
            "description": "",
            "headlines": [],
            "content_summary": "",
            "found_emails": [],
            "linkedin_profile_links": [],
            "team_leads": [],
            "subpages": [],
            "error": str(e),
            "crawler": "failed",
        }


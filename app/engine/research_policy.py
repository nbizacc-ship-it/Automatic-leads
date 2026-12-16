"""URL policy, normalization, and HTML metadata helpers for OpenExplee Research Lab.

Enforces strict boundaries:
- Rejects LinkedIn URLs (including shortlinks) before any scraper, WebView, or HTTP client touches the network.
- Rejects non-HTTP(S) schemes, credentials in URLs, and loopback/private/metadata hosts.
- Extracts canonical company URLs and outbound LinkedIn links solely from company-site HTML
  without ever fetching the LinkedIn URLs.
"""

from __future__ import annotations

from html.parser import HTMLParser
import ipaddress
import re
from typing import List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse


class DisallowedResearchUrlError(ValueError):
    """Raised when a URL violates Research Lab safety or platform-boundary rules."""


_LINKEDIN_HOSTS = (
    "linkedin.com",
    "lnkd.in",
)

_TRACKING_QUERY_KEYS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "trk",
    "trkinfo",
    "original_referer",
    "lipi",
}

_LOCAL_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}


def _strip_port(netloc: str) -> str:
    host = netloc.strip().lower()
    if "@" in host:
        host = host.rsplit("@", 1)[-1]
    if host.startswith("["):
        # IPv6 bracketed host
        end = host.find("]")
        if end != -1:
            return host[1:end]
    if ":" in host:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def _base_domain(host: str) -> str:
    clean = host.lower().strip(".")
    if clean.startswith("www."):
        clean = clean[4:]
    return clean


def is_linkedin_url(url: str) -> bool:
    """Returns True for linkedin.com, *.linkedin.com, and lnkd.in URLs."""
    if not url:
        return False
    try:
        parsed = urlparse(url if "://" in url else f"https://{url}")
    except Exception:
        return False
    host = _strip_port(parsed.netloc)
    if not host:
        return False
    return any(host == d or host.endswith(f".{d}") for d in _LINKEDIN_HOSTS)


def is_private_or_local_host(host: str) -> bool:
    """Blocks loopback, private, link-local, metadata, and non-public IP/host targets."""
    if not host:
        return True
    h = host.lower().rstrip(".")
    if h in _LOCAL_HOSTNAMES or h.endswith(".local") or h.endswith(".internal") or h.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        # Not a literal IP; require at least one dot for public DNS names
        if "." not in h:
            return True
    return False


def normalize_company_url(raw_url: str) -> str:
    """Normalizes a user-supplied or canonical company website URL without changing its host."""
    candidate = (raw_url or "").strip()
    if not candidate:
        raise DisallowedResearchUrlError("Company website URL is required.")

    # Reject explicit non-HTTP(S) schemes before prepending https://
    scheme_match = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*):", candidate)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        if scheme not in ("http", "https"):
            raise DisallowedResearchUrlError(f"Unsupported URL scheme '{scheme}'. Only HTTP(S) is allowed.")
    else:
        candidate = f"https://{candidate}"

    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https"):
        raise DisallowedResearchUrlError("Only HTTP and HTTPS company website URLs are allowed.")
    if parsed.username or parsed.password:
        raise DisallowedResearchUrlError("URLs containing embedded credentials are not allowed.")
    if not parsed.netloc:
        raise DisallowedResearchUrlError("Invalid company website URL: missing host.")

    host = _strip_port(parsed.netloc)
    if not host or any(c.isspace() for c in host):
        raise DisallowedResearchUrlError("Invalid company website hostname.")

    # Rebuild clean netloc preserving explicit valid port if any
    port_part = ""
    raw_netloc = parsed.netloc.lower()
    if ":" in raw_netloc and not raw_netloc.endswith("]"):
        maybe_port = raw_netloc.rsplit(":", 1)[-1]
        if maybe_port.isdigit():
            port_num = int(maybe_port)
            if not (1 <= port_num <= 65535):
                raise DisallowedResearchUrlError("Invalid port number in URL.")
            if not ((parsed.scheme.lower() == "http" and port_num == 80) or (parsed.scheme.lower() == "https" and port_num == 443)):
                port_part = f":{port_num}"

    clean_netloc = f"[{host}]{port_part}" if ":" in host else f"{host}{port_part}"
    path = parsed.path or "/"
    return urlunparse((parsed.scheme.lower(), clean_netloc, path, "", parsed.query, ""))


def validate_company_website_url(raw_url: str) -> str:
    """Validates and normalizes a company website URL, rejecting LinkedIn and local targets."""
    normalized = normalize_company_url(raw_url)
    host = _strip_port(urlparse(normalized).netloc)

    if is_linkedin_url(normalized):
        raise DisallowedResearchUrlError(
            "LinkedIn URLs cannot be scraped. Open LinkedIn externally for manual review."
        )
    if is_private_or_local_host(host):
        raise DisallowedResearchUrlError(
            f"Local, private, or internal host '{host}' is not allowed for website research."
        )
    return normalized


class _HtmlLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: List[str] = []
        self.canonical: Optional[str] = None
        self.og_url: Optional[str] = None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs if k}
        t = tag.lower()
        if t == "a":
            href = attr_map.get("href", "")
            if href:
                self.anchors.append(href)
        elif t == "link":
            rel = attr_map.get("rel", "").lower().split()
            href = attr_map.get("href", "")
            if "canonical" in rel and href and not self.canonical:
                self.canonical = href
        elif t == "meta":
            prop = attr_map.get("property", "").lower()
            content = attr_map.get("content", "")
            if prop == "og:url" and content and not self.og_url:
                self.og_url = content


def extract_canonical_url_from_html(html: str, page_url: str) -> Optional[str]:
    """Extracts a validated canonical URL declared by the company's own HTML page."""
    if not html:
        return None
    parser = _HtmlLinkParser()
    try:
        parser.feed(html)
    except Exception:
        return None

    candidate = parser.canonical or parser.og_url
    if not candidate:
        return None

    resolved = urljoin(page_url, candidate)
    try:
        validated = validate_company_website_url(resolved)
    except DisallowedResearchUrlError:
        return None

    page_domain = _base_domain(_strip_port(urlparse(page_url).netloc))
    canon_domain = _base_domain(_strip_port(urlparse(validated).netloc))
    if canon_domain == page_domain or canon_domain.endswith(f".{page_domain}") or page_domain.endswith(f".{canon_domain}"):
        return validated
    return None


def _clean_linkedin_href(raw_url: str) -> Optional[str]:
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if not is_linkedin_url(raw_url):
        return None
    path = parsed.path.rstrip("/")
    if not path or path == "/":
        return None
    # Keep only standard profile/company paths and strip tracking parameters
    if not any(seg in path.lower() for seg in ("/in/", "/company/", "/pub/", "/school/")):
        return None
    clean_query = urlencode(
        [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in _TRACKING_QUERY_KEYS]
    )
    return urlunparse(("https", parsed.netloc.lower(), path, "", clean_query, ""))


def extract_linkedin_links_from_html(html: str, base_url: str, max_links: int = 20) -> List[str]:
    """Finds outbound LinkedIn links published on a company's website without fetching them."""
    if not html:
        return []
    parser = _HtmlLinkParser()
    try:
        parser.feed(html)
    except Exception:
        return []

    seen = set()
    links: List[str] = []
    for href in parser.anchors:
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        resolved = urljoin(base_url, href)
        cleaned = _clean_linkedin_href(resolved)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            links.append(cleaned)
            if len(links) >= max_links:
                break
    return links

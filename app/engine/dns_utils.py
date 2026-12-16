from __future__ import annotations

import asyncio
from typing import Any, List
from urllib.parse import urlparse

import dns.resolver
import httpx

FALLBACK_NAMESERVERS = ["1.1.1.1", "8.8.8.8", "9.9.9.9"]


def normalize_domain_input(raw: str) -> str:
    """Extracts a clean domain name from a bare domain, URL, or email address."""
    value = (raw or "").strip().lower()
    if not value:
        return ""
    if "://" in value:
        parsed = urlparse(value)
        value = parsed.netloc or parsed.path
    else:
        value = value.split("/", 1)[0]
    if "@" in value:
        value = value.rsplit("@", 1)[-1]
    value = value.split(":", 1)[0].strip().strip(".")
    if value.startswith("www."):
        value = value[4:]
    return value


def get_dns_resolver() -> dns.resolver.Resolver:
    """Returns a dnspython resolver that works even on Android where /etc/resolv.conf is absent."""
    try:
        resolver = dns.resolver.Resolver(configure=True)
        if not resolver.nameservers:
            resolver.nameservers = list(FALLBACK_NAMESERVERS)
    except Exception:
        resolver = dns.resolver.Resolver(configure=False)
        resolver.nameservers = list(FALLBACK_NAMESERVERS)
    resolver.timeout = 4.0
    resolver.lifetime = 5.0
    return resolver


async def _query_doh_json(name: str, rdtype: str) -> List[Any]:
    url = "https://dns.google/resolve"
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.get(url, params={"name": name, "type": rdtype})
        if resp.status_code != 200:
            return []
        data = resp.json()
        return list(data.get("Answer") or [])


async def query_mx_hosts(domain: str) -> List[str]:
    """Resolves MX exchange hostnames sorted by preference, with DoH fallback for Android networks."""
    clean = normalize_domain_input(domain)
    if not clean:
        return []

    loop = asyncio.get_running_loop()
    try:
        def _resolve_mx() -> List[str]:
            resolver = get_dns_resolver()
            answers = resolver.resolve(clean, "MX")
            records = sorted(answers, key=lambda r: r.preference)
            return [str(r.exchange).rstrip(".") for r in records]

        hosts = await loop.run_in_executor(None, _resolve_mx)
        if hosts:
            return hosts
    except Exception:
        pass

    try:
        answers = await _query_doh_json(clean, "MX")
        parsed = []
        for ans in answers:
            if ans.get("type") == 15 and ans.get("data"):
                parts = str(ans["data"]).split(None, 1)
                if len(parts) == 2 and parts[0].isdigit():
                    parsed.append((int(parts[0]), parts[1].rstrip(".")))
        parsed.sort(key=lambda item: item[0])
        return [host for _, host in parsed]
    except Exception:
        return []


async def query_txt_records(domain: str) -> List[str]:
    """Resolves TXT record strings, with DoH fallback when local UDP DNS is unavailable."""
    clean = normalize_domain_input(domain)
    if not clean:
        return []

    loop = asyncio.get_running_loop()
    try:
        def _resolve_txt() -> List[str]:
            resolver = get_dns_resolver()
            answers = resolver.resolve(clean, "TXT")
            out: List[str] = []
            for rdata in answers:
                txt = "".join(
                    part.decode("utf-8", errors="ignore") if isinstance(part, bytes) else str(part)
                    for part in rdata.strings
                )
                out.append(txt)
            return out

        records = await loop.run_in_executor(None, _resolve_txt)
        if records:
            return records
    except Exception:
        pass

    try:
        answers = await _query_doh_json(clean, "TXT")
        out: List[str] = []
        for ans in answers:
            if ans.get("type") == 16 and ans.get("data"):
                txt = str(ans["data"]).strip().strip('"').replace('" "', "")
                out.append(txt)
        return out
    except Exception:
        return []

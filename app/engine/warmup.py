from typing import Dict, Any
from app.database import get_db_connection
from app.engine.dns_utils import (
    normalize_domain_input,
    query_mx_hosts,
    query_txt_records,
)

CONSUMER_WEBMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com",
    "live.com", "yahoo.com", "icloud.com",
}


async def check_domain_dns_health(domain: str) -> Dict[str, Any]:
    """
    Audits domain DNS records (SPF, DMARC, MX) to ensure cold outreach deliverability.
    Accepts a bare domain, URL, or email address and extracts the domain automatically.
    """
    clean_domain = normalize_domain_input(domain)
    report: Dict[str, Any] = {
        "domain": clean_domain,
        "has_mx": False,
        "has_spf": False,
        "has_dmarc": False,
        "spf_record": None,
        "dmarc_record": None,
        "score": 0,
        "recommendations": [],
    }

    if not clean_domain or "." not in clean_domain:
        report["recommendations"].append("Enter a valid domain name such as tryyourcompany.com.")
        return report

    # 1. Check MX
    mx_hosts = await query_mx_hosts(clean_domain)
    if mx_hosts:
        report["has_mx"] = True
        report["score"] += 25
    else:
        report["recommendations"].append("Missing MX records: Domain cannot receive email or bounces.")

    # 2. Check SPF (TXT records on root domain)
    txt_records = await query_txt_records(clean_domain)
    for txt_string in txt_records:
        if "v=spf1" in txt_string.lower():
            report["has_spf"] = True
            report["spf_record"] = txt_string
            report["score"] += 35
            break
    if not report["has_spf"]:
        report["recommendations"].append(
            "Missing SPF record: Add 'v=spf1 include:_spf.google.com ~all' (or your host SPF)."
        )

    # 3. Check DMARC (TXT record on _dmarc.domain)
    dmarc_records = await query_txt_records(f"_dmarc.{clean_domain}")
    for txt_string in dmarc_records:
        if "v=dmarc1" in txt_string.lower():
            report["has_dmarc"] = True
            report["dmarc_record"] = txt_string
            report["score"] += 40
            break
    if not report["has_dmarc"]:
        report["recommendations"].append(
            "Missing DMARC: Add TXT record at _dmarc." + clean_domain + " with 'v=DMARC1; p=none; sp=none;'"
        )

    if clean_domain in CONSUMER_WEBMAIL_DOMAINS:
        report["recommendations"].append(
            f"Note: {clean_domain} is a shared consumer webmail domain managed by its provider; "
            "you cannot edit its DNS records, and high-volume cold outreach works best on your own secondary domain."
        )

    return report


async def simulate_warmup_tick(inbox_id: int) -> Dict[str, Any]:
    """
    Logs an automated warmup interaction tick to maintain inbox sending velocity.
    """
    conn = await get_db_connection()
    async with conn.cursor() as cursor:
        await cursor.execute("SELECT email, health_score FROM inboxes WHERE id = ?", (inbox_id,))
        row = await cursor.fetchone()
        if not row:
            await conn.close()
            return {"error": "Inbox not found"}

        email = row[0]
        current_health = row[1] or 100

        await cursor.execute("""
            INSERT INTO warmup_logs (inbox_id, action, peer_address, status)
            VALUES (?, 'warmup_exchange', 'warmup-peer@openexplee.internal', 'completed')
        """, (inbox_id,))

        new_health = min(100, current_health + 1)
        await cursor.execute("UPDATE inboxes SET health_score = ? WHERE id = ?", (new_health, inbox_id))

        await conn.commit()
        await conn.close()

    return {"inbox_email": email, "action": "warmup_exchange", "status": "completed", "health_score": new_health}

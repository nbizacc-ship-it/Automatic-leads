"""Lead quality rules. A lead that fails here is never written to, and a lead mid-sequence is stopped."""
import re
from typing import Optional

ROLE_LOCALS = {
    "support", "help", "info", "hello", "contact", "sales", "press", "media", "abuse", "privacy", "legal",
    "admin", "billing", "security", "team", "office", "enquiries", "inquiries", "service", "feedback",
    "webmaster", "postmaster", "marketing", "partnerships", "partners", "models", "lawschools", "cso",
}
ROLE_PARTS = re.compile(r"(no-?reply|donotreply|abuse|support|relations|service|information|accountholder|wealth|press|helpdesk)")
HIRING_LOCALS = {"careers", "jobs", "hr", "recruiting", "recruitment", "talent", "hiring"}
BIG_DOMAINS = {"walmart.com", "bankofamerica.com", "wellsfargo.com", "merck.com", "optum.com", "adweek.com"}


def blocker(email: str, domain: str, title: str, campaign_name: str = "") -> Optional[str]:
    """Why this lead must not be written to, or None."""
    local = (email or "").split("@")[0].lower()
    dom = (domain or (email or "").split("@")[-1]).lower()
    hiring_ok = "findmyfuture" in (campaign_name or "").lower()
    if local in HIRING_LOCALS:
        if not hiring_ok:
            return "hiring inbox in a campaign that is not about hiring"
    elif local in ROLE_LOCALS or ROLE_PARTS.search(local):
        return f"role inbox ({local}@): no named person reads it"
    if dom in BIG_DOMAINS or dom.endswith(".gov") or ".gov." in dom or dom.endswith(".mil"):
        return f"{dom} is a government or mega-corp inbox, not a buyer"
    t = (title or "").strip()
    if len(t) > 60 or len(t.split()) > 8:
        return "job title is a headline, not a role (bad scrape)"
    return None

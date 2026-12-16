"""Research Lab API endpoints for OpenExplee.

Strict platform & privacy boundaries:
- Rejects LinkedIn and private/local URLs before network I/O on generic scraping.
- Routes LinkedIn account access exclusively through OAuth 2.0 with approved scopes.
- Persists only company-website-origin fields, lead links,
  review metadata, and user-authored notes with explicit provenance.
- Draft campaign plan endpoint is strictly preview-only (never inserts campaigns
  or sends emails).
"""

from __future__ import annotations

import html as html_lib
import json
import os
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from fastapi import APIRouter, Cookie, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.database import get_db_connection
from app.engine.linkedin_oauth import (
    LinkedInOAuthError,
    build_linkedin_authorize_url,
    consume_oauth_state,
    exchange_code_for_token,
    fetch_authorized_member_profile,
    resolve_linkedin_credentials,
)
from app.engine.llm import call_llm_json
from app.engine.research_policy import (
    DisallowedResearchUrlError,
    validate_company_website_url,
)
from app.engine.scraper import scrape_company_website

router = APIRouter(prefix="/api/research", tags=["research"])
linkedin_oauth_router = APIRouter(tags=["linkedin-oauth"])

MAX_PLAN_RECORDS = 10
MAX_NOTE_LENGTH = 2000


class WebsiteResearchRequest(BaseModel):
    url: str = Field(..., min_length=3, max_length=2048)
    source_type: str = Field(default="company_website", max_length=64)
    lead_id: Optional[int] = Field(default=None, ge=1)
    lead_label: Optional[str] = Field(default=None, max_length=200)
    user_confirmed_url: bool = True
    max_depth: int = Field(default=1, ge=0, le=1)


class LinkedInNotesUpdate(BaseModel):
    manual_linkedin_notes: str = Field(default="", max_length=MAX_NOTE_LENGTH)
    lead_id: Optional[int] = Field(default=None, ge=1)
    lead_label: Optional[str] = Field(default=None, max_length=200)


class ReviewStatusUpdate(BaseModel):
    review_status: str = Field(..., min_length=1, max_length=32)


class ResearchPlanRequest(BaseModel):
    record_ids: List[int] = Field(...)
    value_proposition: str = Field(..., min_length=3, max_length=2000)
    product_name: Optional[str] = Field(default=None, max_length=200)
    require_reviewed: bool = Field(default=False)


def _format_record(row: Any) -> Dict[str, Any]:
    d = dict(row)
    try:
        found_emails = json.loads(d.pop("found_emails_json", "[]") or "[]")
    except Exception:
        found_emails = []
    try:
        linkedin_links = json.loads(d.pop("linkedin_links_json", "[]") or "[]")
    except Exception:
        linkedin_links = []
    try:
        provenance = json.loads(d.pop("provenance_json", "{}") or "{}")
    except Exception:
        provenance = {}

    return {
        "id": d["id"],
        "source_type": d.get("source_type") or "company_website",
        "canonical_website_url": d["canonical_website_url"],
        "website_domain": d["website_domain"],
        "website_title": d.get("website_title") or "",
        "description": d.get("description") or "",
        "content_summary": d.get("content_summary") or "",
        "found_emails": found_emails if isinstance(found_emails, list) else [],
        "linkedin_links": linkedin_links if isinstance(linkedin_links, list) else [],
        "manual_linkedin_notes": d.get("manual_linkedin_notes") or "",
        "lead_id": d.get("lead_id"),
        "lead_label": d.get("lead_label") or "",
        "review_status": d.get("review_status") or "pending_review",
        "reviewed_at": d.get("reviewed_at"),
        "provenance": provenance if isinstance(provenance, dict) else {},
        "created_at": d.get("created_at"),
        "updated_at": d.get("updated_at"),
    }


def _resolve_linkedin_redirect_uri(request: Optional[Request] = None) -> str:
    if settings.linkedin_redirect_uri:
        return settings.linkedin_redirect_uri.strip().rstrip("/")
    app_url = os.environ.get("APP_URL", "").strip().rstrip("/")
    if app_url and app_url != "MY_APP_URL":
        return f"{app_url}/auth/callback"
    if request is not None:
        base = str(request.base_url).rstrip("/")
        return f"{base}/auth/callback"
    return f"http://127.0.0.1:{settings.port}/auth/callback"


@router.get("/integrations/status")
async def get_integrations_status():
    """Returns non-secret availability & permission status for LinkedIn OAuth."""
    li_creds = resolve_linkedin_credentials(
        settings.linkedin_client_id,
        settings.linkedin_client_secret,
        settings.linkedin_oauth_scopes,
    )

    linkedin_connected = False
    linkedin_scopes: List[str] = []
    linkedin_profile: Optional[Dict[str, Any]] = None
    permission_error: Optional[str] = None

    conn = await get_db_connection()
    try:
        cur = await conn.execute(
            "SELECT access_token, scopes, profile_json FROM integration_tokens WHERE provider = 'linkedin'"
        )
        row = await cur.fetchone()
        if row and row["access_token"]:
            linkedin_connected = True
            linkedin_scopes = [s for s in str(row["scopes"] or "").split() if s]
            try:
                stored_profile = json.loads(row["profile_json"] or "{}")
                if isinstance(stored_profile, dict) and stored_profile:
                    linkedin_profile = stored_profile
            except Exception:
                linkedin_profile = None
    finally:
        await conn.close()

    return {
        "linkedin": {
            "configured": li_creds["configured"],
            "connected": linkedin_connected,
            "requested_scopes": li_creds["scopes"],
            "granted_scopes": linkedin_scopes,
            "authorized_profile": linkedin_profile,
            "permission_error": permission_error,
            "scraping_blocked": True,
        },
    }


@router.post("/website")
async def research_company_website(req: WebsiteResearchRequest):
    """Researches one user-confirmed company website and stores website-origin intel."""
    if not req.user_confirmed_url:
        raise HTTPException(
            status_code=400,
            detail="Explicit user confirmation of the company website URL is required before research.",
        )

    try:
        validated_url = validate_company_website_url(req.url)
    except DisallowedResearchUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        intel = await scrape_company_website(validated_url, max_depth=req.max_depth)
    except DisallowedResearchUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if intel.get("error") and not intel.get("content_summary") and not intel.get("title"):
        raise HTTPException(
            status_code=502,
            detail=f"Company website could not be extracted ({intel['error']}). Complete any manual review in the browser instead.",
        )

    page_canonical = intel.get("canonical_url")
    if page_canonical:
        canonical_url = page_canonical
        canonical_origin = "company_website"
    else:
        canonical_url = intel.get("url") or validated_url
        canonical_origin = "user_confirmed_url"

    parsed = urlparse(canonical_url)
    domain = (intel.get("domain") or parsed.netloc.replace("www.", "")).lower()
    source_type = req.source_type or "company_website"

    found_emails = sorted(set(intel.get("found_emails") or []))[:25]
    linkedin_links = list(dict.fromkeys(intel.get("linkedin_profile_links") or []))[:20]

    provenance: Dict[str, str] = {
        "canonical_website_url": canonical_origin,
        "website_domain": "company_website",
        "website_title": "company_website",
        "description": "company_website",
        "content_summary": "company_website",
        "found_emails": "company_website",
        "linkedin_links": "company_website_outbound_anchor",
    }

    lead_label = (req.lead_label or "").strip()[:200]
    conn = await get_db_connection()
    try:
        cur = await conn.execute(
            """
            INSERT INTO research_records (
                source_type, canonical_website_url, website_domain,
                website_title, description, content_summary,
                found_emails_json, linkedin_links_json, manual_linkedin_notes,
                lead_id, lead_label, review_status, provenance_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, 'pending_review', ?)
            """,
            (
                source_type,
                canonical_url,
                domain,
                (intel.get("title") or "")[:300],
                (intel.get("description") or "")[:1000],
                (intel.get("content_summary") or "")[:6500],
                json.dumps(found_emails),
                json.dumps(linkedin_links),
                req.lead_id,
                lead_label,
                json.dumps(provenance),
            ),
        )
        record_id = cur.lastrowid
        await conn.commit()

        row_cur = await conn.execute("SELECT * FROM research_records WHERE id = ?", (record_id,))
        row = await row_cur.fetchone()
    finally:
        await conn.close()

    return {
        "ok": True,
        "crawler": intel.get("crawler"),
        "subpages": intel.get("subpages", []),
        "record": _format_record(row),
    }


@router.get("")
async def list_research_records(limit: int = Query(default=50, ge=1, le=100)):
    """Lists saved local Research Lab records."""
    conn = await get_db_connection()
    try:
        cur = await conn.execute(
            "SELECT * FROM research_records ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()
    return [_format_record(r) for r in rows]


@router.get("/{record_id}")
async def get_research_record(record_id: int):
    """Retrieves a single saved Research Lab record."""
    conn = await get_db_connection()
    try:
        cur = await conn.execute("SELECT * FROM research_records WHERE id = ?", (record_id,))
        row = await cur.fetchone()
    finally:
        await conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Research record not found")
    return _format_record(row)


@router.patch("/{record_id}/linkedin-notes")
async def update_research_linkedin_notes(record_id: int, req: LinkedInNotesUpdate):
    """Updates manually authored user notes and optional lead link on a research record."""
    notes = (req.manual_linkedin_notes or "").strip()[:MAX_NOTE_LENGTH]
    conn = await get_db_connection()
    try:
        cur = await conn.execute("SELECT * FROM research_records WHERE id = ?", (record_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Research record not found")

        try:
            provenance = json.loads(row["provenance_json"] or "{}")
        except Exception:
            provenance = {}
        if notes:
            provenance["manual_linkedin_notes"] = "user_note"
        else:
            provenance.pop("manual_linkedin_notes", None)

        lead_id = req.lead_id if req.lead_id is not None else row["lead_id"]
        lead_label = req.lead_label.strip()[:200] if req.lead_label is not None else (row["lead_label"] or "")

        await conn.execute(
            """
            UPDATE research_records
            SET manual_linkedin_notes = ?, lead_id = ?, lead_label = ?, provenance_json = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (notes, lead_id, lead_label, json.dumps(provenance), record_id),
        )
        if lead_id:
            await conn.execute(
                "UPDATE leads SET research_notes = ? WHERE id = ?",
                (notes, lead_id),
            )
        await conn.commit()

        updated_cur = await conn.execute("SELECT * FROM research_records WHERE id = ?", (record_id,))
        updated_row = await updated_cur.fetchone()
    finally:
        await conn.close()

    return {"ok": True, "record": _format_record(updated_row)}


@router.patch("/{record_id}/review")
async def update_research_review_status(record_id: int, req: ReviewStatusUpdate):
    """Marks a research record as reviewed or pending_review before campaign planning."""
    if req.review_status not in ("pending_review", "reviewed"):
        raise HTTPException(
            status_code=422,
            detail="review_status must be 'pending_review' or 'reviewed'.",
        )
    conn = await get_db_connection()
    try:
        cur = await conn.execute("SELECT id FROM research_records WHERE id = ?", (record_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Research record not found")

        if req.review_status == "reviewed":
            await conn.execute(
                """
                UPDATE research_records
                SET review_status = 'reviewed', reviewed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (record_id,),
            )
        else:
            await conn.execute(
                """
                UPDATE research_records
                SET review_status = 'pending_review', reviewed_at = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (record_id,),
            )
        await conn.commit()
        updated_cur = await conn.execute("SELECT * FROM research_records WHERE id = ?", (record_id,))
        updated_row = await updated_cur.fetchone()
    finally:
        await conn.close()

    return {"ok": True, "record": _format_record(updated_row)}


@router.post("/plan")
async def generate_draft_research_plan(req: ResearchPlanRequest):
    """Prepares a preview-only draft campaign/ICP plan from selected research records.

    Never inserts a campaign, enables auto-send, or sends any email.
    """
    if not req.record_ids or len(req.record_ids) > MAX_PLAN_RECORDS:
        raise HTTPException(
            status_code=422,
            detail=f"Select between 1 and {MAX_PLAN_RECORDS} research records.",
        )
    unique_ids = list(dict.fromkeys(req.record_ids))[:MAX_PLAN_RECORDS]
    placeholders = ",".join("?" for _ in unique_ids)

    conn = await get_db_connection()
    try:
        cur = await conn.execute(
            f"SELECT * FROM research_records WHERE id IN ({placeholders}) ORDER BY id DESC",
            tuple(unique_ids),
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()

    if not rows:
        raise HTTPException(status_code=404, detail="No matching research records found.")

    records = [_format_record(r) for r in rows]
    unreviewed = [r["id"] for r in records if r.get("review_status") != "reviewed"]
    if req.require_reviewed and unreviewed:
        raise HTTPException(
            status_code=400,
            detail="Mark selected research records as Reviewed before generating a campaign plan.",
        )

    context_blocks = []
    for rec in records:
        context_blocks.append(
            f"- Domain: {rec['website_domain']} | Title: {rec['website_title']}\n"
            f"  Description: {rec['description'][:300]}\n"
            f"  Website Summary: {rec['content_summary'][:800]}\n"
            f"  User Notes: {rec['manual_linkedin_notes'][:400]}"
        )

    product_label = (req.product_name or "Our Product").strip()
    prompt = (
        f"You are a B2B outbound strategist. Prepare a DRAFT-ONLY campaign plan preview.\n"
        f"Product: {product_label}\n"
        f"Value Proposition: {req.value_proposition}\n\n"
        f"Researched Accounts (sourced strictly from company websites & user notes):\n"
        + "\n".join(context_blocks)
        + "\n\nReturn ONLY valid JSON with keys:\n"
        '{"campaign_name": "...", "target_icp_summary": "...", '
        '"pain_points": ["..."], "messaging_angles": ["..."], '
        '"suggested_emails": [{"domain": "...", "subject": "...", "hook": "..."}]}'
    )

    llm_plan = await call_llm_json(prompt)
    if isinstance(llm_plan, dict) and llm_plan.get("campaign_name"):
        plan = {
            "campaign_name": str(llm_plan.get("campaign_name", ""))[:140],
            "target_icp_summary": str(llm_plan.get("target_icp_summary", "")),
            "pain_points": list(llm_plan.get("pain_points") or [])[:6],
            "messaging_angles": list(llm_plan.get("messaging_angles") or [])[:6],
            "suggested_emails": list(llm_plan.get("suggested_emails") or [])[:MAX_PLAN_RECORDS],
            "source": "llm",
        }
    else:
        domains = [r["website_domain"] for r in records]
        plan = {
            "campaign_name": f"{product_label} — Draft Research Cohort ({len(records)} accounts)",
            "target_icp_summary": f"Accounts matching {req.value_proposition[:180]} across {', '.join(domains[:4])}.",
            "pain_points": [
                "Manual outreach research and fragmented prospect context",
                "Low reply rates from generic messaging without company-site relevance",
            ],
            "messaging_angles": [
                f"Reference each company's published positioning and connect it to: {req.value_proposition[:140]}",
                "Lead with a concise observation from the company website plus a low-friction question",
            ],
            "suggested_emails": [
                {
                    "domain": r["website_domain"],
                    "subject": (
                        f"Quick idea for {r['website_title'].split(':')[0].split('|')[0].strip()}"
                        if r["website_title"] and len(r["website_title"].split(":")[0].split("|")[0].strip()) <= 36
                        else f"Quick idea for {r['website_domain']}"
                    ),
                    "hook": (
                        f"Read about {r['website_domain']}'s work"
                        + (f" ({r['description'][:90]})" if r["description"] else "")
                        + f" — {req.value_proposition[:120]}"
                    ),
                }
                for r in records
            ],
            "source": "deterministic_fallback",
        }

    return {
        "preview_only": True,
        "campaign_created": False,
        "auto_send_activated": False,
        "emails_sent": 0,
        "record_ids": [r["id"] for r in records],
        "unreviewed_record_ids": unreviewed,
        "plan": plan,
    }


def _render_oauth_popup_html(success: bool, message: str = "") -> str:
    payload = (
        {"type": "OAUTH_AUTH_SUCCESS"}
        if success
        else {"type": "OAUTH_AUTH_ERROR", "error": message or "Authentication failed"}
    )
    safe_json = json.dumps(payload).replace("<", "\\u003c")
    status_text = (
        "LinkedIn OAuth connected. This window will close automatically."
        if success
        else f"LinkedIn authentication failed: {html_lib.escape(message or 'Invalid request')}"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'><title>LinkedIn OAuth</title></head>"
        f"<body><script>(function(){{var msg={safe_json};"
        "if(window.opener){window.opener.postMessage(msg,window.location.origin);window.close();}"
        "else{window.location.href='/';}})();</script>"
        f"<p>{status_text}</p></body></html>"
    )


@linkedin_oauth_router.get("/api/auth/linkedin/url")
async def linkedin_auth_url(request: Request):
    from fastapi.responses import JSONResponse

    redirect_uri = _resolve_linkedin_redirect_uri(request)
    try:
        data = build_linkedin_authorize_url(
            redirect_uri=redirect_uri,
            client_id=settings.linkedin_client_id,
            client_secret=settings.linkedin_client_secret,
            scopes=settings.linkedin_oauth_scopes,
        )
        is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        resp = JSONResponse({"url": data["url"], "redirect_uri": redirect_uri, "scopes": data["scopes"]})
        resp.set_cookie(
            key="oauth_state_nonce",
            value=data["nonce"],
            httponly=True,
            secure=is_https,
            samesite="none" if is_https else "lax",
            path="/auth/callback",
            max_age=600,
        )
        return resp
    except LinkedInOAuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "redirect_uri": redirect_uri},
        )


@linkedin_oauth_router.get("/api/auth/linkedin/status")
async def linkedin_auth_status():
    creds = resolve_linkedin_credentials(
        settings.linkedin_client_id,
        settings.linkedin_client_secret,
        settings.linkedin_oauth_scopes,
    )
    conn = await get_db_connection()
    try:
        cur = await conn.execute(
            "SELECT access_token, scopes, profile_json FROM integration_tokens WHERE provider = 'linkedin'"
        )
        row = await cur.fetchone()
    finally:
        await conn.close()

    if not row or not row["access_token"]:
        return {
            "configured": creds["configured"],
            "connected": False,
            "requested_scopes": creds["scopes"],
            "granted_scopes": [],
            "authorized_profile": None,
            "permission_error": None,
        }

    granted_scopes = [s for s in str(row["scopes"] or "").split() if s]
    try:
        profile = await fetch_authorized_member_profile(row["access_token"], granted_scopes=granted_scopes)
        return {
            "configured": creds["configured"],
            "connected": True,
            "requested_scopes": creds["scopes"],
            "granted_scopes": granted_scopes,
            "authorized_profile": profile,
            "permission_error": None,
        }
    except LinkedInOAuthError as exc:
        return {
            "configured": creds["configured"],
            "connected": exc.status_code not in (401,),
            "requested_scopes": creds["scopes"],
            "granted_scopes": granted_scopes,
            "authorized_profile": None,
            "permission_error": exc.message,
        }


@linkedin_oauth_router.post("/api/auth/linkedin/logout")
async def linkedin_auth_logout():
    conn = await get_db_connection()
    try:
        await conn.execute("DELETE FROM integration_tokens WHERE provider = 'linkedin'")
        await conn.commit()
    finally:
        await conn.close()
    return {"ok": True}


@linkedin_oauth_router.get("/auth/callback", response_class=HTMLResponse)
@linkedin_oauth_router.get("/auth/callback/", response_class=HTMLResponse)
async def linkedin_auth_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
    oauth_state_nonce: Optional[str] = Cookie(default=None),
):
    if error or not code or not consume_oauth_state(state, oauth_state_nonce):
        msg = error_description or error or "Invalid or expired OAuth state."
        return HTMLResponse(_render_oauth_popup_html(False, msg), status_code=400)

    redirect_uri = _resolve_linkedin_redirect_uri(request)
    try:
        tok = await exchange_code_for_token(
            code=code,
            redirect_uri=redirect_uri,
            client_id=settings.linkedin_client_id,
            client_secret=settings.linkedin_client_secret,
        )
        profile: Dict[str, Any] = {}
        try:
            profile = await fetch_authorized_member_profile(
                tok["access_token"],
                granted_scopes=tok["granted_scopes"],
            )
        except LinkedInOAuthError:
            profile = {}

        conn = await get_db_connection()
        try:
            await conn.execute(
                """
                INSERT INTO integration_tokens (provider, access_token, scopes, profile_json, updated_at)
                VALUES ('linkedin', ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(provider) DO UPDATE SET
                    access_token = excluded.access_token,
                    scopes = excluded.scopes,
                    profile_json = excluded.profile_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (tok["access_token"], " ".join(tok["granted_scopes"]), json.dumps(profile)),
            )
            await conn.commit()
        finally:
            await conn.close()

        return HTMLResponse(_render_oauth_popup_html(True))
    except LinkedInOAuthError as exc:
        return HTMLResponse(_render_oauth_popup_html(False, exc.message), status_code=400)

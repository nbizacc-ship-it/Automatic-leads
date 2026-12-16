# OpenExplee Research Lab — Integrations Setup

This guide documents configuration, security boundaries, database schema migrations, and graceful failure handling for LinkedIn OAuth 2.0, company website research, and LLM server-side configuration inside OpenExplee (Express preview server, FastAPI backend, and Android/Chaquopy runtime).

---

## 1. Security & Credential Management

- **Never hardcode API keys or OAuth secrets** in source code, `.env.example`, client JavaScript, or APK assets.
- Supply credentials strictly through **Settings → Secrets** / environment variables (or app-private `app_settings` storage in standalone Android mode):
  - `GEMINI_API_KEY` (and optional `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GROQ_API_KEY`, `SERPER_API_KEY`)
  - `LINKEDIN_CLIENT_ID`
  - `LINKEDIN_CLIENT_SECRET`
  - `LINKEDIN_OAUTH_SCOPES` (default: `openid profile email`)
- In the Express preview server and FastAPI backend, API keys and OAuth access tokens remain **server-side only** (stored in SQLite `app_settings` / `integration_tokens` or `HttpOnly; SameSite=None; Secure` session cookies).

---

## 2. LinkedIn OAuth 2.0 Configuration

1. Create or open an app in the **LinkedIn Developer Portal**: https://www.linkedin.com/developers/apps
2. Under **Products**, enable **Sign In with LinkedIn using OpenID Connect** (or only products explicitly approved for your developer app).
3. Under **Auth → Authorized redirect URLs for your app**, register the exact callback URL(s) for your environment:
   - Local development / Android WebView: `http://localhost:3000/auth/callback` (or `http://127.0.0.1:8000/auth/callback` for standalone FastAPI)
   - Hosted preview / production: `<YOUR_APP_ORIGIN>/auth/callback`
4. Configure `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`, and `LINKEDIN_OAUTH_SCOPES` (default `openid profile email`) in environment secrets or local Android Settings.

### Compliance & Safeguards

- LinkedIn profile URLs (`linkedin.com/*`, `lnkd.in/*`) and private/local/loopback/metadata hosts remain strictly **blocked** from the generic scraper and HTTP redirect follower.
- Authenticated LinkedIn session cookies are never extracted, automated CAPTCHA solving is never performed, and API profile details (`name`, `email`) are displayed **only** when an active OAuth session holds the corresponding approved scope (`openid` / `profile` / `email`).
- Users open outbound LinkedIn profile links directly in a browser tab and manually enter research notes attached to a `lead_label` / `lead_id`.
- CSRF protection uses single-use state tokens bound to an `HttpOnly; SameSite=None; Secure` SHA-256 nonce cookie, and `/api/auth/linkedin/logout` enforces `Origin`/`Referer` checks.

---

## 3. Database Schema & Idempotent Migrations (`app/database.py`)

`init_db()` creates or safely migrates the following schema in SQLite:

- **`research_records`**:
  - `id`, `source_type` (`'company_website'`), `canonical_website_url`, `website_domain`, `website_title`, `description`, `content_summary`, `found_emails_json`, `linkedin_links_json`, `manual_linkedin_notes`, `lead_id`, `lead_label`, `review_status` (`'pending_review' | 'reviewed'`), `reviewed_at`, `provenance_json`, `created_at`, `updated_at`.
- **`integration_tokens`**:
  - `provider` (PRIMARY KEY), `access_token`, `scopes`, `profile_json`, `expires_at`, `updated_at`.
- **`leads`** additive columns:
  - `linkedin_url TEXT`
  - `research_notes TEXT`

All new columns are applied via idempotent `ALTER TABLE ... ADD COLUMN` statements so existing databases upgrade cleanly without data loss.

---

## 4. Research Review Gate & Campaign Safety

- Newly researched company records default to `review_status = 'pending_review'` with full source, URL, timestamp, and field-level provenance (`company_website`, `user_confirmed_url`, `user_note`).
- Users inspect records, attach a lead (`lead_label`), add manual LinkedIn notes, and explicitly toggle `Mark Reviewed for Plan` (`reviewed`).
- Draft campaign planning endpoints (`/api/research/plan`) remain **strictly preview-only** (`campaign_created: false`, `emails_sent: 0`).

---

## 5. Graceful Failure States

| Condition | HTTP Status | Error Code | UI Behavior |
|---|---|---|---|
| Missing LinkedIn OAuth env vars | `400` | `MISSING_CREDENTIALS` | Prompts user to configure `LINKEDIN_CLIENT_ID` / `LINKEDIN_CLIENT_SECRET`; manual notes remain usable |
| Missing LinkedIn profile scope | `403` | `INSUFFICIENT_SCOPE` | Withholds API profile card until approved scope is granted |
| Disallowed scraper URL / redirect | `400` | `DISALLOWED_RESEARCH_URL` | Blocked before request or hop; advises user-opened profile or valid public company URL |

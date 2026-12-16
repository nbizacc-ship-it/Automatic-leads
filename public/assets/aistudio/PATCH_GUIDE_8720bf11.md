# Patch guide — merge into the real OpenExplee repository

This guide maps the supplied starter files to the existing source. Keep the original repository as source of truth. Do not overwrite the complete backend with the `python/app/` overlay.

## A. Keep the Android shell/backend from v1

Copy the original repository `app/static/**` directory into Android module assets at `app/src/main/assets/openexplee_static/**`. Use `android/StaticAssetInstaller.kt` to copy it into `filesDir/openexplee_static/` before importing `app.main`; `python/android_entry.py` expects this filesystem path. Do not rebuild or rewrite the dashboard.

Retain and adapt:
- `android/AndroidPageRenderer.kt`
- `android/StaticAssetInstaller.kt`
- `android/MainActivity.integration.kt`
- `python/android_entry.py`
- `python/android_webview_scraper.py`
- `android/app/app-requirements-android.txt`

The Android Python source tree must contain the full original `app/` package plus the new overlay modules. Set `DATABASE_PATH` and `OPENEXPLEE_STATIC_DIR` before importing `app.main`. Start Uvicorn in-process on `127.0.0.1`, `http='h11'`, no reload, no subprocess.

## B. Obscura removal (already approved)

Remove Obscura from active repository code, configuration and docs:
- `app/engine/obscura.py`
- `scripts/install_obscura.sh`
- `obscura_*` settings from `app/config.py` and `.env.example`
- fallback call from `app/engine/scraper.py`
- `/api/cli/obscura/fetch` from `app/api/cli_hub.py`
- CLI launch subcommand in `app/cli.py`
- stale README/documentation references

After removal, desktop scraper remains Crawl4AI -> HTTPX; Android scraper is WebView renderer -> HTTPX. Do not add another stealth or anti-detection browser.

## C. Add Research Lab Kotlin source

Copy these files into the Android package (adapt package name only):
- `android/research/ResearchUrlPolicy.kt`
- `android/research/LocationAccess.kt`
- `android/research/PlacesProspectDiscovery.kt`
- `android/research/CompanyResearchBrowserActivity.kt`
- `android/research/LinkedInProfileLauncher.kt`
- `android/research/ResearchSessionManager.kt`
- `android/research/ResearchAddonScreen.kt` (Places search and selection)
- `android/research/ResearchRecordReviewScreen.kt` (saved records, external LinkedIn handoff, user notes, draft-plan preview)
- `android/research/MainActivity_ResearchAddon.integration.kt`
- `android/research/ResearchBackendClient.kt` (website research, saved record listing/detail, manual notes, draft plan)

Gradle dependencies (pin exact compatible versions and verify against project's AGP/Kotlin version):

```kotlin
implementation("com.google.android.libraries.places:places:6.1.0")
implementation("com.google.android.gms:play-services-location:21.3.0")
```

Places SDK 6.1.0 is the fixed version listed by Google on 2026-12-11. Use the New Places API initialization method. Do not use legacy `Places.initialize()` or legacy `findCurrentPlace()`.

Manifest requirements:

```xml
<uses-permission android:name="android.permission.INTERNET" />
<uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />
<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
```

Do not add `ACCESS_BACKGROUND_LOCATION`. Add `CompanyResearchBrowserActivity` to the manifest, `android:exported="false"`. Do not enable cleartext traffic globally; the local FastAPI origin may use loopback cleartext only through the app's narrowly scoped network config.

Provide `PLACES_API_KEY` through Gradle secrets / project secrets. Restrict Android application package + signing SHA-1 and restrict the key to Places API (New). Set quotas. No key in Python/HTML/JS or Git. Standard Places SDK requires billing enabled; investigate AI Studio's limited Maps Demo Key and report whether it is supported in the exported APK.

## D. Add Python policy and research API

Copy:
- `python/app/engine/research_policy.py` -> merge into `app/engine/research_policy.py`
- `python/app/engine/safe_http.py` -> merge into `app/engine/safe_http.py`
- `python/app/api/research_addon.py` -> merge into `app/api/research_addon.py`
- merge the supplied changes into `app/engine/android_webview_scraper.py` (do not discard the current scraper logic)

In `app/database.py` inside `init_db()`, add:

```sql
CREATE TABLE IF NOT EXISTS research_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    google_place_id TEXT,
    canonical_website_url TEXT NOT NULL,
    website_domain TEXT NOT NULL,
    website_title TEXT DEFAULT '',
    description TEXT DEFAULT '',
    content_summary TEXT DEFAULT '',
    found_emails_json TEXT DEFAULT '[]',
    linkedin_links_json TEXT DEFAULT '[]',
    manual_linkedin_notes TEXT DEFAULT '',
    provenance_json TEXT DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_research_domain ON research_records(website_domain);
```

No Maps fields such as Places display name, address, phone, rating, reviews, photos, website URI or raw Maps text may be stored in this table. The Places website URI is transient for opening the site. Persist the company URL only as the user-confirmed URL/canonical URL returned by the company's own website, and record that provenance explicitly. `provenance_json` records field origins.

In `app/main.py` register the router:

```python
from app.api.research_addon import router as research_router
app.include_router(research_router)
```

In existing `app/engine/scraper.py`, add a URL policy check before any scraper runs:

```python
from app.engine.research_policy import validate_company_website_url
url = validate_company_website_url(url)
```

The Android branch must call `scrape_with_android_webview` and then HTTPX fallback. Desktop may use Crawl4AI and then HTTPX. No LinkedIn or Google Maps page should ever reach Crawl4AI, WebView renderer, HTTPX scraper or BeautifulSoup. Validate each redirect destination, not just the first submitted URL. Use the supplied `safe_get()` helper for HTTPX main-page and subpage requests, and preserve the AndroidPageRenderer navigation guard.

Merge the new scraper output keys `canonical_url` and `linkedin_profile_links` into both Android and desktop scraper result dictionaries. Detect LinkedIn links solely from external anchors on the company website; do not request those links.

## E. Research Lab UI + flow

Add an entry to the existing dashboard navigation, or wire the supplied Compose Research Lab screen into the current app shell. Preserve every existing dashboard view.

The UI should support:
- query (example: `industrial automation manufacturers`)
- manually typed area OR one-time `Use my location`
- Places results with Google attribution
- `Open in Google Maps`
- `Research website` (fetch website URI only after selection)
- visible company-site browser, manual login/challenge completion and explicit `Research this page`
- saved website research records
- outbound LinkedIn links opened externally, with a small manual notes field
- `Generate draft plan` button, no auto-create/send

Don't bulk crawl Google Maps results. Don't silently keep a Google Places result list in a database. The user selects one at a time; store Place ID only. Website extraction starts after selection and user action.

## F. Manual company website login and LinkedIn separation

The company-site ResearchBrowserActivity can use the app's standard WebView cookie store. The user signs in and completes any CAPTCHA manually. After the page loads, user presses `Research this page`; the hidden renderer reuses the same app WebView cookie context if available. This is the app's own WebView session, not imported Chrome cookies. Login may reduce some challenges but does not guarantee CAPTCHA-free access. No automation of the CAPTCHA or challenge, no solver, no proxy rotation, no fingerprint spoofing. Include a clear-session button.

LinkedIn always opens externally with `Intent.ACTION_VIEW`. The user may sign in through the official LinkedIn app/browser if eligible under LinkedIn's age and account rules, and can manually review the profile. Never open LinkedIn inside `AndroidPageRenderer` or the company-site extraction path. Never share/extract LinkedIn/Chrome cookies, credentials or tokens. Never scrape LinkedIn profile pages. The user can create their own short research notes from information they are permitted to retain; don't auto-populate notes from LinkedIn.

## G. Research API semantics

- `POST /api/research/website`: scrape one user-selected public/authorized company website; persist company-site-origin data and optional Place ID. Reject LinkedIn and Google Maps URLs before network I/O.
- `GET /api/research`: list the user's local research records.
- `GET /api/research/{id}`: retrieve website-derived fields, LinkedIn outbound URLs and manual notes.
- `PATCH /api/research/{id}/linkedin-notes`: update only manually authored notes.
- `POST /api/research/plan`: accept research record IDs and the user's product/value proposition; ask configured LLM for a draft ICP/campaign plan. Return preview JSON only. Do not insert campaigns, activate auto-send or send mail.

Use bounded result sizes and max selected record count. Reuse existing Gemini/LLM router. The supplied `research_addon.py` is a starter, integrate it into real error-handling conventions and current Pydantic version.

## H. Regression tests

Run these checks:

```bash
pytest -q python/tests
# after merging into the repo:
pytest -q
```

Also verify:
- `linkedin.com`, subdomains and `lnkd.in` are rejected by scraper URL policy.
- Google Maps page URLs (`google.* /maps`, `maps.google.*`, `maps.app.goo.gl`, `goo.gl/maps`) are rejected by scraper URL policy.
- regular company HTTPS websites are accepted.
- Android location denied -> manual location still works.
- Visible/hidden WebViews use the shared ResearchUrlPolicy and block LinkedIn/Google Maps destinations, including regional Google Maps hosts and short links.
- approximate location works; no background permission is requested.
- Places search result includes required Google attribution, but only Place ID is persisted.
- website URI is fetched only after selection, used transiently, and company site is the scraper target.
- company website's outbound LinkedIn links are listed but never fetched.
- `LinkedInProfileLauncher` opens an external browser/app, not hidden WebView.
- CAPTCHA is user-completed; no challenge bypass or retry strategy is implemented.
- plan API returns JSON only and sends no email.
- original campaign send safeguards and existing tests still pass.

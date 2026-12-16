# OpenExplee Android port + Research Lab specification

## 1. What is being built

One standalone Android APK that runs the existing OpenExplee FastAPI/Python backend and SQLite database on the tablet. The original dashboard is displayed in WebView from `127.0.0.1`. The Research Lab is added without replacing existing screens.

## 2. Runtime diagram

```text
Android APK
├── Kotlin host / lifecycle
│   ├── dashboard WebView -> http://127.0.0.1:<port>/
│   ├── Research Lab screen
│   │   ├── foreground location permission helper
│   │   ├── Google Places SDK for Android (New)
│   │   ├── visible company-site research browser
│   │   └── external LinkedIn app/browser launcher
│   └── AndroidPageRenderer (one hidden WebView)
├── Chaquopy Python runtime
│   └── existing OpenExplee FastAPI app
│       ├── existing campaigns/leads/inboxes/settings/mailbox APIs
│       ├── existing discovery, verifier, sequencer and scheduler
│       ├── Android WebView scraper adapter
│       └── additive Research API
└── app-private filesDir
    ├── openexplee.db (SQLite)
    ├── copied static assets
    └── app configuration / encrypted secrets

External internet services used directly by the tablet:
- Google Places SDK (official API; not Maps website scraping)
- company websites / search providers
- Gemini and other user-configured LLM APIs
- DNS, SMTP and IMAP providers
```

## 3. Research Lab flow

1. User specifies ICP/business category and area or presses `Use my location`.
2. App requests foreground coarse/fine location permission at point of use only. Approximate location and manually entered location are both valid. No background tracking.
3. Places SDK (New) returns candidate results. Display them with required Google attribution. Search fields should be minimal: Place ID, display name, Google Maps URI; only request website URI after the user selects a result.
4. Search result objects stay in memory. Persist only Google Place ID. Do not copy/cache business name, address, phone, rating, reviews, photos or other Places content into OpenExplee CRM. Re-fetch Places data as allowed when needed.
5. Selected company's website URI is used transiently to launch the visible company-site browser. After the user confirms `Research this page`, submit its URL and Place ID to the local research API.
6. Website scraper captures only that company's own site and relevant internal subpages. It identifies LinkedIn URLs linked from the company website but does not visit or scrape LinkedIn.
7. Persist website-origin facts, email addresses published on the site, canonical website URL, LinkedIn links as outbound references, Place ID, and user-authored notes. Preserve source provenance for each field.
8. LinkedIn profile links open in the external LinkedIn app/browser. There is no cookie sharing or automated profile extraction. User may add concise notes they authored and are permitted to retain.
9. User selects saved research records and asks Gemini for a draft campaign strategy. The endpoint returns a plan only. The user must separately use the original campaign creation and send controls.

## 4. Data model

Add a new `research_records` table; do not repurpose campaign/lead rows before a user approves a plan.

| Column | Meaning | Source / storage rule |
|---|---|---|
| `id` | local primary key | app-generated |
| `google_place_id` | Google Place ID | only persisted Maps identifier |
| `canonical_website_url` | canonical URL from company website or URL explicitly confirmed by user | company website/user-confirmed source; not a Places field |
| `website_domain` | normalized company domain | company website source |
| `website_title` | document title | company website source |
| `description` | page meta description | company website source |
| `content_summary` | cleaned website content | company website source; bounded size |
| `found_emails_json` | emails published on target website | company website source; apply existing privacy/compliance checks |
| `linkedin_links_json` | profile/company URLs found in company website anchors | outbound links only; never fetch LinkedIn pages |
| `manual_linkedin_notes` | user's own concise notes | user-authored; never auto-populated from LinkedIn |
| `provenance_json` | source label for each field | app-generated provenance map |
| `created_at`, `updated_at` | timestamps | app-generated |

Never store Maps result name, address, phone, rating, review, photos or map description in this table. Use `google_place_id` only to obtain fresh Places data when the UI needs it and policy allows.

## 5. Authenticated company-site browser

The user can open an ordinary company website in a visible Android WebView, sign in themselves, and manually complete any CAPTCHA or challenge if authorized and permitted by the site's terms. This app WebView has its own cookie store; it does not import Chrome cookies. Login may reduce some challenges but does not guarantee CAPTCHA-free access. The app must validate every navigation/redirect target before scraping and block prohibited destinations before network access. HTTPX redirects must be processed one hop at a time through `safe_get()` so a redirect cannot move the scraper to LinkedIn, Google Maps or a private-network address. When they press `Research this page`, pass the current URL to the Android WebView scraper. The visible and hidden WebViews may share their normal app WebView cookie store; never read/export cookies or credentials. Do not automate challenge handling. A persistent cookie store must have a `Clear browser session data` control.

LinkedIn is explicitly excluded from this browser-to-scraper route. LinkedIn URLs always open externally. Do not use Chrome/LinkedIn cookies in the scraper or try to use a logged-in session to automate profile reads.

## 6. Google Places SDK details

- Use Places SDK for Android (New), fixed version 6.1.0 as documented on 2026-12-11, or re-check and pin a newer compatible release.
- Initialize through `Places.initializeWithNewPlacesApiEnabled(applicationContext, apiKey)`.
- Use Text Search (New) for free-form ICP + region and Nearby Search (New) for type + circle around coordinates.
- Always request explicit fields. `Place.Field.ID`, `DISPLAY_NAME`, `GOOGLE_MAPS_URI`, then `WEBSITE_URI` only on selected result.
- No Maps HTML/page scraping and no scraping the consumer app/web UI.
- Display Google attribution and an action that opens the place in Google Maps.
- Standard Places SDK needs an API key and billing-enabled project. Check the current no-cost Maps Demo Key route available in AI Studio and whether it is provided to a native Android project; if not, require a restricted key. Do not silently ship an unrestricted API key.

## 7. LinkedIn integration details

- External open action for a LinkedIn profile URL found on company website.
- Optional official LinkedIn OIDC sign-in only for the signed-in member's own `openid`, `profile`, `email` claims if the app is approved for those scopes. This does not provide prospect profile data.
- Broader prospect data APIs require specific LinkedIn permissions/partner approval. Until approval exists, no LinkedIn profile API calls are made.
- No scraping, automation, browser extensions, cookie/session-token extraction, challenge bypass, data export or hidden profile access.

## 8. Existing OpenExplee behaviour

Keep all current core screens and their route/API contracts. Android-specific features are added behind platform-aware adapters. Desktop keeps desktop-compatible dependencies and may keep Crawl4AI. Android uses its native system WebView renderer then HTTPX fallback. Obscura is removed as already decided. Keep existing safeguards for send quotas, suppression, bounce hold, opt-out footer and explicit dispatch.

## 9. Local security

- Bind FastAPI to `127.0.0.1`, not `0.0.0.0`.
- App-private `filesDir` paths; `android:allowBackup="false"`.
- Don't log or export API keys, SMTP/IMAP passwords, OAuth tokens or browser cookies.
- Don't inject JavaScript bridges into external pages.
- Reject LinkedIn and Google Maps URLs in scraper before making any request; validate every redirect target and reject private/local destinations.
- TLS certificate errors fail closed.
- Research plan endpoint never creates campaigns or sends email.

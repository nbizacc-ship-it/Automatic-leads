# Google Maps / Places and LinkedIn integration boundaries

This note is included in the build kit so the Android implementation doesn't accidentally turn an authorized discovery workflow into platform scraping.

## Google Maps / Places

- Do not scrape Google Maps HTML, the consumer Maps website or app UI.
- Use Places SDK for Android (New) for text/nearby business search.
- Request specific fields, not a wildcard.
- Show required Google attribution.
- Keep Maps content inside the permitted Google Maps/Places experience. Do not bulk copy business names, addresses, ratings, reviews, phone numbers, photos or other Places fields into OpenExplee's CRM/database.
- Persist only Place IDs, which Google lists as exempt from caching restrictions, and refresh live Places details when needed.
- Once a user chooses a result, use its website URI transiently to open the company's own website. Scrape that website only, under its own terms/authorization, and store content sourced from that website.
- Configure key restriction (Android package + signing SHA-1 + Places API only) and conservative quotas.

Official Google references (checked 2026-12-16):
- Places SDK Android versions and 6.1.0: https://developers.google.com/maps/documentation/places/android-sdk/versions
- Text Search (New): https://developers.google.com/maps/documentation/places/android-sdk/text-search
- Places SDK setup/API key: https://developers.google.com/maps/documentation/places/android-sdk/get-api-key
- Places policies: https://developers.google.com/maps/documentation/places/web-service/policies
- Maps pricing and billing overview / demo key: https://developers.google.com/maps/billing-and-pricing/billing-overview

## Location

- Ask for foreground location only when the user taps the location button.
- Accept approximate location and allow manual area selection.
- Do not request background location, track movement or retain location history.

Official Android references:
- https://developer.android.com/develop/sensors-and-location/location/permissions
- https://developer.android.com/develop/sensors-and-location/location/retrieve-current

## LinkedIn

- Use official OAuth/OIDC only for the permissions actually granted to this app.
- Standard self-serve OIDC `openid`, `profile`, `email` exposes the signed-in member's own basic profile/email. It does not provide prospect-profile search or general profile-reading authority.
- Most additional APIs require explicit partner approval.
- Do not scrape or automate profile pages, even after the user signs in. Do not extract cookies/session tokens or use login to circumvent access controls/CAPTCHAs.
- Open profiles using the official LinkedIn app or external browser for a human to review. If there is no approved API permission, the app must not fetch profile content.
- Manual notes must be authored by the user and limited to information they have permission to retain; don't paste/copy full profile content into the app.

Official LinkedIn references (checked 2026-12-16):
- API authentication/OAuth: https://learn.microsoft.com/en-us/linkedin/shared/authentication/authentication
- API access and open permissions: https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access
- OIDC profile claims: https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/sign-in-with-linkedin-v2
- Prohibited software and extensions: https://www.linkedin.com/help/linkedin/answer/a1341387/prohibited-software-and-extensions
- User Agreement: https://www.linkedin.com/legal/user-agreement

## CAPTCHA / authenticated company sites

For ordinary company websites, the app may provide a visible browser so the user can authenticate themselves and manually complete any challenge. Extraction is permitted only if the site terms and user's authorization allow it. Do not solve, bypass, hide, suppress or automate CAPTCHA. If the site blocks automated access, stop and offer the user's manual workflow instead.

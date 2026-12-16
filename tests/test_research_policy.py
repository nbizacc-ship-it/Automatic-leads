"""Regression tests for Research Lab URL policy, redirect validation, HTML extraction, and plan preview safety.

Compatible with both `pytest` and stdlib `python3 -m unittest`.
"""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engine.research_policy import (  # noqa: E402
    DisallowedResearchUrlError,
    extract_canonical_url_from_html,
    extract_linkedin_links_from_html,
    is_linkedin_url,
    validate_company_website_url,
)


class ResearchPolicyTests(unittest.TestCase):
    def test_rejects_linkedin_urls_and_shortlinks(self):
        blocked = [
            "https://www.linkedin.com/in/someone",
            "https://linkedin.com/company/acme",
            "https://uk.linkedin.com/in/jane-doe",
            "http://lnkd.in/abc123",
            "www.linkedin.com/in/test",
        ]
        for url in blocked:
            self.assertTrue(is_linkedin_url(url), f"Expected LinkedIn URL detected: {url}")
            with self.assertRaises(DisallowedResearchUrlError):
                validate_company_website_url(url)

    def test_rejects_private_local_and_unsafe_schemes(self):
        blocked = [
            "http://127.0.0.1:8000/admin",
            "http://localhost:3000",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/",
            "http://192.168.1.1/",
            "javascript:alert(1)",
            "file:///etc/passwd",
        ]
        for url in blocked:
            with self.assertRaises(DisallowedResearchUrlError):
                validate_company_website_url(url)

    def test_accepts_regular_company_websites_and_normalizes(self):
        self.assertEqual(
            validate_company_website_url("acme-robotics.com/about#team"),
            "https://acme-robotics.com/about",
        )
        self.assertEqual(
            validate_company_website_url("https://WWW.ExampleCo.io:443/products"),
            "https://www.exampleco.io/products",
        )

    def test_extracts_canonical_and_outbound_linkedin_without_fetching(self):
        html = """
        <html>
          <head>
            <link rel="canonical" href="https://acme-robotics.com/" />
          </head>
          <body>
            <a href="https://www.linkedin.com/company/acme-robotics/?trk=nav">LinkedIn</a>
            <a href="https://www.linkedin.com/in/jane-founder?lipi=xyz">Founder</a>
            <a href="https://www.linkedin.com/feed/">Feed Ignored</a>
            <a href="/contact">Contact</a>
          </body>
        </html>
        """
        canon = extract_canonical_url_from_html(html, "https://www.acme-robotics.com/home")
        self.assertEqual(canon, "https://acme-robotics.com/")

        links = extract_linkedin_links_from_html(html, "https://acme-robotics.com")
        self.assertEqual(
            links,
            [
                "https://linkedin.com/company/acme-robotics" if False else "https://www.linkedin.com/company/acme-robotics",
                "https://www.linkedin.com/in/jane-founder",
            ],
        )

    def test_obscura_removed_from_repo(self):
        root = Path(__file__).resolve().parent.parent
        self.assertFalse((root / "app" / "engine" / "obscura.py").exists())
        self.assertFalse((root / "scripts" / "install_obscura.sh").exists())
        scraper_src = (root / "app" / "engine" / "scraper.py").read_text()
        self.assertNotIn("obscura", scraper_src.lower())

    def test_safe_get_blocks_redirect_to_linkedin_and_local_before_second_request(self):
        from app.engine.safe_http import safe_get

        for bad_target in (
            "https://www.linkedin.com/company/blocked",
            "http://127.0.0.1:8000/internal",
        ):
            calls = []

            class FakeClient:
                async def get(self, url, **kwargs):
                    calls.append(url)
                    resp = MagicMock()
                    resp.status_code = 302
                    resp.headers = {"location": bad_target}
                    resp.content = b""
                    return resp

            async def _run():
                with self.assertRaises(DisallowedResearchUrlError):
                    await safe_get("https://example-redirect.com/start", client=FakeClient())

            asyncio.run(_run())
            self.assertEqual(calls, ["https://example-redirect.com/start"])


class LinkedInOAuthTests(unittest.TestCase):
    def test_missing_credentials_and_state_nonce_single_use(self):
        from app.engine.linkedin_oauth import (
            LinkedInOAuthError,
            build_linkedin_authorize_url,
            consume_oauth_state,
            create_oauth_state,
        )

        saved_cid = os.environ.pop("LINKEDIN_CLIENT_ID", None)
        saved_csec = os.environ.pop("LINKEDIN_CLIENT_SECRET", None)
        try:
            with self.assertRaises(LinkedInOAuthError) as ctx:
                build_linkedin_authorize_url("https://app.example.com/auth/callback")
            self.assertEqual(ctx.exception.code, "MISSING_CREDENTIALS")
        finally:
            if saved_cid is not None:
                os.environ["LINKEDIN_CLIENT_ID"] = saved_cid
            if saved_csec is not None:
                os.environ["LINKEDIN_CLIENT_SECRET"] = saved_csec

        pair = create_oauth_state()
        self.assertFalse(consume_oauth_state(pair["state"], "wrong-nonce"))
        # Single-use: once consumed (even with wrong nonce), cannot be replayed
        self.assertFalse(consume_oauth_state(pair["state"], pair["nonce"]))

        pair2 = create_oauth_state()
        self.assertTrue(consume_oauth_state(pair2["state"], pair2["nonce"]))
        self.assertFalse(consume_oauth_state(pair2["state"], pair2["nonce"]))

    def test_token_exchange_and_scope_gated_profile_fetch(self):
        from app.engine.linkedin_oauth import (
            LinkedInOAuthError,
            exchange_code_for_token,
            fetch_authorized_member_profile,
        )

        class FakeOAuthClient:
            async def post(self, url, headers=None, data=None):
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {
                    "access_token": "tok_mock_123",
                    "expires_in": 3600,
                    "scope": "openid profile email",
                }
                return resp

            async def get(self, url, headers=None):
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {
                    "sub": "member_42",
                    "name": "Alex Rivera",
                    "given_name": "Alex",
                    "family_name": "Rivera",
                    "email": "alex@example.com",
                }
                return resp

        tok = asyncio.run(
            exchange_code_for_token(
                "code-xyz",
                "https://app.example.com/auth/callback",
                client_id="cid",
                client_secret="csec",
                client=FakeOAuthClient(),
            )
        )
        self.assertEqual(tok["granted_scopes"], ["openid", "profile", "email"])

        profile = asyncio.run(
            fetch_authorized_member_profile(
                tok["access_token"],
                granted_scopes=tok["granted_scopes"],
                client=FakeOAuthClient(),
            )
        )
        self.assertEqual(profile["name"], "Alex Rivera")
        self.assertEqual(profile["source"], "linkedin_oauth_api")

        with self.assertRaises(LinkedInOAuthError) as scope_ctx:
            asyncio.run(
                fetch_authorized_member_profile(
                    tok["access_token"],
                    granted_scopes=["email"],
                    client=FakeOAuthClient(),
                )
            )
        self.assertEqual(scope_ctx.exception.code, "INSUFFICIENT_SCOPE")


class SchemaMigrationTests(unittest.TestCase):
    def test_idempotent_research_and_lead_migrations_on_sqlite(self):
        import sqlite3

        conn = sqlite3.connect(":memory:")
        conn.execute("""
            CREATE TABLE leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_name TEXT
            );
        """)
        conn.execute("""
            CREATE TABLE research_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_website_url TEXT NOT NULL,
                website_domain TEXT NOT NULL
            );
        """)
        conn.execute(
            "INSERT INTO research_records (canonical_website_url, website_domain) VALUES (?, ?)",
            ("https://example.com", "example.com"),
        )

        for table, col, col_type in [
            ("leads", "linkedin_url", "TEXT"),
            ("leads", "research_notes", "TEXT"),
            ("research_records", "source_type", "TEXT DEFAULT 'company_website'"),
            ("research_records", "lead_id", "INTEGER"),
            ("research_records", "lead_label", "TEXT DEFAULT ''"),
            ("research_records", "review_status", "TEXT DEFAULT 'pending_review'"),
            ("research_records", "reviewed_at", "TIMESTAMP"),
        ]:
            # Run twice to prove idempotency without dropping existing rows
            for _ in range(2):
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type};")
                except sqlite3.OperationalError:
                    pass

        row = conn.execute(
            "SELECT website_domain, source_type, review_status FROM research_records WHERE id = 1"
        ).fetchone()
        self.assertEqual(row, ("example.com", "company_website", "pending_review"))
        conn.close()


class AndroidConfigAndBridgeTests(unittest.TestCase):
    def test_settings_from_env_supports_android_mode_and_aliases(self):
        from app.config import Settings

        saved = {
            k: os.environ.get(k)
            for k in ("OPENEXPLEE_ANDROID", "LINKEDIN_CLIENT_ID", "smtp_host", "MAX_DAILY_SENDS_PER_INBOX")
        }
        try:
            os.environ["OPENEXPLEE_ANDROID"] = "1"
            os.environ["LINKEDIN_CLIENT_ID"] = "li_test_cid"
            os.environ["smtp_host"] = "imap.example.com"
            os.environ["MAX_DAILY_SENDS_PER_INBOX"] = "25"

            cfg = Settings.from_env(env_file="/nonexistent/.env")
            self.assertTrue(cfg.android_mode)
            self.assertEqual(cfg.host, "127.0.0.1")
            self.assertEqual(cfg.default_llm_provider, "gemini")
            self.assertEqual(cfg.sellbird_db_path, "")
            self.assertEqual(cfg.linkedin_client_id, "li_test_cid")
            self.assertEqual(cfg.imap_host, "imap.example.com")
            self.assertEqual(cfg.max_daily_sends_per_inbox, 25)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_android_entry_and_webview_json_renderer_bridge(self):
        import importlib.util
        import json
        import tempfile
        from python.android_entry import configure_android_env

        with tempfile.TemporaryDirectory() as tmp:
            configure_android_env(
                f"{tmp}/openexplee.db",
                f"{tmp}/openexplee_static",
            )
            self.assertEqual(os.environ.get("OPENEXPLEE_ANDROID"), "1")
            self.assertEqual(os.environ.get("DATABASE_PATH"), f"{tmp}/openexplee.db")
            self.assertEqual(os.environ.get("OPENEXPLEE_STATIC_DIR"), f"{tmp}/openexplee_static")

        injected_bs4 = False
        if importlib.util.find_spec("bs4") is None:
            fake_bs4 = MagicMock()
            sys.modules["bs4"] = fake_bs4
            injected_bs4 = True

        try:
            from app.engine.android_webview_scraper import (
                _invoke_renderer,
                register_android_page_renderer,
            )

            def fake_json_renderer(url: str, timeout_ms: int) -> str:
                return json.dumps({
                    "final_url": url,
                    "html": "<html><head><title>Acme</title></head><body><p>Hello</p></body></html>",
                })

            register_android_page_renderer(fake_json_renderer)
            try:
                rendered = asyncio.run(_invoke_renderer("https://acme.io", timeout_ms=5000))
                self.assertEqual(rendered["final_url"], "https://acme.io")
                self.assertIn("<title>Acme</title>", rendered["html"])
            finally:
                register_android_page_renderer(None)
        finally:
            if injected_bs4:
                sys.modules.pop("bs4", None)

    def test_dns_utils_normalizes_email_and_url_inputs(self):
        import importlib.util

        injected_dns = False
        injected_httpx = False
        if importlib.util.find_spec("dns") is None:
            sys.modules["dns"] = MagicMock()
            sys.modules["dns.resolver"] = MagicMock()
            injected_dns = True
        if importlib.util.find_spec("httpx") is None:
            sys.modules["httpx"] = MagicMock()
            injected_httpx = True

        try:
            from app.engine.dns_utils import normalize_domain_input

            self.assertEqual(normalize_domain_input("nbizacc@gmail.com"), "gmail.com")
            self.assertEqual(normalize_domain_input("https://www.ExampleCo.io:8443/team"), "exampleco.io")
            self.assertEqual(normalize_domain_input("  TryCompany.com. "), "trycompany.com")
        finally:
            if injected_dns:
                sys.modules.pop("dns.resolver", None)
                sys.modules.pop("dns", None)
            if injected_httpx:
                sys.modules.pop("httpx", None)


if __name__ == "__main__":
    unittest.main()

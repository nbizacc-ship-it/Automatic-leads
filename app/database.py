import aiosqlite
import os
from pathlib import Path
from typing import Dict, Any, List, Optional
from app.config import settings

DB_FILE = Path(settings.database_path)


async def init_db():
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute("PRAGMA foreign_keys=ON;")

        # Campaigns Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            icp_prompt TEXT NOT NULL,
            target_industry TEXT,
            status TEXT DEFAULT 'draft',
            value_proposition TEXT,
            reply_to_email TEXT,
            cc_email TEXT,
            total_leads INTEGER DEFAULT 0,
            sent_count INTEGER DEFAULT 0,
            hot_leads_count INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Leads Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER REFERENCES campaigns(id) ON DELETE CASCADE,
            company_name TEXT,
            company_domain TEXT,
            website_url TEXT,
            contact_name TEXT,
            first_name TEXT,
            last_name TEXT,
            job_title TEXT,
            email TEXT,
            verification_status TEXT DEFAULT 'unverified',
            verification_reason TEXT,
            personalized_subject TEXT,
            personalized_body TEXT,
            status TEXT DEFAULT 'discovered',
            is_hot_lead BOOLEAN DEFAULT 0,
            sent_at TIMESTAMP,
            sent_from_inbox TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Inboxes / Sending Accounts Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS inboxes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            display_name TEXT,
            provider TEXT NOT NULL,
            smtp_host TEXT NOT NULL,
            smtp_port INTEGER NOT NULL DEFAULT 587,
            smtp_user TEXT NOT NULL,
            smtp_password TEXT NOT NULL,
            reply_to TEXT,
            cc_email TEXT,
            use_tls BOOLEAN DEFAULT 1,
            daily_quota INTEGER DEFAULT 35,
            sent_today INTEGER DEFAULT 0,
            last_sent_at TIMESTAMP,
            status TEXT DEFAULT 'active',
            health_score INTEGER DEFAULT 100,
            error_message TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Warmup Log Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS warmup_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inbox_id INTEGER REFERENCES inboxes(id) ON DELETE CASCADE,
            action TEXT,
            peer_address TEXT,
            status TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # App Settings Key-Value Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """)

        # Suppression / Deduplication List Table (emails & domains never to contact)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS suppression_list (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_type TEXT NOT NULL DEFAULT 'email',
            value TEXT UNIQUE NOT NULL,
            reason TEXT DEFAULT 'manual',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Conversation history: every email in or out, one row each
        await db.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER REFERENCES leads(id) ON DELETE CASCADE,
            direction TEXT NOT NULL,
            message_id TEXT UNIQUE,
            subject TEXT,
            body TEXT,
            intent TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Research Lab records: stores company-website-origin data, user-authored notes,
        # provenance metadata, review state, and lead association.
        await db.execute("""
        CREATE TABLE IF NOT EXISTS research_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_type TEXT DEFAULT 'company_website',
            canonical_website_url TEXT NOT NULL,
            website_domain TEXT NOT NULL,
            website_title TEXT DEFAULT '',
            description TEXT DEFAULT '',
            content_summary TEXT DEFAULT '',
            found_emails_json TEXT DEFAULT '[]',
            linkedin_links_json TEXT DEFAULT '[]',
            manual_linkedin_notes TEXT DEFAULT '',
            lead_id INTEGER REFERENCES leads(id) ON DELETE SET NULL,
            lead_label TEXT DEFAULT '',
            review_status TEXT DEFAULT 'pending_review',
            reviewed_at TIMESTAMP,
            provenance_json TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        await db.execute("CREATE INDEX IF NOT EXISTS idx_research_domain ON research_records(website_domain);")

        # Server-side OAuth integration tokens (stored locally in app-private SQLite, never exposed to client JS)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS integration_tokens (
            provider TEXT PRIMARY KEY,
            access_token TEXT NOT NULL,
            scopes TEXT DEFAULT '',
            profile_json TEXT DEFAULT '{}',
            expires_at TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Safe Schema Migrations for existing DBs
        for table, col, col_type in [
            ("campaigns", "reply_to_email", "TEXT"),
            ("campaigns", "cc_email", "TEXT"),
            ("campaigns", "inbox_id", "INTEGER"),
            ("campaigns", "booking_url", "TEXT"),
            ("campaigns", "hot_leads_count", "INTEGER DEFAULT 0"),
            ("campaigns", "workspace", "TEXT DEFAULT 'Viktron.ai'"),
            ("campaigns", "auto_send", "INTEGER DEFAULT 1"),
            ("leads", "is_hot_lead", "BOOLEAN DEFAULT 0"),
            ("leads", "followup_step", "INTEGER DEFAULT 0"),
            ("leads", "next_followup_at", "TIMESTAMP"),
            ("leads", "reply_intent", "TEXT"),
            ("leads", "fit_score", "INTEGER"),
            ("leads", "fit_reason", "TEXT"),
            ("leads", "auto_replies_sent", "INTEGER DEFAULT 0"),
            ("leads", "linkedin_url", "TEXT"),
            ("leads", "research_notes", "TEXT"),
            ("inboxes", "reply_to", "TEXT"),
            ("inboxes", "cc_email", "TEXT"),
            ("inboxes", "imap_host", "TEXT"),
            ("campaigns", "sender_name", "TEXT"),
            ("campaigns", "last_discovered_at", "TIMESTAMP"),
            ("research_records", "source_type", "TEXT DEFAULT 'company_website'"),
            ("research_records", "lead_id", "INTEGER"),
            ("research_records", "lead_label", "TEXT DEFAULT ''"),
            ("research_records", "review_status", "TEXT DEFAULT 'pending_review'"),
            ("research_records", "reviewed_at", "TIMESTAMP"),
        ]:
            try:
                await db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type};")
            except Exception:
                continue
            if col == "auto_send":
                # Before this column, "(drafts)" in the name kept a campaign manual. Keep that choice.
                await db.execute("UPDATE campaigns SET auto_send = 0 WHERE name LIKE '%(drafts)%'")

        # A discovery task dies with the server. On start, nothing can still be discovering.
        await db.execute(
            "UPDATE campaigns SET status = CASE WHEN EXISTS(SELECT 1 FROM leads WHERE campaign_id = campaigns.id) "
            "THEN 'ready' ELSE 'error' END WHERE status = 'discovering'")
        await db.commit()


async def get_db_connection() -> aiosqlite.Connection:
    conn = await aiosqlite.connect(DB_FILE)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA journal_mode=WAL;")
    await conn.execute("PRAGMA busy_timeout = 10000;")
    await conn.execute("PRAGMA foreign_keys=ON;")
    return conn


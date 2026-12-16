import 'dotenv/config';
import crypto from 'node:crypto';
import express from 'express';
import cookieParser from 'cookie-parser';
import fs from 'node:fs';
import path from 'node:path';
import { GoogleGenAI } from '@google/genai';
import { createServer as createViteServer } from 'vite';
import {
  DisallowedResearchUrlError,
  extractHtmlSummary,
  validateCompanyWebsiteUrl,
} from './src/lib/researchPolicy';
import {
  hasLinkedInProfileScope,
  parseLinkedInScopes,
} from './src/lib/linkedinOAuth';
import {
  SESSION_COOKIE_NAME,
  STATE_COOKIE_NAME,
  consumeOAuthState,
  createOAuthState,
  deleteSessionToken,
  getRedirectUri,
  getSessionEntry,
  isAllowedRequestOrigin,
  renderOAuthCallbackHtml,
  saveSessionToken,
} from './server/oauthHelpers';

export interface ResearchRecord {
  id: number;
  source_type: string;
  canonical_website_url: string;
  website_domain: string;
  website_title: string;
  description: string;
  content_summary: string;
  found_emails: string[];
  linkedin_links: string[];
  manual_linkedin_notes: string;
  lead_label: string;
  review_status: 'pending_review' | 'reviewed';
  reviewed_at: string | null;
  provenance: Record<string, string>;
  created_at: string;
  updated_at: string;
}

const DATA_DIR = path.resolve(process.cwd(), 'data');
const STORE_PATH = path.join(DATA_DIR, 'research_preview.json');

const LINKEDIN_AUTHORIZE_URL = 'https://www.linkedin.com/oauth/v2/authorization';
const LINKEDIN_TOKEN_URL = 'https://www.linkedin.com/oauth/v2/accessToken';
const LINKEDIN_USERINFO_URL = 'https://api.linkedin.com/v2/userinfo';

const SEED_RECORDS: ResearchRecord[] = [
  {
    id: 1,
    source_type: 'company_website',
    canonical_website_url: 'https://modal.com/',
    website_domain: 'modal.com',
    website_title: 'Modal: High-performance AI infrastructure',
    description: 'Run generative AI models, large-scale batch jobs, and serverless GPU containers.',
    content_summary:
      'Modal gives AI and platform engineering teams sub-second cold starts for GPU inference, fine-tuning, and batch compute.',
    found_emails: ['hello@modal.com'],
    linkedin_links: ['https://www.linkedin.com/company/modal-labs'],
    manual_linkedin_notes: '',
    lead_label: '',
    review_status: 'reviewed',
    reviewed_at: '2026-12-15T10:05:00.000Z',
    provenance: {
      canonical_website_url: 'company_website',
      website_domain: 'company_website',
      website_title: 'company_website',
      description: 'company_website',
      content_summary: 'company_website',
      found_emails: 'company_website',
      linkedin_links: 'company_website_outbound_anchor',
    },
    created_at: '2026-12-15T10:00:00.000Z',
    updated_at: '2026-12-15T10:00:00.000Z',
  },
];

function hydrateRecord(raw: Partial<ResearchRecord>): ResearchRecord {
  return {
    id: Number(raw.id || 0),
    source_type: raw.source_type || 'company_website',
    canonical_website_url: raw.canonical_website_url || '',
    website_domain: raw.website_domain || '',
    website_title: raw.website_title || '',
    description: raw.description || '',
    content_summary: raw.content_summary || '',
    found_emails: Array.isArray(raw.found_emails) ? raw.found_emails : [],
    linkedin_links: Array.isArray(raw.linkedin_links) ? raw.linkedin_links : [],
    manual_linkedin_notes: raw.manual_linkedin_notes || '',
    lead_label: raw.lead_label || '',
    review_status: raw.review_status === 'reviewed' ? 'reviewed' : 'pending_review',
    reviewed_at: raw.reviewed_at ?? null,
    provenance: raw.provenance && typeof raw.provenance === 'object' ? raw.provenance : {},
    created_at: raw.created_at || new Date().toISOString(),
    updated_at: raw.updated_at || new Date().toISOString(),
  };
}

function loadRecords(): ResearchRecord[] {
  try {
    if (!fs.existsSync(STORE_PATH)) {
      fs.mkdirSync(DATA_DIR, { recursive: true });
      fs.writeFileSync(STORE_PATH, JSON.stringify(SEED_RECORDS, null, 2));
      return [...SEED_RECORDS];
    }
    const raw = fs.readFileSync(STORE_PATH, 'utf-8');
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map(hydrateRecord) : [...SEED_RECORDS];
  } catch {
    return [...SEED_RECORDS];
  }
}

function saveRecords(records: ResearchRecord[]): void {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  fs.writeFileSync(STORE_PATH, JSON.stringify(records, null, 2));
}

async function safeFetchWebsiteHtml(rawUrl: string): Promise<{ finalUrl: string; html: string }> {
  let currentUrl = validateCompanyWebsiteUrl(rawUrl);
  const maxRedirects = 5;
  const maxBytes = 2 * 1024 * 1024;

  for (let hop = 0; hop <= maxRedirects; hop++) {
    const resp = await fetch(currentUrl, {
      method: 'GET',
      redirect: 'manual',
      headers: {
        'User-Agent': 'OpenExplee-ResearchLab/1.0 (+https://github.com/vikasvardhanv/openexplee)',
        Accept: 'text/html,application/xhtml+xml',
      },
      signal: AbortSignal.timeout(10000),
    });

    if (resp.status >= 300 && resp.status < 400) {
      const loc = resp.headers.get('location');
      if (!loc) {
        return { finalUrl: currentUrl, html: await resp.text() };
      }
      const nextResolved = new URL(loc, currentUrl).toString();
      currentUrl = validateCompanyWebsiteUrl(nextResolved);
      continue;
    }

    if (!resp.ok) {
      throw new Error(`Website responded with HTTP ${resp.status}`);
    }

    const text = await resp.text();
    if (Buffer.byteLength(text, 'utf8') > maxBytes) {
      return { finalUrl: currentUrl, html: text.slice(0, maxBytes) };
    }
    return { finalUrl: currentUrl, html: text };
  }

  throw new DisallowedResearchUrlError('Too many redirects while fetching company website.');
}

function getLinkedInConfig() {
  const clientId = (process.env['LINKEDIN_CLIENT_ID'] || '').trim();
  const clientSecret = (process.env['LINKEDIN_CLIENT_SECRET'] || '').trim();
  const scopes = parseLinkedInScopes(process.env['LINKEDIN_OAUTH_SCOPES']);
  return {
    configured: Boolean(clientId && clientSecret),
    clientId,
    clientSecret,
    scopes,
  };
}

async function fetchLinkedInMemberProfile(accessToken: string, grantedScopes: string[]) {
  if (!hasLinkedInProfileScope(grantedScopes)) {
    return {
      profile: null,
      permissionError: 'Granted LinkedIn scopes do not include approved profile scope (openid / profile).',
    };
  }
  const resp = await fetch(LINKEDIN_USERINFO_URL, {
    headers: {
      Authorization: `Bearer ${accessToken}`,
      Accept: 'application/json',
    },
    signal: AbortSignal.timeout(10000),
  });
  let data: Record<string, unknown> = {};
  try {
    data = (await resp.json()) as Record<string, unknown>;
  } catch {
    data = {};
  }
  if (resp.status === 401 || resp.status === 403) {
    return {
      profile: null,
      permissionError: String(data['message'] || 'LinkedIn API permission denied for profile endpoint.'),
      unauthorized: resp.status === 401,
    };
  }
  if (!resp.ok) {
    return {
      profile: null,
      permissionError: `LinkedIn API returned HTTP ${resp.status}.`,
    };
  }
  return {
    profile: {
      sub: String(data['sub'] || ''),
      name: String(data['name'] || '').trim(),
      given_name: String(data['given_name'] || '').trim(),
      family_name: String(data['family_name'] || '').trim(),
      email: grantedScopes.includes('email') ? String(data['email'] || '').trim() : '',
      source: 'linkedin_oauth_api',
    },
    permissionError: null,
  };
}

async function createServer() {
  const app = express();
  app.set('trust proxy', 1);
  app.use(express.json({ limit: '512kb' }));
  app.use(cookieParser());

  const BASE_COOKIE_OPTIONS = {
    httpOnly: true,
    secure: true,
    sameSite: 'none' as const,
    path: '/',
  };

  const STATE_COOKIE_BASE = {
    httpOnly: true,
    secure: true,
    sameSite: 'none' as const,
    path: '/auth/callback',
  };

  app.get('/api/core/status', (_req, res) => {
    const requiredFiles = [
      'app/main.py',
      'app/config.py',
      'app/database.py',
      'app/engine/research_policy.py',
      'app/engine/linkedin_oauth.py',
      'app/engine/safe_http.py',
      'app/engine/android_webview_scraper.py',
      'app/engine/scraper.py',
      'app/api/research_addon.py',
      'app/static/index.html',
      'python/android_entry.py',
      'app-requirements-android.txt',
      'tests/test_research_policy.py',
      'docs/INTEGRATIONS_SETUP.md',
    ];
    const files = requiredFiles.map((f) => ({
      path: f,
      exists: fs.existsSync(path.resolve(process.cwd(), f)),
    }));
    const obscuraRemoved =
      !fs.existsSync(path.resolve(process.cwd(), 'app/engine/obscura.py')) &&
      !fs.existsSync(path.resolve(process.cwd(), 'scripts/install_obscura.sh'));
    const liCfg = getLinkedInConfig();
    res.json({
      ok: files.every((f) => f.exists) && obscuraRemoved,
      obscuraRemoved,
      geminiConfigured: Boolean(process.env.GEMINI_API_KEY && process.env.GEMINI_API_KEY !== 'MY_GEMINI_API_KEY'),
      linkedinOAuthConfigured: liCfg.configured,
      files,
    });
  });

  app.get('/api/research/integrations/status', async (req, res) => {
    const liCfg = getLinkedInConfig();
    const sid = req.cookies?.[SESSION_COOKIE_NAME] as string | undefined;
    const session = getSessionEntry(sid);

    let authorizedProfile: Record<string, string> | null = null;
    let permissionError: string | null = null;
    let connected = Boolean(session);

    if (session) {
      try {
        const result = await fetchLinkedInMemberProfile(session.accessToken, session.grantedScopes);
        authorizedProfile = result.profile;
        permissionError = result.permissionError;
        if (result.unauthorized) {
          deleteSessionToken(sid);
          connected = false;
        }
      } catch {
        permissionError = 'Could not reach LinkedIn member profile API.';
      }
    }

    res.json({
      linkedin: {
        configured: liCfg.configured,
        connected,
        requested_scopes: liCfg.scopes,
        granted_scopes: session?.grantedScopes || [],
        authorized_profile: authorizedProfile,
        permission_error: permissionError,
        callback_url: getRedirectUri('/auth/callback'),
        scraping_blocked: true,
      },
    });
  });

  // LinkedIn OAuth 2.0 Routes (iframe-safe popup flow)
  app.get(['/api/auth/linkedin/url', '/api/auth/url'], (_req, res) => {
    const liCfg = getLinkedInConfig();
    const redirectUri = getRedirectUri('/auth/callback');
    if (!liCfg.configured) {
      res.status(400).json({
        detail: {
          code: 'MISSING_CREDENTIALS',
          message: 'LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET are not configured in Settings > Secrets.',
          redirect_uri: redirectUri,
        },
      });
      return;
    }

    const { state, nonce } = createOAuthState();
    res.cookie(STATE_COOKIE_NAME, nonce, {
      ...STATE_COOKIE_BASE,
      maxAge: 10 * 60 * 1000,
    });

    const params = new URLSearchParams({
      response_type: 'code',
      client_id: liCfg.clientId,
      redirect_uri: redirectUri,
      scope: liCfg.scopes.join(' '),
      state,
    });
    res.json({ url: `${LINKEDIN_AUTHORIZE_URL}?${params.toString()}`, redirect_uri: redirectUri, scopes: liCfg.scopes });
  });

  app.get(['/auth/callback', '/auth/callback/'], async (req, res) => {
    const error = typeof req.query['error'] === 'string' ? req.query['error'] : undefined;
    const errorDescription = typeof req.query['error_description'] === 'string' ? req.query['error_description'] : undefined;
    const code = typeof req.query['code'] === 'string' ? req.query['code'] : undefined;
    const state = typeof req.query['state'] === 'string' ? req.query['state'] : undefined;
    const stateNonce = req.cookies?.[STATE_COOKIE_NAME] as string | undefined;

    res.clearCookie(STATE_COOKIE_NAME, STATE_COOKIE_BASE);

    if (error || !code || !consumeOAuthState(state, stateNonce)) {
      res.status(400).type('html').send(renderOAuthCallbackHtml(false, errorDescription || error || 'Invalid or expired OAuth state'));
      return;
    }

    const liCfg = getLinkedInConfig();
    if (!liCfg.configured) {
      res.status(400).type('html').send(renderOAuthCallbackHtml(false, 'LinkedIn OAuth credentials missing on server'));
      return;
    }

    try {
      const tokenResp = await fetch(LINKEDIN_TOKEN_URL, {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/x-www-form-urlencoded',
        },
        body: new URLSearchParams({
          grant_type: 'authorization_code',
          code,
          redirect_uri: getRedirectUri('/auth/callback'),
          client_id: liCfg.clientId,
          client_secret: liCfg.clientSecret,
        }),
        signal: AbortSignal.timeout(12000),
      });

      const tokenData = (await tokenResp.json()) as {
        access_token?: string;
        scope?: string;
        error?: string;
        error_description?: string;
      };
      if (!tokenResp.ok || !tokenData.access_token) {
        throw new Error(tokenData.error_description || tokenData.error || 'Token exchange failed');
      }

      const grantedScopes = parseLinkedInScopes(tokenData.scope || liCfg.scopes.join(' '));
      const sessionId = crypto.randomBytes(32).toString('hex');
      saveSessionToken(sessionId, tokenData.access_token, grantedScopes);

      res.cookie(SESSION_COOKIE_NAME, sessionId, {
        ...BASE_COOKIE_OPTIONS,
        maxAge: 7 * 24 * 60 * 60 * 1000,
      });
      res.type('html').send(renderOAuthCallbackHtml(true));
    } catch (err) {
      console.error('LinkedIn OAuth callback error:', err instanceof Error ? err.message : err);
      res.status(500).type('html').send(renderOAuthCallbackHtml(false, err instanceof Error ? err.message : 'Token exchange failed'));
    }
  });

  app.get(['/api/auth/linkedin/status', '/api/auth/status'], async (req, res) => {
    const liCfg = getLinkedInConfig();
    const sid = req.cookies?.[SESSION_COOKIE_NAME] as string | undefined;
    const session = getSessionEntry(sid);
    if (!session) {
      res.json({
        configured: liCfg.configured,
        connected: false,
        requested_scopes: liCfg.scopes,
        granted_scopes: [],
        authorized_profile: null,
        permission_error: null,
        callback_url: getRedirectUri('/auth/callback'),
      });
      return;
    }

    try {
      const result = await fetchLinkedInMemberProfile(session.accessToken, session.grantedScopes);
      if (result.unauthorized) {
        deleteSessionToken(sid);
      }
      res.json({
        configured: liCfg.configured,
        connected: !result.unauthorized,
        requested_scopes: liCfg.scopes,
        granted_scopes: session.grantedScopes,
        authorized_profile: result.profile,
        permission_error: result.permissionError,
        callback_url: getRedirectUri('/auth/callback'),
      });
    } catch {
      res.json({
        configured: liCfg.configured,
        connected: true,
        requested_scopes: liCfg.scopes,
        granted_scopes: session.grantedScopes,
        authorized_profile: null,
        permission_error: 'Unable to reach LinkedIn profile endpoint.',
        callback_url: getRedirectUri('/auth/callback'),
      });
    }
  });

  app.post(['/api/auth/linkedin/logout', '/api/auth/logout'], (req, res) => {
    if (!isAllowedRequestOrigin(req.headers.origin)) {
      res.status(403).json({ error: 'Forbidden origin' });
      return;
    }
    const sid = req.cookies?.[SESSION_COOKIE_NAME] as string | undefined;
    deleteSessionToken(sid);
    res.clearCookie(SESSION_COOKIE_NAME, BASE_COOKIE_OPTIONS);
    res.json({ ok: true });
  });

  app.post('/api/research/validate-url', (req, res) => {
    const url = typeof req.body?.url === 'string' ? req.body.url : '';
    try {
      const normalized = validateCompanyWebsiteUrl(url);
      res.json({ allowed: true, normalized_url: normalized });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Invalid URL';
      res.status(400).json({ allowed: false, detail: message });
    }
  });

  app.get('/api/research', (_req, res) => {
    const records = loadRecords().sort((a, b) => b.id - a.id);
    res.json(records);
  });

  app.get('/api/research/:id', (req, res) => {
    const id = Number(req.params.id);
    const rec = loadRecords().find((r) => r.id === id);
    if (!rec) {
      res.status(404).json({ detail: 'Research record not found' });
      return;
    }
    res.json(rec);
  });

  app.post('/api/research/website', async (req, res) => {
    const rawUrl = typeof req.body?.url === 'string' ? req.body.url : '';
    const sourceType = typeof req.body?.source_type === 'string' && req.body.source_type.trim()
      ? req.body.source_type.trim().slice(0, 64)
      : 'company_website';
    const leadLabel = typeof req.body?.lead_label === 'string' ? req.body.lead_label.trim().slice(0, 200) : '';
    const userConfirmedUrl = req.body?.user_confirmed_url !== false;

    if (!userConfirmedUrl) {
      res.status(400).json({ detail: 'Explicit user confirmation of the company website URL is required.' });
      return;
    }

    let validatedUrl: string;
    try {
      validatedUrl = validateCompanyWebsiteUrl(rawUrl);
    } catch (err) {
      res.status(400).json({ detail: err instanceof Error ? err.message : 'URL disallowed by policy' });
      return;
    }

    try {
      const { finalUrl, html } = await safeFetchWebsiteHtml(validatedUrl);
      const summary = extractHtmlSummary(html, finalUrl);
      const canonicalUrl = summary.canonicalUrl || finalUrl;
      const canonicalOrigin = summary.canonicalUrl ? 'company_website' : 'user_confirmed_url';
      const domain = new URL(canonicalUrl).host.replace(/^www\./, '').toLowerCase();

      const provenance: Record<string, string> = {
        canonical_website_url: canonicalOrigin,
        website_domain: 'company_website',
        website_title: 'company_website',
        description: 'company_website',
        content_summary: 'company_website',
        found_emails: 'company_website',
        linkedin_links: 'company_website_outbound_anchor',
      };

      const records = loadRecords();
      const nextId = records.reduce((max, r) => Math.max(max, r.id), 0) + 1;
      const now = new Date().toISOString();
      const record: ResearchRecord = {
        id: nextId,
        source_type: sourceType,
        canonical_website_url: canonicalUrl,
        website_domain: domain,
        website_title: summary.title || domain,
        description: summary.description,
        content_summary: summary.contentSummary,
        found_emails: summary.foundEmails,
        linkedin_links: summary.linkedinLinks,
        manual_linkedin_notes: '',
        lead_label: leadLabel,
        review_status: 'pending_review',
        reviewed_at: null,
        provenance,
        created_at: now,
        updated_at: now,
      };
      records.push(record);
      saveRecords(records);

      res.json({ ok: true, crawler: 'safe_http_preview', record });
    } catch (err) {
      if (err instanceof DisallowedResearchUrlError) {
        res.status(400).json({ detail: err.message });
        return;
      }
      res.status(502).json({
        detail: `Could not extract website (${err instanceof Error ? err.message : 'network error'}). Use manual browser review if blocked.`,
      });
    }
  });

  app.patch('/api/research/:id/linkedin-notes', (req, res) => {
    const id = Number(req.params.id);
    const notes = typeof req.body?.manual_linkedin_notes === 'string'
      ? req.body.manual_linkedin_notes.trim().slice(0, 2000)
      : '';
    const hasLeadLabel = typeof req.body?.lead_label === 'string';
    const leadLabel = hasLeadLabel ? req.body.lead_label.trim().slice(0, 200) : undefined;

    const records = loadRecords();
    const idx = records.findIndex((r) => r.id === id);
    if (idx === -1) {
      res.status(404).json({ detail: 'Research record not found' });
      return;
    }

    const updated = { ...records[idx] };
    updated.manual_linkedin_notes = notes;
    if (leadLabel !== undefined) {
      updated.lead_label = leadLabel;
    }
    updated.provenance = { ...updated.provenance };
    if (notes) {
      updated.provenance.manual_linkedin_notes = 'user_note';
    } else {
      delete updated.provenance.manual_linkedin_notes;
    }
    updated.updated_at = new Date().toISOString();
    records[idx] = updated;
    saveRecords(records);

    res.json({ ok: true, record: updated });
  });

  app.patch('/api/research/:id/review', (req, res) => {
    const id = Number(req.params.id);
    const nextStatus = req.body?.review_status === 'reviewed' ? 'reviewed' : 'pending_review';
    const records = loadRecords();
    const idx = records.findIndex((r) => r.id === id);
    if (idx === -1) {
      res.status(404).json({ detail: 'Research record not found' });
      return;
    }
    const now = new Date().toISOString();
    const updated: ResearchRecord = {
      ...records[idx],
      review_status: nextStatus,
      reviewed_at: nextStatus === 'reviewed' ? now : null,
      updated_at: now,
    };
    records[idx] = updated;
    saveRecords(records);
    res.json({ ok: true, record: updated });
  });

  app.post('/api/research/plan', async (req, res) => {
    const rawIds = Array.isArray(req.body?.record_ids) ? req.body.record_ids : [];
    const recordIds = Array.from(new Set(rawIds.map((x: unknown) => Number(x)).filter((n: number) => Number.isInteger(n) && n > 0))).slice(0, 10);
    const valueProp = typeof req.body?.value_proposition === 'string' ? req.body.value_proposition.trim() : '';
    const productName = typeof req.body?.product_name === 'string' && req.body.product_name.trim()
      ? req.body.product_name.trim()
      : 'OpenExplee User Offer';
    const requireReviewed = req.body?.require_reviewed === true;

    if (!recordIds.length) {
      res.status(400).json({ detail: 'Select at least 1 saved research record.' });
      return;
    }
    if (!valueProp) {
      res.status(400).json({ detail: 'Value proposition is required.' });
      return;
    }

    const selected = loadRecords().filter((r) => recordIds.includes(r.id));
    if (!selected.length) {
      res.status(404).json({ detail: 'No matching research records found.' });
      return;
    }

    const unreviewedIds = selected.filter((r) => r.review_status !== 'reviewed').map((r) => r.id);
    if (requireReviewed && unreviewedIds.length > 0) {
      res.status(400).json({ detail: 'Review selected research records before generating a draft campaign plan.' });
      return;
    }

    let plan: {
      campaign_name: string;
      target_icp_summary: string;
      pain_points: string[];
      messaging_angles: string[];
      suggested_emails: Array<{ domain: string; subject: string; hook: string }>;
      source: string;
    } | null = null;

    const apiKey = process.env.GEMINI_API_KEY;
    if (apiKey && apiKey !== 'MY_GEMINI_API_KEY') {
      try {
        const ai = new GoogleGenAI({ apiKey });
        const context = selected
          .map(
            (r) =>
              `- Domain: ${r.website_domain} | Title: ${r.website_title} | Lead: ${r.lead_label || 'N/A'}\n  Desc: ${r.description}\n  Summary: ${r.content_summary.slice(0, 700)}\n  User Notes: ${r.manual_linkedin_notes}`,
          )
          .join('\n');
        const response = await ai.models.generateContent({
          model: 'gemini-2.5-flash',
          contents:
            `Prepare a DRAFT-ONLY B2B outbound ICP/campaign plan preview.\nProduct: ${productName}\nValue Proposition: ${valueProp}\n\nResearched Accounts:\n${context}\n\n` +
            `Return ONLY valid JSON with keys: campaign_name (string), target_icp_summary (string), pain_points (string[]), messaging_angles (string[]), suggested_emails ({domain, subject, hook}[]).`,
          config: { responseMimeType: 'application/json' },
        });
        const text = response.text || '';
        const parsed = JSON.parse(text);
        if (parsed && parsed.campaign_name) {
          plan = {
            campaign_name: String(parsed.campaign_name),
            target_icp_summary: String(parsed.target_icp_summary || ''),
            pain_points: Array.isArray(parsed.pain_points) ? parsed.pain_points.slice(0, 6).map(String) : [],
            messaging_angles: Array.isArray(parsed.messaging_angles) ? parsed.messaging_angles.slice(0, 6).map(String) : [],
            suggested_emails: Array.isArray(parsed.suggested_emails) ? parsed.suggested_emails.slice(0, 10) : [],
            source: 'gemini',
          };
        }
      } catch (err) {
        console.warn('[Research Plan Gemini fallback]', err instanceof Error ? err.message : err);
      }
    }

    if (!plan) {
      plan = {
        campaign_name: `${productName} — Draft Cohort (${selected.length} accounts)`,
        target_icp_summary: `Accounts aligned with ${valueProp.slice(0, 160)} across ${selected.map((s) => s.website_domain).join(', ')}.`,
        pain_points: [
          'Scaling personalized outbound without manual prospect data entry',
          'Connecting company website context directly to concise buyer pain points',
        ],
        messaging_angles: [
          `Open with a concrete observation from each company's own site tied to: ${valueProp.slice(0, 120)}`,
          'Invite a quick 15-minute discovery conversation without generic pitch boilerplate',
        ],
        suggested_emails: selected.map((r) => {
          const shortName = (r.website_title || '').split(/[:|\-–—]/)[0].trim();
          const label = shortName && shortName.length <= 36 ? shortName : r.website_domain;
          return {
            domain: r.website_domain,
            subject: `Quick question for ${label}`,
            hook: `Noticed ${r.website_domain}${r.description ? ` (${r.description.slice(0, 80)})` : ''} — ${valueProp.slice(0, 110)}`,
          };
        }),
        source: 'deterministic_fallback',
      };
    }

    res.json({
      preview_only: true,
      campaign_created: false,
      auto_send_activated: false,
      emails_sent: 0,
      record_ids: selected.map((s) => s.id),
      unreviewed_record_ids: unreviewedIds,
      plan,
    });
  });

  if (process.env.NODE_ENV === 'production') {
    const distPath = path.resolve(process.cwd(), 'dist');
    app.use(express.static(distPath));
    app.get(/.*/, (_req, res) => {
      res.sendFile(path.join(distPath, 'index.html'));
    });
  } else {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  }

  const port = 3000;
  app.listen(port, '0.0.0.0', () => {
    console.log(`OpenExplee Research Lab preview server running on http://0.0.0.0:${port}`);
  });
}

createServer();

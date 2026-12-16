import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  FileText,
  Globe,
  Link2,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  UserCheck,
} from 'lucide-react';
import { DisallowedResearchUrlError, validateCompanyWebsiteUrl } from '../lib/researchPolicy';
import { isTrustedOAuthOrigin } from '../lib/linkedinOAuth';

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

interface IntegrationsStatus {
  linkedin: {
    configured: boolean;
    connected: boolean;
    requested_scopes: string[];
    granted_scopes: string[];
    authorized_profile: {
      sub: string;
      name: string;
      email?: string;
      source: string;
    } | null;
    permission_error: string | null;
    callback_url: string;
    scraping_blocked: boolean;
  };
}

interface DraftPlanResponse {
  preview_only: boolean;
  campaign_created: boolean;
  auto_send_activated: boolean;
  emails_sent: number;
  record_ids: number[];
  unreviewed_record_ids?: number[];
  plan: {
    campaign_name: string;
    target_icp_summary: string;
    pain_points: string[];
    messaging_angles: string[];
    suggested_emails: Array<{ domain: string; subject: string; hook: string }>;
    source: string;
  };
}

function safeExternalHref(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.toString() : undefined;
  } catch {
    return undefined;
  }
}

export function ResearchLabView() {
  const [records, setRecords] = useState<ResearchRecord[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  // LinkedIn OAuth status
  const [integrations, setIntegrations] = useState<IntegrationsStatus | null>(null);
  const [liConnecting, setLiConnecting] = useState(false);
  const [liNotice, setLiNotice] = useState<string | null>(null);
  const popupRef = useRef<Window | null>(null);
  const pollTimerRef = useRef<number | null>(null);

  // Website Research Intake
  const [urlInput, setUrlInput] = useState('');
  const [leadIntakeInput, setLeadIntakeInput] = useState('');
  const [urlConfirmed, setUrlConfirmed] = useState(true);
  const [researchBusy, setResearchBusy] = useState(false);

  // Detail Notes & Review
  const [notesDraft, setNotesDraft] = useState('');
  const [leadLabelDraft, setLeadLabelDraft] = useState('');
  const [savingNotes, setSavingNotes] = useState(false);
  const [togglingReview, setTogglingReview] = useState(false);

  // Preview Campaign Plan
  const [valueProp, setValueProp] = useState(
    'Automated B2B outreach and website intelligence running privately on your own device.',
  );
  const [planBusy, setPlanBusy] = useState(false);
  const [draftPlan, setDraftPlan] = useState<DraftPlanResponse | null>(null);

  const [banner, setBanner] = useState<{ kind: 'success' | 'error'; text: string } | null>(null);

  const activeRecord = records.find((r) => r.id === activeId) || null;

  const stopPopupPolling = () => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  async function fetchIntegrationsStatus() {
    try {
      const res = await fetch('/api/research/integrations/status', { credentials: 'include' });
      if (!res.ok) return;
      const data: IntegrationsStatus = await res.json();
      setIntegrations(data);
    } catch {
      // Keep graceful UI fallback
    }
  }

  async function fetchRecords(selectId?: number) {
    setLoadingList(true);
    try {
      const res = await fetch('/api/research');
      if (!res.ok) throw new Error('Failed to load research records');
      const data: ResearchRecord[] = await res.json();
      setRecords(data);
      const targetId = selectId ?? (data.some((r) => r.id === activeId) ? activeId : data[0]?.id ?? null);
      setActiveId(targetId);
      const target = data.find((r) => r.id === targetId);
      setNotesDraft(target?.manual_linkedin_notes || '');
      setLeadLabelDraft(target?.lead_label || '');
      if (data.length > 0 && selectedIds.length === 0) {
        setSelectedIds([data[0].id]);
      }
    } catch (err) {
      setBanner({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Unable to load records.',
      });
    } finally {
      setLoadingList(false);
    }
  }

  useEffect(() => {
    fetchRecords();
    fetchIntegrationsStatus();

    const handleMessage = (event: MessageEvent) => {
      if (!isTrustedOAuthOrigin(event.origin, window.location.origin)) return;
      if (!popupRef.current || event.source !== popupRef.current) return;
      if (event.data?.type === 'OAUTH_AUTH_SUCCESS') {
        stopPopupPolling();
        popupRef.current = null;
        setLiConnecting(false);
        setLiNotice(null);
        fetchIntegrationsStatus();
        setBanner({ kind: 'success', text: 'LinkedIn OAuth connected.' });
      } else if (event.data?.type === 'OAUTH_AUTH_ERROR') {
        stopPopupPolling();
        popupRef.current = null;
        setLiConnecting(false);
        setLiNotice(String(event.data.error || 'LinkedIn authentication failed.'));
      }
    };

    window.addEventListener('message', handleMessage);
    return () => {
      window.removeEventListener('message', handleMessage);
      stopPopupPolling();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function handleSelectRecord(rec: ResearchRecord) {
    setActiveId(rec.id);
    setNotesDraft(rec.manual_linkedin_notes || '');
    setLeadLabelDraft(rec.lead_label || '');
  }

  function toggleRecordSelection(id: number) {
    setSelectedIds((prev) => {
      if (prev.includes(id)) return prev.filter((item) => item !== id);
      if (prev.length >= 10) {
        setBanner({ kind: 'error', text: 'Maximum 10 research records allowed per draft plan.' });
        return prev;
      }
      return [...prev, id];
    });
  }

  async function handleConnectLinkedIn() {
    setLiNotice(null);
    setLiConnecting(true);
    try {
      const res = await fetch('/api/auth/linkedin/url', { credentials: 'include' });
      const data = await res.json();
      if (!res.ok) {
        setLiConnecting(false);
        setLiNotice(data?.detail?.message || data?.detail || 'LinkedIn OAuth is not configured yet.');
        return;
      }

      const authWin = window.open(data.url, 'linkedin_oauth_popup', 'width=600,height=700');
      if (!authWin) {
        setLiConnecting(false);
        setLiNotice('Popup was blocked by your browser. Please allow popups and try again.');
        return;
      }

      popupRef.current = authWin;
      stopPopupPolling();
      pollTimerRef.current = window.setInterval(async () => {
        if (!authWin.closed) return;
        stopPopupPolling();
        popupRef.current = null;
        setLiConnecting(false);
        await fetchIntegrationsStatus();
      }, 500);
    } catch {
      setLiConnecting(false);
      setLiNotice('Could not start LinkedIn OAuth flow.');
    }
  }

  async function handleDisconnectLinkedIn() {
    try {
      await fetch('/api/auth/linkedin/logout', { method: 'POST', credentials: 'include' });
      setLiNotice(null);
      await fetchIntegrationsStatus();
    } catch {
      setLiNotice('Failed to disconnect LinkedIn OAuth session.');
    }
  }

  async function handleResearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBanner(null);
    if (!urlConfirmed) {
      setBanner({ kind: 'error', text: 'Explicit confirmation of the company website URL is required.' });
      return;
    }
    try {
      validateCompanyWebsiteUrl(urlInput);
    } catch (err) {
      if (err instanceof DisallowedResearchUrlError) {
        setBanner({ kind: 'error', text: err.message });
        return;
      }
    }
    setResearchBusy(true);
    try {
      const res = await fetch('/api/research/website', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          url: urlInput.trim(),
          source_type: 'company_website',
          lead_label: leadIntakeInput.trim(),
          user_confirmed_url: urlConfirmed,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setBanner({ kind: 'error', text: data.detail || 'URL rejected by policy.' });
        return;
      }
      const created: ResearchRecord = data.record;
      setBanner({ kind: 'success', text: `Researched ${created.website_domain} cleanly (pending review).` });
      setUrlInput('');
      setLeadIntakeInput('');
      setSelectedIds((prev) => (prev.includes(created.id) ? prev : [created.id, ...prev].slice(0, 10)));
      await fetchRecords(created.id);
    } catch {
      setBanner({ kind: 'error', text: 'Network error while researching company website.' });
    } finally {
      setResearchBusy(false);
    }
  }

  async function handleSaveNotes() {
    if (!activeRecord) return;
    setSavingNotes(true);
    setBanner(null);
    try {
      const res = await fetch(`/api/research/${activeRecord.id}/linkedin-notes`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          manual_linkedin_notes: notesDraft,
          lead_label: leadLabelDraft,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setBanner({ kind: 'error', text: data.detail || 'Could not save notes.' });
        return;
      }
      setBanner({ kind: 'success', text: 'Manual notes & lead link saved with user_note provenance.' });
      await fetchRecords(activeRecord.id);
    } catch {
      setBanner({ kind: 'error', text: 'Failed to save manual notes.' });
    } finally {
      setSavingNotes(false);
    }
  }

  async function handleToggleReviewStatus() {
    if (!activeRecord) return;
    setTogglingReview(true);
    setBanner(null);
    const nextStatus = activeRecord.review_status === 'reviewed' ? 'pending_review' : 'reviewed';
    try {
      const res = await fetch(`/api/research/${activeRecord.id}/review`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_status: nextStatus }),
      });
      const data = await res.json();
      if (!res.ok) {
        setBanner({ kind: 'error', text: data.detail || 'Unable to update review state.' });
        return;
      }
      setBanner({
        kind: 'success',
        text:
          nextStatus === 'reviewed'
            ? `${activeRecord.website_domain} marked Reviewed and approved for campaign planning.`
            : `${activeRecord.website_domain} moved back to Pending Review.`,
      });
      await fetchRecords(activeRecord.id);
    } catch {
      setBanner({ kind: 'error', text: 'Network error updating review state.' });
    } finally {
      setTogglingReview(false);
    }
  }

  async function handleGeneratePlan() {
    setBanner(null);
    if (selectedIds.length === 0) {
      setBanner({ kind: 'error', text: 'Select at least 1 saved research record first.' });
      return;
    }
    if (!valueProp.trim()) {
      setBanner({ kind: 'error', text: 'Enter your product or value proposition first.' });
      return;
    }
    const selectedRecords = records.filter((r) => selectedIds.includes(r.id));
    const unreviewedCount = selectedRecords.filter((r) => r.review_status !== 'reviewed').length;

    setPlanBusy(true);
    try {
      const res = await fetch('/api/research/plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          record_ids: selectedIds,
          value_proposition: valueProp.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setBanner({ kind: 'error', text: data.detail || 'Failed to generate draft plan.' });
        return;
      }
      setDraftPlan(data);
      setBanner({
        kind: 'success',
        text:
          unreviewedCount > 0
            ? `Draft plan preview generated (${unreviewedCount} selected record(s) still pending review). No campaign created or email sent.`
            : 'Draft plan preview generated from reviewed records. No campaign created or email sent.',
      });
    } catch {
      setBanner({ kind: 'error', text: 'Error generating draft plan preview.' });
    } finally {
      setPlanBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white tracking-tight">Research Lab</h1>
          <p className="text-slate-400 text-sm mt-1">
            Research confirmed company websites, connect LinkedIn OAuth or external profiles, add manual notes, and review results before previewing a campaign plan.
          </p>
        </div>
        <div className="inline-flex items-center gap-2 px-3 py-2 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-300 shrink-0">
          <ShieldCheck className="w-4 h-4 text-emerald-400" />
          <span>LinkedIn scraping blocked &middot; Preview-only plans</span>
        </div>
      </div>

      {banner && (
        <div
          role="status"
          className={`p-3.5 rounded-xl border text-xs flex items-center gap-2.5 ${
            banner.kind === 'error'
              ? 'bg-rose-950/70 border-rose-500/40 text-rose-200'
              : 'bg-emerald-950/70 border-emerald-500/40 text-emerald-200'
          }`}
        >
          {banner.kind === 'error' ? (
            <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
          ) : (
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          )}
          <span>{banner.text}</span>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left column: Website Intake, LinkedIn OAuth, Draft Plan */}
        <div className="lg:col-span-5 space-y-6">
          {/* 1. Company Website Research */}
          <section className="rounded-2xl bg-slate-900/75 border border-slate-800 p-6 space-y-4">
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Globe className="w-4 h-4 text-indigo-400" />
              <span>Research Company Website</span>
            </h2>
            <p className="text-xs text-slate-400">
              LinkedIn and local/private URLs are rejected before network access. Only company-site content, lead links, and user-authored notes are persisted.
            </p>
            <form onSubmit={handleResearchSubmit} className="space-y-3">
              <div>
                <label htmlFor="research-url-input" className="block text-xs uppercase font-semibold text-slate-400 mb-1">
                  Company Website URL
                </label>
                <input
                  id="research-url-input"
                  type="text"
                  required
                  value={urlInput}
                  onChange={(e) => setUrlInput(e.target.value)}
                  placeholder="https://example.com"
                  className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
                <div className="flex flex-wrap gap-2 mt-2">
                  <button
                    type="button"
                    onClick={() => setUrlInput('https://www.linkedin.com/in/example')}
                    className="text-[11px] px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 transition"
                  >
                    Test blocked LinkedIn URL
                  </button>
                </div>
              </div>

              <div>
                <label htmlFor="research-lead-intake" className="block text-xs uppercase font-semibold text-slate-400 mb-1">
                  Lead Contact (Optional)
                </label>
                <input
                  id="research-lead-intake"
                  type="text"
                  value={leadIntakeInput}
                  onChange={(e) => setLeadIntakeInput(e.target.value)}
                  placeholder="e.g. Jane Doe (VP Eng)"
                  className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
              </div>

              <label className="flex items-start gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={urlConfirmed}
                  onChange={(e) => setUrlConfirmed(e.target.checked)}
                  className="mt-0.5 rounded border-slate-700 bg-slate-950 text-indigo-500"
                />
                <span>I confirm this is the authorized company website URL to research.</span>
              </label>

              <button
                type="submit"
                disabled={researchBusy}
                className="w-full py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-60 text-white font-semibold text-xs transition flex items-center justify-center gap-1.5"
              >
                <Search className="w-3.5 h-3.5" />
                <span>{researchBusy ? 'Researching...' : 'Research Website'}</span>
              </button>
            </form>
          </section>

          {/* 3. LinkedIn OAuth & Profile Access */}
          <section className="rounded-2xl bg-slate-900/75 border border-slate-800 p-6 space-y-3">
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Link2 className="w-4 h-4 text-sky-400" />
              <span>LinkedIn OAuth &amp; Profile Access</span>
            </h2>
            <p className="text-xs text-slate-400">
              Uses approved OAuth scopes only. Authenticated LinkedIn pages are never scraped; open profile links externally to record authorized notes.
            </p>

            <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-xs space-y-1.5">
              {!integrations ? (
                <span className="text-slate-400">Checking LinkedIn OAuth configuration...</span>
              ) : !integrations.linkedin.configured ? (
                <div className="space-y-1 text-slate-300">
                  <div className="font-semibold text-amber-300">LinkedIn OAuth Not Configured</div>
                  <p className="text-[11px] text-slate-400">
                    Set <code className="text-slate-200">LINKEDIN_CLIENT_ID</code> and <code className="text-slate-200">LINKEDIN_CLIENT_SECRET</code> in Settings &gt; Secrets with callback URL:
                  </p>
                  <code className="block text-[11px] text-sky-300 break-all">
                    {typeof window !== 'undefined' ? `${window.location.origin}/auth/callback` : '/auth/callback'}
                  </code>
                </div>
              ) : integrations.linkedin.connected ? (
                <div className="space-y-1 text-slate-200">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-emerald-300">LinkedIn OAuth Connected</span>
                    <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                      {integrations.linkedin.granted_scopes.join(', ')}
                    </span>
                  </div>
                  {integrations.linkedin.authorized_profile ? (
                    <div className="text-[11px] text-slate-300">
                      Signed in as <strong>{integrations.linkedin.authorized_profile.name}</strong>
                      {integrations.linkedin.authorized_profile.email ? ` (${integrations.linkedin.authorized_profile.email})` : ''}
                    </div>
                  ) : integrations.linkedin.permission_error ? (
                    <div className="text-[11px] text-amber-300">{integrations.linkedin.permission_error}</div>
                  ) : null}
                </div>
              ) : (
                <div className="text-slate-300">
                  Ready to connect via approved scopes: <code className="text-sky-300">{integrations.linkedin.requested_scopes.join(' ')}</code>
                </div>
              )}
              {liNotice && <div className="text-[11px] text-rose-300 pt-1">{liNotice}</div>}
            </div>

            <div className="flex gap-2">
              <button
                type="button"
                onClick={handleConnectLinkedIn}
                disabled={liConnecting}
                className="flex-1 py-2 px-3 rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-60 text-white font-semibold text-xs transition"
              >
                {liConnecting
                  ? 'Connecting...'
                  : integrations?.linkedin.connected
                    ? 'Reconnect LinkedIn OAuth'
                    : 'Connect LinkedIn OAuth'}
              </button>
              {integrations?.linkedin.connected && (
                <button
                  type="button"
                  onClick={handleDisconnectLinkedIn}
                  className="py-2 px-3 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 font-semibold text-xs transition"
                >
                  Disconnect
                </button>
              )}
            </div>
          </section>

          {/* 4. Draft Campaign Plan (Preview Only) */}
          <section className="rounded-2xl bg-slate-900/75 border border-indigo-500/20 p-6 space-y-4">
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-indigo-400" />
              <span>Draft Campaign Plan (Preview Only)</span>
            </h2>
            <div>
              <label htmlFor="plan-value-prop" className="block text-xs uppercase font-semibold text-slate-400 mb-1">
                Product / Value Proposition
              </label>
              <textarea
                id="plan-value-prop"
                rows={3}
                value={valueProp}
                onChange={(e) => setValueProp(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500"
              />
            </div>
            <div className="text-xs text-slate-400">
              Selected records: <strong className="text-white">{selectedIds.length}</strong> / 10
            </div>
            <button
              type="button"
              onClick={handleGeneratePlan}
              disabled={planBusy}
              className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-60 text-white font-semibold text-xs transition flex items-center justify-center gap-1.5"
            >
              <FileText className="w-3.5 h-3.5" />
              <span>{planBusy ? 'Generating preview...' : 'Generate Draft Plan (Preview Only)'}</span>
            </button>

            {draftPlan && (
              <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-2.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold text-emerald-400">
                    Preview Only &middot; Campaign Created: {String(draftPlan.campaign_created)} &middot; Emails Sent: {draftPlan.emails_sent}
                  </span>
                  <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                    {draftPlan.plan.source}
                  </span>
                </div>
                <div className="font-semibold text-white text-sm">{draftPlan.plan.campaign_name}</div>
                <p className="text-slate-300">{draftPlan.plan.target_icp_summary}</p>
                {draftPlan.plan.suggested_emails.length > 0 && (
                  <div className="space-y-1.5 pt-2 border-t border-slate-800">
                    <div className="text-[11px] uppercase font-semibold text-slate-400">Suggested Draft Angles</div>
                    {draftPlan.plan.suggested_emails.map((item) => (
                      <div key={item.domain} className="p-2 rounded-lg bg-slate-900 border border-slate-800">
                        <div className="font-semibold text-indigo-300">{item.domain} — {item.subject}</div>
                        <div className="text-slate-400 mt-0.5">{item.hook}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        </div>

        {/* Right column: Unified Saved Records & Reviewable Detail Inspector */}
        <div className="lg:col-span-7 space-y-6">
          <section className="rounded-2xl bg-slate-900/75 border border-slate-800 p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-base font-bold text-white">Unified Research Records</h2>
              <button
                type="button"
                onClick={() => fetchRecords()}
                className="text-xs text-slate-400 hover:text-white inline-flex items-center gap-1"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Refresh</span>
              </button>
            </div>

            {loadingList ? (
              <div className="py-8 text-center text-xs text-slate-400">Loading research records...</div>
            ) : records.length === 0 ? (
              <div className="py-8 text-center text-xs text-slate-500">
                No research records yet. Enter a company website URL to begin.
              </div>
            ) : (
              <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
                {records.map((rec) => {
                  const isActive = rec.id === activeId;
                  const isSelected = selectedIds.includes(rec.id);
                  const urlProv = rec.provenance?.canonical_website_url || 'company_website';
                  const isReviewed = rec.review_status === 'reviewed';
                  return (
                    <div
                      key={rec.id}
                      className={`p-3 rounded-xl border flex items-start gap-3 transition ${
                        isActive ? 'bg-indigo-950/40 border-indigo-500/50' : 'bg-slate-950/70 border-slate-800'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={() => toggleRecordSelection(rec.id)}
                        aria-label={`Select ${rec.website_domain} for draft plan`}
                        className="mt-1 rounded border-slate-700 bg-slate-900 text-indigo-500"
                      />
                      <button
                        type="button"
                        onClick={() => handleSelectRecord(rec)}
                        className="flex-1 text-left min-w-0"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold text-white truncate">
                            {rec.website_title || rec.website_domain}
                          </span>
                          <span
                            className={`text-[10px] px-2 py-0.5 rounded border shrink-0 ${
                              isReviewed
                                ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                                : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                            }`}
                          >
                            {isReviewed ? 'reviewed' : 'pending_review'}
                          </span>
                        </div>
                        <div className="text-[11px] text-indigo-400 truncate mt-0.5">{rec.canonical_website_url}</div>
                        <div className="text-[11px] text-slate-500 mt-1 flex flex-wrap items-center gap-3">
                          <span>{rec.source_type || 'company_website'}</span>
                          <span>{urlProv}</span>
                          <span>{rec.found_emails.length} emails</span>
                          <span>{rec.linkedin_links.length} LinkedIn links</span>
                          {rec.lead_label && <span className="text-sky-300">Lead: {rec.lead_label}</span>}
                        </div>
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {activeRecord && (
            <section className="rounded-2xl bg-slate-900/75 border border-slate-800 p-6 space-y-4">
              <div className="flex flex-col gap-2.5 border-b border-slate-800 pb-3">
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
                  <div className="min-w-0 space-y-1">
                    <h3 className="text-base font-bold text-white break-words">
                      {activeRecord.website_title || activeRecord.website_domain}
                    </h3>
                    {safeExternalHref(activeRecord.canonical_website_url) && (
                      <a
                        href={safeExternalHref(activeRecord.canonical_website_url)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-xs text-indigo-400 hover:underline inline-flex items-center gap-1 break-all"
                      >
                        <span>{activeRecord.canonical_website_url}</span>
                        <ExternalLink className="w-3 h-3 shrink-0" />
                      </a>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={handleToggleReviewStatus}
                    disabled={togglingReview}
                    className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition inline-flex items-center gap-1.5 shrink-0 ${
                      activeRecord.review_status === 'reviewed'
                        ? 'bg-emerald-600/20 border-emerald-500/40 text-emerald-300 hover:bg-emerald-600/30'
                        : 'bg-amber-600/20 border-amber-500/40 text-amber-200 hover:bg-amber-600/30'
                    }`}
                  >
                    <UserCheck className="w-3.5 h-3.5" />
                    <span>
                      {activeRecord.review_status === 'reviewed' ? 'Reviewed (Approve Active)' : 'Mark Reviewed for Plan'}
                    </span>
                  </button>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <span className="px-2 py-0.5 rounded text-[10px] bg-slate-800 text-slate-300 border border-slate-700">
                    source: {activeRecord.source_type || 'company_website'}
                  </span>
                  <span className="px-2 py-0.5 rounded text-[10px] bg-slate-800 text-slate-300 border border-slate-700">
                    captured: {new Date(activeRecord.created_at).toLocaleString()}
                  </span>
                  {Object.entries(activeRecord.provenance || {}).map(([k, v]) => (
                    <span
                      key={k}
                      className="px-2 py-0.5 rounded text-[10px] bg-slate-800 text-slate-300 border border-slate-700"
                    >
                      {k}: {v}
                    </span>
                  ))}
                </div>
              </div>

              <p className="text-xs text-slate-300">
                {activeRecord.description || 'No meta description published on website.'}
              </p>

              <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 max-h-36 overflow-y-auto whitespace-pre-wrap">
                {activeRecord.content_summary || 'No text summary extracted.'}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <h4 className="text-xs uppercase font-semibold text-slate-400 mb-1.5">Published Website Emails</h4>
                  {activeRecord.found_emails.length > 0 ? (
                    <ul className="space-y-1 text-xs font-mono text-emerald-300">
                      {activeRecord.found_emails.map((email) => (
                        <li key={email}>{email}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-500">No published emails found on site.</p>
                  )}
                </div>

                <div>
                  <h4 className="text-xs uppercase font-semibold text-slate-400 mb-1.5">
                    LinkedIn Profiles (Open Externally)
                  </h4>
                  {activeRecord.linkedin_links.length > 0 ? (
                    <ul className="space-y-1 text-xs">
                      {activeRecord.linkedin_links.map((link) => {
                        const safeHref = safeExternalHref(link);
                        return safeHref ? (
                          <li key={link}>
                            <a
                              href={safeHref}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-indigo-400 hover:underline inline-flex items-center gap-1 break-all"
                            >
                              <span>{link}</span>
                              <ExternalLink className="w-3 h-3 shrink-0" />
                            </a>
                          </li>
                        ) : null;
                      })}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-500">No outbound LinkedIn links found on company site.</p>
                  )}
                </div>
              </div>

              <div className="pt-3 border-t border-slate-800 space-y-3">
                <div>
                  <label htmlFor="detail-lead-label" className="block text-xs uppercase font-semibold text-slate-400 mb-1">
                    Associated Lead / Decision Maker
                  </label>
                  <input
                    id="detail-lead-label"
                    type="text"
                    maxLength={200}
                    value={leadLabelDraft}
                    onChange={(e) => setLeadLabelDraft(e.target.value)}
                    placeholder="e.g. Jane Doe — VP Engineering"
                    className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                  />
                </div>
                <div>
                  <label htmlFor="manual-linkedin-notes" className="block text-xs uppercase font-semibold text-slate-400 mb-1">
                    Manual LinkedIn Notes (User-Authored)
                  </label>
                  <textarea
                    id="manual-linkedin-notes"
                    rows={3}
                    maxLength={2000}
                    value={notesDraft}
                    onChange={(e) => setNotesDraft(e.target.value)}
                    placeholder="Write concise notes you authored after viewing profiles externally..."
                    className="w-full bg-slate-950 border border-slate-700 rounded-xl p-3 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                  />
                </div>
                <button
                  type="button"
                  onClick={handleSaveNotes}
                  disabled={savingNotes}
                  className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-60 text-white font-semibold text-xs transition"
                >
                  {savingNotes ? 'Saving...' : 'Save Notes & Lead Link'}
                </button>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

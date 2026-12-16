import { useEffect, useState } from 'react';
import { CheckCircle2, Cpu, Database, Lock, Smartphone, XCircle } from 'lucide-react';

interface CoreStatus {
  ok: boolean;
  obscuraRemoved: boolean;
  geminiConfigured: boolean;
  linkedinOAuthConfigured: boolean;
  files: Array<{ path: string; exists: boolean }>;
}

export function CoreArchitectureView() {
  const [status, setStatus] = useState<CoreStatus | null>(null);

  useEffect(() => {
    fetch('/api/core/status')
      .then((r) => r.json())
      .then((data) => setStatus(data))
      .catch(() => setStatus(null));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white tracking-tight">OpenExplee Core &amp; Integrations Readiness</h1>
        <p className="text-slate-400 text-sm mt-1">
          Merged from <code className="text-indigo-300">vikasvardhanv/openexplee</code> with LinkedIn OAuth 2.0, URL policy guards, and Chaquopy Android entrypoint.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="rounded-2xl bg-slate-900/75 border border-slate-800 p-5 space-y-2">
          <div className="flex items-center gap-2 text-xs uppercase font-semibold text-slate-400">
            <Smartphone className="w-4 h-4 text-indigo-400" />
            <span>Embedded Runtime</span>
          </div>
          <div className="text-lg font-bold text-white">127.0.0.1 Uvicorn + h11</div>
          <p className="text-xs text-slate-400">
            <code>python/android_entry.py</code> sets app-private <code>DATABASE_PATH</code> and <code>OPENEXPLEE_STATIC_DIR</code> before importing <code>app.main</code>.
          </p>
        </div>

        <div className="rounded-2xl bg-slate-900/75 border border-slate-800 p-5 space-y-2">
          <div className="flex items-center gap-2 text-xs uppercase font-semibold text-slate-400">
            <Database className="w-4 h-4 text-emerald-400" />
            <span>API Integrations</span>
          </div>
          <div className="text-sm font-bold text-white space-y-1">
            <div>Gemini Server Proxy: {status?.geminiConfigured ? 'Key Configured' : 'Not Configured'}</div>
            <div>LinkedIn OAuth: {status?.linkedinOAuthConfigured ? 'Credentials Set' : 'Not Configured'}</div>
          </div>
          <p className="text-xs text-slate-400">
            Read securely from runtime environment/SQLite settings. Never hardcoded in source.
          </p>
        </div>

        <div className="rounded-2xl bg-slate-900/75 border border-slate-800 p-5 space-y-2">
          <div className="flex items-center gap-2 text-xs uppercase font-semibold text-slate-400">
            <Lock className="w-4 h-4 text-amber-400" />
            <span>Secret &amp; Policy Hygiene</span>
          </div>
          <div className="text-lg font-bold text-white">
            {status?.obscuraRemoved ? 'Obscura Removed' : 'Checking...'}
          </div>
          <p className="text-xs text-slate-400">
            LinkedIn and internal/private targets stay blocked in generic URL checks; LinkedIn account access routes through official OAuth only.
          </p>
        </div>
      </div>

      <section className="rounded-2xl bg-slate-900/75 border border-slate-800 p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <Cpu className="w-4 h-4 text-indigo-400" />
            <span>Merged Repository Core Modules</span>
          </h2>
          {status && (
            <span
              className={`px-2.5 py-1 rounded-lg text-xs font-semibold ${
                status.ok
                  ? 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/30'
                  : 'bg-rose-500/10 text-rose-300 border border-rose-500/30'
              }`}
            >
              {status.ok ? 'All Core Modules Present' : 'Missing Modules'}
            </span>
          )}
        </div>

        {status ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
            {status.files.map((f) => (
              <div
                key={f.path}
                className="p-3 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between gap-2 text-xs"
              >
                <code className="text-slate-200 truncate">{f.path}</code>
                {f.exists ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                ) : (
                  <XCircle className="w-4 h-4 text-rose-400 shrink-0" />
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="text-xs text-slate-400">Loading module verification...</div>
        )}
      </section>
    </div>
  );
}

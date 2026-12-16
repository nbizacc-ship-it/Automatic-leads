import { useState } from 'react';
import { FlaskConical, Layers, Send } from 'lucide-react';
import { ResearchLabView } from './components/ResearchLabView';
import { CoreArchitectureView } from './components/CoreArchitectureView';

type Tab = 'research' | 'core';

export default function App() {
  const [activeTab, setActiveTab] = useState<Tab>('research');

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <header className="border-b border-slate-800 bg-slate-900/80 sticky top-0 z-40 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-2 sm:gap-4">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <div className="w-7 h-7 sm:w-9 sm:h-9 rounded-lg sm:rounded-xl bg-gradient-to-tr from-indigo-500 to-violet-500 flex items-center justify-center shadow-lg shadow-indigo-500/20 shrink-0">
              <Send className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-white" />
            </div>
            <div className="flex items-center min-w-0">
              <span className="text-sm sm:text-lg font-bold tracking-tight text-white whitespace-nowrap">
                OpenExplee
              </span>
              <span className="hidden sm:inline-block ml-2 text-[11px] uppercase px-2 py-0.5 rounded-md bg-indigo-500/10 text-indigo-300 font-semibold border border-indigo-500/20 whitespace-nowrap">
                Core + Research Lab
              </span>
            </div>
          </div>

          <nav aria-label="Primary" className="flex items-center gap-1 sm:gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => setActiveTab('research')}
              className={`px-2 sm:px-3 py-1.5 sm:py-2 rounded-lg text-xs sm:text-sm font-medium transition inline-flex items-center gap-1 sm:gap-1.5 whitespace-nowrap shrink-0 ${
                activeTab === 'research'
                  ? 'text-indigo-300 bg-indigo-500/15 border border-indigo-500/30'
                  : 'text-slate-400 hover:text-white hover:bg-slate-800'
              }`}
            >
              <FlaskConical className="w-3.5 h-3.5 sm:w-4 sm:h-4 shrink-0" />
              <span>Research Lab</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('core')}
              className={`px-2 sm:px-3 py-1.5 sm:py-2 rounded-lg text-xs sm:text-sm font-medium transition inline-flex items-center gap-1 sm:gap-1.5 whitespace-nowrap shrink-0 ${
                activeTab === 'core'
                  ? 'text-indigo-300 bg-indigo-500/15 border border-indigo-500/30'
                  : 'text-slate-400 hover:text-white hover:bg-slate-800'
              }`}
            >
              <Layers className="w-3.5 h-3.5 sm:w-4 sm:h-4 shrink-0" />
              <span>Core Modules</span>
            </button>
          </nav>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 flex-1 w-full">
        {activeTab === 'research' ? <ResearchLabView /> : <CoreArchitectureView />}
      </main>
    </div>
  );
}

import { useCallback, useEffect, useState } from 'react';
import { Activity, Cpu, ShieldCheck } from 'lucide-react';
import { apiClient, fetchHealth } from './api/client';
import { AssetSyncTab } from './components/AssetSyncTab';
import { ProjectSidebar } from './components/ProjectSidebar';
import { QaNuanceTab } from './components/QaNuanceTab';
import { ReviewReleaseTab } from './components/ReviewReleaseTab';
import { TmGlossaryTab } from './components/TmGlossaryTab';
import type {
  AuditEvent,
  CatalogEntry,
  GlossaryTerm,
  HealthStatus,
  Project,
  ProjectCreatePayload,
  ProjectParity,
  QaFinding,
  ReviewQueueItem,
  TmSegment,
} from './types/api';

type WorkbenchTab = 'asset-sync' | 'tm-glossary' | 'qa-nuance' | 'review-release';

const PLANNED_CAPABILITIES = [
  {
    title: 'Multi-Locale Asset Sync',
    summary: 'Key-diff detection across JSON, PO, ARB, and Markdown resource bundles.',
  },
  {
    title: 'Translation Memory QA',
    summary: 'Glossary consistency, placeholder preservation (`{vars}`), and terminology checks.',
  },
  {
    title: 'Cultural Nuance Review',
    summary: 'Locale register, date/currency format, and idiom adaptation checks.',
  },
  {
    title: 'L10n Release Workflows',
    summary: 'Reviewer sign-off queues, pseudo-localization checks, and CI missing-key gates.',
  },
];

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [offline, setOffline] = useState(false);

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [selectedLocale, setSelectedLocale] = useState<string>('es-MX');
  const [activeTab, setActiveTab] = useState<WorkbenchTab>('asset-sync');
  const [loading, setLoading] = useState(false);

  const [parity, setParity] = useState<ProjectParity | null>(null);
  const [entries, setEntries] = useState<CatalogEntry[]>([]);
  const [tmSegments, setTmSegments] = useState<TmSegment[]>([]);
  const [glossaryTerms, setGlossaryTerms] = useState<GlossaryTerm[]>([]);
  const [qaFindings, setQaFindings] = useState<QaFinding[]>([]);
  const [reviewQueue, setReviewQueue] = useState<ReviewQueueItem[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);

  const loadWorkspaceData = useCallback(async (projectId: string, locale: string) => {
    const [
      parityRes,
      entriesRes,
      tmRes,
      glossaryRes,
      findingsRes,
      queueRes,
      auditRes,
    ] = await Promise.all([
      apiClient.getParity(projectId),
      apiClient.listEntries(projectId, { locale }),
      apiClient.listTmSegments(projectId),
      apiClient.listGlossaryTerms(projectId),
      apiClient.listQaFindings(projectId),
      apiClient.listReviewQueue(projectId),
      apiClient.listAuditEvents(projectId),
    ]);
    setParity(parityRes);
    setEntries(entriesRes);
    setTmSegments(tmRes);
    setGlossaryTerms(glossaryRes);
    setQaFindings(findingsRes);
    setReviewQueue(queueRes);
    setAuditEvents(auditRes);
  }, []);

  const refreshActiveProject = useCallback(async () => {
    if (!selectedProjectId || !selectedLocale) return;
    await loadWorkspaceData(selectedProjectId, selectedLocale);
  }, [loadWorkspaceData, selectedProjectId, selectedLocale]);

  const loadProjects = useCallback(async () => {
    setLoading(true);
    try {
      const list = await apiClient.listProjects();
      setProjects(list);
      if (list.length > 0) {
        const current = list.find((p) => p.id === selectedProjectId) ?? list[0];
        setSelectedProjectId(current.id);
        const nextLocale = current.target_locales.includes(selectedLocale)
          ? selectedLocale
          : current.target_locales[0] ?? 'es-MX';
        setSelectedLocale(nextLocale);
        await loadWorkspaceData(current.id, nextLocale);
      }
    } catch {
      // Allow graceful degraded UI when backend endpoints are unavailable
    } finally {
      setLoading(false);
    }
  }, [loadWorkspaceData, selectedLocale, selectedProjectId]);

  useEffect(() => {
    let cancelled = false;
    async function bootstrap() {
      try {
        const healthPayload = await fetchHealth();
        if (cancelled) return;
        setHealth(healthPayload);
        setOffline(false);
        try {
          const list = await apiClient.listProjects();
          if (cancelled) return;
          setProjects(list);
          if (list.length > 0) {
            const first = list[0];
            const loc = first.target_locales[0] ?? 'es-MX';
            setSelectedProjectId(first.id);
            setSelectedLocale(loc);
            await loadWorkspaceData(first.id, loc);
          }
        } catch {
          // Graceful fallback if only /health is mocked or backend data is empty
        }
      } catch {
        if (!cancelled) setOffline(true);
      }
    }
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [loadWorkspaceData]);

  async function handleSelectProject(projectId: string) {
    const project = projects.find((p) => p.id === projectId);
    if (!project) return;
    const nextLocale = project.target_locales[0] ?? 'es-MX';
    setSelectedProjectId(projectId);
    setSelectedLocale(nextLocale);
    await loadWorkspaceData(projectId, nextLocale);
  }

  async function handleSelectLocale(locale: string) {
    setSelectedLocale(locale);
    if (selectedProjectId) {
      await loadWorkspaceData(selectedProjectId, locale);
    }
  }

  async function handleCreateProject(payload: ProjectCreatePayload) {
    const created = await apiClient.createProject(payload);
    const updated = [...projects, created];
    setProjects(updated);
    const nextLocale = created.target_locales[0] ?? 'es-MX';
    setSelectedProjectId(created.id);
    setSelectedLocale(nextLocale);
    await loadWorkspaceData(created.id, nextLocale);
  }

  async function handleSeedDemo() {
    const demo = await apiClient.seedDemoProject();
    await loadProjects();
    const loc = demo.target_locales[0] ?? 'es-MX';
    setSelectedProjectId(demo.id);
    setSelectedLocale(loc);
    await loadWorkspaceData(demo.id, loc);
  }

  const activeProject = projects.find((p) => p.id === selectedProjectId) ?? null;
  const activeLocaleParity =
    parity?.locales.find((item) => item.locale === selectedLocale) ?? null;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              AI Localization & Release Engineering Workbench
            </p>
            <h1 className="mt-0.5 text-2xl font-bold tracking-tight text-slate-900">
              AI Content Localization & Translation Manager
            </h1>
            <p className="mt-0.5 text-xs text-slate-600">
              Multi-locale asset sync, semantic translation memory, deterministic QA, and
              human-in-the-loop release gates.
            </p>
          </div>
          <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3.5 py-1.5 text-xs font-medium">
            <Activity
              className={`h-3.5 w-3.5 ${
                health?.status === 'ok'
                  ? 'text-emerald-600'
                  : offline
                  ? 'text-amber-600'
                  : 'text-slate-400'
              }`}
            />
            <span>
              {health?.status === 'ok'
                ? `API Healthy (${health.llm_provider})`
                : offline
                ? 'Offline Starter Preview'
                : 'Checking API...'}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-6">
        {offline || !activeProject ? (
          <div className="space-y-6">
            {!offline && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50/70 p-4">
                <div>
                  <h2 className="text-sm font-semibold text-indigo-950">
                    Initialize Your Localization Workspace
                  </h2>
                  <p className="text-xs text-indigo-800">
                    Load the seeded Global SaaS Platform project or create your own localization
                    catalog.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void handleSeedDemo()}
                  className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  Load Demo Project
                </button>
              </div>
            )}

            <section className="grid gap-4 sm:grid-cols-2">
              {PLANNED_CAPABILITIES.map((item) => (
                <article
                  key={item.title}
                  className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
                >
                  <h2 className="text-sm font-semibold text-slate-900">{item.title}</h2>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{item.summary}</p>
                </article>
              ))}
            </section>

            <section className="grid gap-4 sm:grid-cols-2">
              <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-5">
                <Cpu className="mt-0.5 h-5 w-5 shrink-0 text-indigo-600" />
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">Local-First LLM Routing</h3>
                  <p className="mt-1 text-xs text-slate-600">
                    Supports offline deterministic mock execution, local Ollama inference, and
                    PII-redacted cloud fallback.
                  </p>
                </div>
              </div>
              <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-5">
                <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Production Security Baseline
                  </h3>
                  <p className="mt-1 text-xs text-slate-600">
                    Ships with fail-fast production secret validation, ASGI security headers, and
                    human-in-the-loop review boundaries.
                  </p>
                </div>
              </div>
            </section>
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-[280px_1fr]">
            <ProjectSidebar
              projects={projects}
              selectedProjectId={selectedProjectId}
              selectedLocale={selectedLocale}
              parity={parity}
              loading={loading}
              onSelectProject={(id) => void handleSelectProject(id)}
              onSelectLocale={(loc) => void handleSelectLocale(loc)}
              onCreateProject={handleCreateProject}
              onSeedDemo={handleSeedDemo}
            />

            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
                <nav className="flex flex-wrap gap-1" aria-label="Workbench Sections">
                  {(
                    [
                      { id: 'asset-sync', label: 'Asset Sync & Editor' },
                      { id: 'tm-glossary', label: 'TM & Glossary' },
                      { id: 'qa-nuance', label: `QA & Nuance (${qaFindings.length})` },
                      { id: 'review-release', label: `Review & Release (${reviewQueue.length})` },
                    ] as const
                  ).map((tab) => (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setActiveTab(tab.id)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                        activeTab === tab.id
                          ? 'bg-indigo-600 text-white'
                          : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                      }`}
                    >
                      {tab.label}
                    </button>
                  ))}
                </nav>
                <span className="px-2 text-xs text-slate-500">
                  {activeProject.name} · <strong>{selectedLocale}</strong>
                </span>
              </div>

              {activeTab === 'asset-sync' && (
                <AssetSyncTab
                  key={`${activeProject.id}:${selectedLocale}`}
                  project={activeProject}
                  selectedLocale={selectedLocale}
                  paritySummary={activeLocaleParity}
                  entries={entries}
                  onRefresh={refreshActiveProject}
                />
              )}
              {activeTab === 'tm-glossary' && (
                <TmGlossaryTab
                  key={`${activeProject.id}:${selectedLocale}`}
                  project={activeProject}
                  selectedLocale={selectedLocale}
                  tmSegments={tmSegments}
                  glossaryTerms={glossaryTerms}
                  onRefresh={refreshActiveProject}
                />
              )}
              {activeTab === 'qa-nuance' && (
                <QaNuanceTab
                  key={`${activeProject.id}:${selectedLocale}`}
                  project={activeProject}
                  selectedLocale={selectedLocale}
                  findings={qaFindings}
                  onRefresh={refreshActiveProject}
                />
              )}
              {activeTab === 'review-release' && (
                <ReviewReleaseTab
                  key={activeProject.id}
                  project={activeProject}
                  selectedLocale={selectedLocale}
                  reviewQueue={reviewQueue}
                  auditEvents={auditEvents}
                  onRefresh={refreshActiveProject}
                />
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

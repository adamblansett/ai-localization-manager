import { useCallback, useEffect, useState } from 'react';
import { Activity, Cpu, LogOut, ShieldCheck } from 'lucide-react';
import { apiClient, fetchHealth, getAuthToken, setAuthToken } from './api/client';
import { AssetSyncTab } from './components/AssetSyncTab';
import { AuthGate } from './components/AuthGate';
import { ProjectSidebar } from './components/ProjectSidebar';
import { QaNuanceTab } from './components/QaNuanceTab';
import { ReviewReleaseTab } from './components/ReviewReleaseTab';
import { TmGlossaryTab } from './components/TmGlossaryTab';
import type {
  AuditEvent,
  BackgroundJob,
  CatalogEntry,
  DemoAccountInfo,
  GitIntegration,
  GlossaryTerm,
  HealthStatus,
  Project,
  ProjectCreatePayload,
  ProjectParity,
  QaFinding,
  ReviewQueueItem,
  TmSegment,
  User,
} from './types/api';

type WorkbenchTab = 'asset-sync' | 'tm-glossary' | 'qa-nuance' | 'review-release';

const PLANNED_CAPABILITIES = [
  {
    title: 'Multi-Locale Asset Sync',
    summary:
      'Key-diff detection across JSON, PO, ARB, Markdown, XLIFF 2.0, Android XML, and iOS .strings.',
  },
  {
    title: 'Translation Memory QA',
    summary: 'pgvector HNSW similarity matching, placeholder preservation (`{vars}`), and termbase.',
  },
  {
    title: 'Cultural Nuance Review',
    summary: 'Locale register, date/currency format, RTL BiDi isolates, and idiom adaptation checks.',
  },
  {
    title: 'L10n Release Workflows',
    summary: 'RBAC reviewer sign-off queues, pseudo-localization, Git PR export, and CI gates.',
  },
];

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [offline, setOffline] = useState(false);

  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [demoAccounts, setDemoAccounts] = useState<DemoAccountInfo[]>([]);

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
  const [jobs, setJobs] = useState<BackgroundJob[]>([]);
  const [gitConfig, setGitConfig] = useState<GitIntegration | null>(null);

  const loadWorkspaceData = useCallback(async (projectId: string, locale: string) => {
    const [
      parityRes,
      entriesRes,
      tmRes,
      glossaryRes,
      findingsRes,
      queueRes,
      auditRes,
      jobsRes,
      gitRes,
    ] = await Promise.all([
      apiClient.getParity(projectId),
      apiClient.listEntries(projectId, { locale }),
      apiClient.listTmSegments(projectId),
      apiClient.listGlossaryTerms(projectId),
      apiClient.listQaFindings(projectId),
      apiClient.listReviewQueue(projectId),
      apiClient.listAuditEvents(projectId),
      apiClient.listJobs(projectId).catch(() => [] as BackgroundJob[]),
      apiClient.getGitIntegration(projectId).catch(() => null),
    ]);
    setParity(parityRes);
    setEntries(entriesRes);
    setTmSegments(tmRes);
    setGlossaryTerms(glossaryRes);
    setQaFindings(findingsRes);
    setReviewQueue(queueRes);
    setAuditEvents(auditRes);
    setJobs(jobsRes);
    setGitConfig(gitRes);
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
      // Graceful fallback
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

        if (getAuthToken()) {
          try {
            const me = await apiClient.getMe();
            if (cancelled) return;
            setCurrentUser(me);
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
            return;
          } catch {
            setAuthToken(null);
          }
        }

        try {
          const demos = await apiClient.listDemoAccounts();
          if (!cancelled && Array.isArray(demos)) {
            setDemoAccounts(demos);
          }
        } catch {
          // Demo accounts disabled or unavailable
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

  async function handleAuthenticated(user: User) {
    setCurrentUser(user);
    await loadProjects();
  }

  function handleSignOut() {
    setAuthToken(null);
    setCurrentUser(null);
    setProjects([]);
    setSelectedProjectId(null);
    setParity(null);
    setEntries([]);
    setJobs([]);
    setGitConfig(null);
  }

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
          <div className="flex flex-wrap items-center gap-2.5">
            {currentUser && (
              <div className="flex items-center gap-2 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-900">
                <span>
                  {currentUser.full_name} ·{' '}
                  <strong className="uppercase">{currentUser.role.replace('_', ' ')}</strong>
                </span>
                <button
                  type="button"
                  onClick={handleSignOut}
                  className="inline-flex items-center gap-1 text-indigo-700 hover:text-indigo-950"
                >
                  <LogOut className="h-3 w-3" />
                  Sign Out
                </button>
              </div>
            )}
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
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-6">
        {offline ? (
          <div className="space-y-6">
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
          </div>
        ) : !currentUser ? (
          <div className="space-y-8">
            <AuthGate demoAccounts={demoAccounts} onAuthenticated={(u) => void handleAuthenticated(u)} />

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
                    JWT RBAC, rate limiting, Prometheus telemetry, and human-in-the-loop review
                    boundaries.
                  </p>
                </div>
              </div>
            </section>
          </div>
        ) : !activeProject ? (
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
                  jobs={jobs}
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
                  currentUserRole={currentUser.role}
                  currentUserName={currentUser.full_name}
                  reviewQueue={reviewQueue}
                  auditEvents={auditEvents}
                  jobs={jobs}
                  gitConfig={gitConfig}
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

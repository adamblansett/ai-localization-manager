import { useState, type FormEvent } from 'react';
import { FolderPlus, Globe, Sparkles } from 'lucide-react';
import type { BundleFormat, Project, ProjectCreatePayload, ProjectParity } from '../types/api';

interface ProjectSidebarProps {
  projects: Project[];
  selectedProjectId: string | null;
  selectedLocale: string;
  parity: ProjectParity | null;
  loading: boolean;
  onSelectProject: (projectId: string) => void;
  onSelectLocale: (locale: string) => void;
  onCreateProject: (payload: ProjectCreatePayload) => Promise<void>;
  onSeedDemo: () => Promise<void>;
}

export function ProjectSidebar({
  projects,
  selectedProjectId,
  selectedLocale,
  parity,
  loading,
  onSelectProject,
  onSelectLocale,
  onCreateProject,
  onSeedDemo,
}: ProjectSidebarProps) {
  const [showNewForm, setShowNewForm] = useState(false);
  const [name, setName] = useState('');
  const [sourceLocale, setSourceLocale] = useState('en-US');
  const [targetLocalesRaw, setTargetLocalesRaw] = useState('es-MX, de-DE, ja-JP');
  const [defaultFormat, setDefaultFormat] = useState<BundleFormat>('json');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const activeProject = projects.find((p) => p.id === selectedProjectId) ?? null;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const targetLocales = targetLocalesRaw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      await onCreateProject({
        name: name.trim(),
        source_locale: sourceLocale.trim() || 'en-US',
        target_locales: targetLocales,
        default_format: defaultFormat,
      });
      setName('');
      setShowNewForm(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to create project');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <aside className="space-y-4">
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Localization Projects
          </h2>
          <button
            type="button"
            onClick={() => setShowNewForm((prev) => !prev)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <FolderPlus className="h-3.5 w-3.5" />
            New
          </button>
        </div>

        {showNewForm && (
          <form onSubmit={handleSubmit} className="mt-3 space-y-2.5 border-t border-slate-100 pt-3">
            <div>
              <label className="block text-xs font-medium text-slate-700" htmlFor="new-proj-name">
                Project Name
              </label>
              <input
                id="new-proj-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Mobile Checkout"
                required
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-medium text-slate-700" htmlFor="new-src-loc">
                  Source Locale
                </label>
                <input
                  id="new-src-loc"
                  value={sourceLocale}
                  onChange={(e) => setSourceLocale(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700" htmlFor="new-proj-fmt">
                  Format
                </label>
                <select
                  id="new-proj-fmt"
                  value={defaultFormat}
                  onChange={(e) => setDefaultFormat(e.target.value as BundleFormat)}
                  className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-xs"
                >
                  <option value="json">JSON</option>
                  <option value="po">PO</option>
                  <option value="arb">ARB</option>
                  <option value="markdown">Markdown</option>
                  <option value="xliff">XLIFF 2.0</option>
                  <option value="android_xml">Android XML</option>
                  <option value="ios_strings">iOS .strings</option>
                </select>
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700" htmlFor="new-tgt-locs">
                Target Locales
              </label>
              <input
                id="new-tgt-locs"
                value={targetLocalesRaw}
                onChange={(e) => setTargetLocalesRaw(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
              />
            </div>
            {errorMsg && <p className="text-xs text-rose-600">{errorMsg}</p>}
            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? 'Creating...' : 'Create Project'}
            </button>
          </form>
        )}

        <div className="mt-3 space-y-1.5">
          {projects.map((project) => {
            const isSelected = project.id === selectedProjectId;
            return (
              <button
                key={project.id}
                type="button"
                onClick={() => onSelectProject(project.id)}
                className={`w-full rounded-lg border px-3 py-2 text-left transition ${
                  isSelected
                    ? 'border-indigo-200 bg-indigo-50/70 text-indigo-950'
                    : 'border-slate-100 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-semibold">{project.name}</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-slate-600">
                    {project.default_format}
                  </span>
                </div>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  {project.source_locale} → {project.target_locales.join(', ') || 'No targets'}
                </p>
              </button>
            );
          })}

          {projects.length === 0 && !loading && (
            <p className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-500">
              No projects yet. Create one or load the seeded SaaS demo workspace.
            </p>
          )}
        </div>

        <button
          type="button"
          onClick={() => void onSeedDemo()}
          className="mt-3 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100"
        >
          <Sparkles className="h-3.5 w-3.5" />
          Load Demo Project
        </button>
      </div>

      {activeProject && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
            <Globe className="h-3.5 w-3.5 text-indigo-600" />
            Target Locales
          </div>
          <div className="mt-3 space-y-2">
            {activeProject.target_locales.map((locale) => {
              const summary = parity?.locales.find((item) => item.locale === locale);
              const active = locale === selectedLocale;
              const pct = summary?.parity_percent ?? 0;
              const errCount = summary?.qa_error_keys ?? 0;

              return (
                <button
                  key={locale}
                  type="button"
                  onClick={() => onSelectLocale(locale)}
                  className={`w-full rounded-lg border p-2.5 text-left transition ${
                    active
                      ? 'border-indigo-300 bg-indigo-50/70'
                      : 'border-slate-100 hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-800">
                    <span>{locale}</span>
                    <div className="flex items-center gap-1.5">
                      {errCount > 0 && (
                        <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                          {errCount} err
                        </span>
                      )}
                      <span className="text-slate-600">{pct.toFixed(0)}%</span>
                    </div>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                    <div
                      className={`h-full rounded-full ${
                        errCount > 0 ? 'bg-amber-500' : 'bg-emerald-500'
                      }`}
                      style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                    />
                  </div>
                  {summary && (
                    <p className="mt-1 text-[11px] text-slate-500">
                      {summary.approved_keys}/{summary.total_keys} approved · {summary.missing_keys}{' '}
                      missing · {summary.stale_keys} stale
                    </p>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </aside>
  );
}

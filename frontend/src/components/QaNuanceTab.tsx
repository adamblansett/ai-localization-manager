import { useState, type FormEvent } from 'react';
import { AlertCircle, AlertTriangle, Info, Play, ShieldCheck } from 'lucide-react';
import { apiClient } from '../api/client';
import type { NuanceCheckResult, Project, QaFinding, QaRunResult } from '../types/api';

interface QaNuanceTabProps {
  project: Project;
  selectedLocale: string;
  findings: QaFinding[];
  onRefresh: () => Promise<void>;
}

export function QaNuanceTab({
  project,
  selectedLocale,
  findings,
  onRefresh,
}: QaNuanceTabProps) {
  const [running, setRunning] = useState(false);
  const [lastRun, setLastRun] = useState<QaRunResult | null>(null);
  const [severityFilter, setSeverityFilter] = useState('all');
  const [scopeLocaleOnly, setScopeLocaleOnly] = useState(false);

  const [sourceText, setSourceText] = useState(
    'Your invoice total of $1,250.00 is due on 04/15/2026. Contact billing@acme.io to touch base.',
  );
  const [targetText, setTargetText] = useState(
    'Ihre Rechnung über $1,250.00 ist am 04/15/2026 fällig. Du kannst uns schreiben.',
  );
  const [nuanceLocale, setNuanceLocale] = useState(selectedLocale);
  const [checkingNuance, setCheckingNuance] = useState(false);
  const [nuanceResult, setNuanceResult] = useState<NuanceCheckResult | null>(null);

  const visibleFindings = findings.filter((f) => {
    if (scopeLocaleOnly && f.locale !== selectedLocale) return false;
    if (severityFilter !== 'all' && f.severity !== severityFilter) return false;
    return true;
  });

  const errorCount = findings.filter((f) => f.severity === 'error').length;
  const warningCount = findings.filter((f) => f.severity === 'warning').length;
  const infoCount = findings.filter((f) => f.severity === 'info').length;

  async function handleRunQa() {
    setRunning(true);
    try {
      const res = await apiClient.runQa(project.id, {
        locale: scopeLocaleOnly ? selectedLocale : undefined,
        include_nuance: true,
      });
      setLastRun(res);
      await onRefresh();
    } finally {
      setRunning(false);
    }
  }

  async function handleNuanceSubmit(e: FormEvent) {
    e.preventDefault();
    setCheckingNuance(true);
    try {
      const res = await apiClient.nuanceCheck(project.id, {
        source_text: sourceText,
        target_text: targetText,
        source_locale: project.source_locale,
        target_locale: nuanceLocale,
        include_llm_advice: true,
      });
      setNuanceResult(res);
    } finally {
      setCheckingNuance(false);
    }
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Deterministic QA & Cultural Nuance Findings
            </h3>
            <p className="text-xs text-slate-500">
              Placeholders, HTML/Markdown tags, length bounds, RTL BiDi isolates, glossary, and
              locale register checks.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={scopeLocaleOnly}
                onChange={(e) => setScopeLocaleOnly(e.target.checked)}
              />
              {selectedLocale} only
            </label>
            <button
              type="button"
              disabled={running}
              onClick={() => void handleRunQa()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {running ? 'Scanning...' : 'Run QA Suite'}
            </button>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-3 gap-3">
          <div className="rounded-lg border border-rose-100 bg-rose-50/70 p-3">
            <p className="text-[11px] font-medium text-rose-700">Blocking Errors</p>
            <p className="mt-0.5 text-lg font-bold text-rose-900">{errorCount}</p>
          </div>
          <div className="rounded-lg border border-amber-100 bg-amber-50/70 p-3">
            <p className="text-[11px] font-medium text-amber-800">Warnings</p>
            <p className="mt-0.5 text-lg font-bold text-amber-900">{warningCount}</p>
          </div>
          <div className="rounded-lg border border-sky-100 bg-sky-50/70 p-3">
            <p className="text-[11px] font-medium text-sky-800">Nuance Advisories</p>
            <p className="mt-0.5 text-lg font-bold text-sky-900">{infoCount}</p>
          </div>
        </div>

        {lastRun && (
          <p className="mt-3 text-xs text-slate-600">
            Scanned {lastRun.scanned_translations} translation(s): {lastRun.error_count} error(s),{' '}
            {lastRun.warning_count} warning(s), {lastRun.info_count} info.
          </p>
        )}

        <div className="mt-4 flex items-center gap-2">
          <label className="text-xs font-medium text-slate-700" htmlFor="qa-sev-filter">
            Severity
          </label>
          <select
            id="qa-sev-filter"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="rounded-md border border-slate-200 px-2.5 py-1 text-xs"
          >
            <option value="all">All Severities</option>
            <option value="error">Errors</option>
            <option value="warning">Warnings</option>
            <option value="info">Info</option>
          </select>
        </div>

        <div className="mt-3 max-h-80 space-y-2 overflow-y-auto">
          {visibleFindings.map((finding) => (
            <div
              key={finding.id}
              className="flex items-start gap-2.5 rounded-lg border border-slate-100 p-3 text-xs"
            >
              {finding.severity === 'error' ? (
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              ) : finding.severity === 'warning' ? (
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              ) : (
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-600" />
              )}
              <div className="flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold">
                    {finding.key_name || finding.translation_id}
                  </code>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                    {finding.locale || 'n/a'}
                  </span>
                  <span className="font-semibold text-slate-800">{finding.rule_code}</span>
                </div>
                <p className="mt-1 text-slate-700">{finding.message}</p>
                {finding.suggestion && (
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    Fix: {finding.suggestion}
                  </p>
                )}
              </div>
            </div>
          ))}
          {visibleFindings.length === 0 && (
            <p className="py-4 text-center text-xs text-slate-500">No open QA findings.</p>
          )}
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-600" />
          <h3 className="text-sm font-semibold text-slate-900">
            Cultural Nuance & PII-Guarded Review Sandbox
          </h3>
        </div>
        <form onSubmit={handleNuanceSubmit} className="mt-3 space-y-3">
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-700" htmlFor="nuance-src">
                Source Copy ({project.source_locale})
              </label>
              <textarea
                id="nuance-src"
                rows={3}
                value={sourceText}
                onChange={(e) => setSourceText(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700" htmlFor="nuance-tgt">
                Target Copy
              </label>
              <textarea
                id="nuance-tgt"
                rows={3}
                value={targetText}
                onChange={(e) => setTargetText(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-xs"
              />
            </div>
          </div>

          <div className="flex items-center gap-3">
            <label className="text-xs font-medium text-slate-700" htmlFor="nuance-loc">
              Target Locale
            </label>
            <input
              id="nuance-loc"
              value={nuanceLocale}
              onChange={(e) => setNuanceLocale(e.target.value)}
              className="w-28 rounded-md border border-slate-300 px-2 py-1 text-xs"
            />
            <button
              type="submit"
              disabled={checkingNuance}
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {checkingNuance ? 'Analyzing...' : 'Analyze Nuance'}
            </button>
          </div>
        </form>

        {nuanceResult && (
          <div className="mt-4 space-y-2 border-t border-slate-100 pt-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-medium text-indigo-800">
                Provider: {nuanceResult.provider_used}
              </span>
              {nuanceResult.pii_redacted && (
                <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 font-medium text-emerald-800">
                  PII Scrubbed ({nuanceResult.pii_redacted_count})
                </span>
              )}
              <span className="text-slate-600">{nuanceResult.register_assessment}</span>
            </div>

            {nuanceResult.issues.map((issue, idx) => (
              <div key={`${issue.rule_code}-${idx}`} className="rounded-md bg-amber-50 p-2 text-amber-950">
                <span className="font-semibold">[{issue.rule_code}]</span> {issue.message}
              </div>
            ))}

            {nuanceResult.llm_suggestions.length > 0 && (
              <ul className="list-disc space-y-1 pl-5 text-slate-600">
                {nuanceResult.llm_suggestions.map((tip) => (
                  <li key={tip}>{tip}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

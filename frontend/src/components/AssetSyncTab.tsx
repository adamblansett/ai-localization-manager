import { useState, type ChangeEvent, type FormEvent } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  Clock,
  Search,
  Sparkles,
  Upload,
} from 'lucide-react';
import { apiClient } from '../api/client';
import type {
  AiTranslateResult,
  BackgroundJob,
  BundleFormat,
  BundleImportResult,
  CatalogEntry,
  LocaleParity,
  Project,
} from '../types/api';

interface AssetSyncTabProps {
  project: Project;
  selectedLocale: string;
  paritySummary: LocaleParity | null;
  entries: CatalogEntry[];
  jobs: BackgroundJob[];
  onRefresh: () => Promise<void>;
}

const SAMPLE_BUNDLES: Record<BundleFormat, string> = {
  json: JSON.stringify(
    {
      nav: { billing: 'Billing & Plans' },
      auth: { welcome_banner: 'Welcome back, {user_name}! You have {count} unread alerts.' },
      release: { new_notice: 'Release {version} deployed to {region}.' },
    },
    null,
    2,
  ),
  po: `msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"

#. Banner notification
msgid "notifications.sync_complete"
msgstr "Catalog sync finished for {locale}."
`,
  arb: JSON.stringify(
    {
      '@@locale': 'en-US',
      checkoutTitle: 'Complete your order for {total}',
      '@checkoutTitle': {
        description: 'Checkout header title',
        maxLength: 48,
      },
    },
    null,
    2,
  ),
  markdown: `---
title: "Localization Release Notes"
---

## Key Updates

Verify all {locale} bundles pass missing-key checks before tagging.
`,
  xliff: `<?xml version="1.0" encoding="UTF-8"?>
<xliff version="2.0" xmlns="urn:oasis:names:tc:xliff:document:2.0" srcLang="en-US" trgLang="es-MX">
  <file id="f1">
    <unit id="checkout.submit">
      <segment>
        <source>Complete checkout for {total}</source>
      </segment>
    </unit>
  </file>
</xliff>
`,
  android_xml: `<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="mobile_push_opt_in">Enable push alerts for {workspace}</string>
</resources>
`,
  ios_strings: `/* Onboarding prompt */
"ios_welcome_cta" = "Continue in Antigravity";
`,
};

const RTL_PREFIXES = ['ar', 'he', 'fa', 'ur'];

export function AssetSyncTab({
  project,
  selectedLocale,
  paritySummary,
  entries,
  jobs,
  onRefresh,
}: AssetSyncTabProps) {
  const [showImporter, setShowImporter] = useState(false);
  const [importFormat, setImportFormat] = useState<BundleFormat>(project.default_format || 'json');
  const [isSourceImport, setIsSourceImport] = useState(true);
  const [importContent, setImportContent] = useState(SAMPLE_BUNDLES.json);
  const [importResult, setImportResult] = useState<BundleImportResult | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);

  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [onlyErrors, setOnlyErrors] = useState(false);
  const [onlyStale, setOnlyStale] = useState(false);

  const [draftEdits, setDraftEdits] = useState<Record<string, string>>({});
  const [busyKeyId, setBusyKeyId] = useState<string | null>(null);
  const [batchBusy, setBatchBusy] = useState(false);
  const [actionBanner, setActionBanner] = useState<string | null>(null);
  const [aiInsights, setAiInsights] = useState<Record<string, AiTranslateResult>>({});

  const isRtl = RTL_PREFIXES.some((prefix) => selectedLocale.toLowerCase().startsWith(prefix));

  const filteredEntries = entries.filter((entry) => {
    const tr = entry.translation;
    const status = tr?.status ?? 'missing';
    const hasError = (tr?.qa_findings ?? []).some((f) => f.severity === 'error');
    if (statusFilter !== 'all' && status !== statusFilter) return false;
    if (onlyErrors && !hasError) return false;
    if (onlyStale && !tr?.is_stale) return false;
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      const hay = `${entry.key_name} ${entry.source_text} ${tr?.translated_text ?? ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  async function handleImport(e: FormEvent) {
    e.preventDefault();
    setImporting(true);
    setImportError(null);
    try {
      const res = await apiClient.importBundle(project.id, {
        format: importFormat,
        content: importContent,
        locale: isSourceImport ? project.source_locale : selectedLocale,
        is_source: isSourceImport,
      });
      setImportResult(res);
      await onRefresh();
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'Bundle import failed');
    } finally {
      setImporting(false);
    }
  }

  async function handleSaveTranslation(entry: CatalogEntry, targetStatus: 'draft' | 'in_review') {
    const text = draftEdits[entry.source_key_id] ?? entry.translation?.translated_text ?? '';
    setBusyKeyId(entry.source_key_id);
    setActionBanner(null);
    try {
      await apiClient.upsertTranslation(project.id, entry.source_key_id, selectedLocale, {
        translated_text: text,
        status: targetStatus,
      });
      setActionBanner(`Saved '${entry.key_name}' (${selectedLocale}) as ${targetStatus}.`);
      await onRefresh();
    } catch (err) {
      setActionBanner(err instanceof Error ? err.message : 'Save failed');
    } finally {
      setBusyKeyId(null);
    }
  }

  async function handleAiDraft(entry: CatalogEntry) {
    setBusyKeyId(entry.source_key_id);
    setActionBanner(null);
    try {
      const result = await apiClient.aiTranslateEntry(
        project.id,
        entry.source_key_id,
        selectedLocale,
      );
      setAiInsights((prev) => ({ ...prev, [entry.source_key_id]: result }));
      setDraftEdits((prev) => ({
        ...prev,
        [entry.source_key_id]: result.entry.translation?.translated_text ?? '',
      }));
      setActionBanner(
        `AI drafted '${entry.key_name}' via ${result.provider_used}${
          result.pii_redacted ? ` (${result.pii_redacted_count} PII scrubbed)` : ''
        }.`,
      );
      await onRefresh();
    } catch (err) {
      setActionBanner(err instanceof Error ? err.message : 'AI draft failed');
    } finally {
      setBusyKeyId(null);
    }
  }

  async function handleBatchAiMissing() {
    setBatchBusy(true);
    setActionBanner(null);
    try {
      const res = await apiClient.batchTranslateMissing(project.id, selectedLocale, false);
      setActionBanner(
        `Batch drafted ${res.processed_count} missing key(s) for ${res.locale} (${res.qa_findings_created} QA findings).`,
      );
      await onRefresh();
    } catch (err) {
      setActionBanner(err instanceof Error ? err.message : 'Batch translation failed');
    } finally {
      setBatchBusy(false);
    }
  }

  async function handleFileUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setImporting(true);
    setImportError(null);
    try {
      const res = await apiClient.uploadBundle(project.id, {
        file,
        locale: isSourceImport ? project.source_locale : selectedLocale,
        is_source: isSourceImport,
      });
      setImportResult(res);
      await onRefresh();
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'File upload failed');
    } finally {
      setImporting(false);
      e.target.value = '';
    }
  }

  async function handleEnqueueBatchJob() {
    setBatchBusy(true);
    setActionBanner(null);
    try {
      const job = await apiClient.enqueueBatchJob(project.id, {
        locale: selectedLocale,
        include_stale: false,
      });
      setActionBanner(
        `Background AI job ${job.status}: processed ${job.processed_items}/${job.total_items} key(s) for ${selectedLocale}.`,
      );
      await onRefresh();
    } catch (err) {
      setActionBanner(err instanceof Error ? err.message : 'Background job failed');
    } finally {
      setBatchBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Parity ({selectedLocale})</p>
          <p className="mt-1 text-xl font-bold text-slate-900">
            {(paritySummary?.parity_percent ?? 0).toFixed(1)}%
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Approved</p>
          <p className="mt-1 text-xl font-bold text-emerald-700">
            {paritySummary?.approved_keys ?? 0}/{paritySummary?.total_keys ?? entries.length}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Missing Keys</p>
          <p className="mt-1 text-xl font-bold text-amber-700">
            {paritySummary?.missing_keys ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Stale Keys</p>
          <p className="mt-1 text-xl font-bold text-indigo-700">
            {paritySummary?.stale_keys ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <p className="text-[11px] font-medium text-slate-500">QA Errors</p>
          <p className="mt-1 text-xl font-bold text-rose-700">
            {paritySummary?.qa_error_keys ?? 0}
          </p>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Multi-Format Asset Sync & Bundle Importer
            </h3>
            <p className="text-xs text-slate-500">
              Import or upload JSON, PO, ARB, Markdown, XLIFF, Android XML, or iOS .strings bundles.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleBatchAiMissing()}
              disabled={batchBusy}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {batchBusy ? 'Drafting...' : `AI Draft Missing (${selectedLocale})`}
            </button>
            <button
              type="button"
              onClick={() => void handleEnqueueBatchJob()}
              disabled={batchBusy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
            >
              <Clock className="h-3.5 w-3.5" />
              Run Async Job
            </button>
            <button
              type="button"
              onClick={() => setShowImporter((prev) => !prev)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Upload className="h-3.5 w-3.5" />
              {showImporter ? 'Hide Importer' : 'Import Bundle'}
            </button>
          </div>
        </div>

        {jobs.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-2.5 text-[11px] text-slate-600">
            <span className="font-semibold text-slate-700">Recent Jobs:</span>
            {jobs.slice(0, 3).map((job) => (
              <span
                key={job.id}
                className="rounded-full bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700"
              >
                {job.job_type} ({job.locale ?? 'all'}): {job.status} {job.processed_items}/
                {job.total_items}
              </span>
            ))}
          </div>
        )}

        {showImporter && (
          <form onSubmit={handleImport} className="mt-4 space-y-3 border-t border-slate-100 pt-4">
            <div className="flex flex-wrap items-center gap-3">
              <label className="text-xs font-medium text-slate-700">
                Format
                <select
                  aria-label="Bundle Format"
                  value={importFormat}
                  onChange={(e) => {
                    const nextFmt = e.target.value as BundleFormat;
                    setImportFormat(nextFmt);
                    setImportContent(SAMPLE_BUNDLES[nextFmt]);
                  }}
                  className="ml-2 rounded-md border border-slate-300 px-2 py-1 text-xs"
                >
                  <option value="json">JSON</option>
                  <option value="po">PO (Gettext)</option>
                  <option value="arb">ARB (Flutter)</option>
                  <option value="markdown">Markdown</option>
                  <option value="xliff">XLIFF 2.0</option>
                  <option value="android_xml">Android XML</option>
                  <option value="ios_strings">iOS .strings</option>
                </select>
              </label>

              <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
                <input
                  type="radio"
                  checked={isSourceImport}
                  onChange={() => setIsSourceImport(true)}
                />
                Source ({project.source_locale})
              </label>
              <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
                <input
                  type="radio"
                  checked={!isSourceImport}
                  onChange={() => setIsSourceImport(false)}
                />
                Target ({selectedLocale})
              </label>

              <label className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">
                Upload File
                <input
                  aria-label="Upload Bundle File"
                  type="file"
                  accept=".json,.po,.pot,.arb,.md,.markdown,.xlf,.xliff,.xml,.strings"
                  onChange={(e) => void handleFileUpload(e)}
                  className="sr-only"
                />
              </label>

              <button
                type="button"
                onClick={() => setImportContent(SAMPLE_BUNDLES[importFormat])}
                className="ml-auto text-xs font-medium text-indigo-600 hover:underline"
              >
                Load {importFormat.toUpperCase()} sample
              </button>
            </div>

            <textarea
              aria-label="Bundle Content"
              rows={7}
              value={importContent}
              onChange={(e) => setImportContent(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-slate-50 p-2.5 font-mono text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
            />

            {importError && <p className="text-xs text-rose-600">{importError}</p>}

            {importResult && (
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-xs text-emerald-900">
                Imported {importResult.parsed_count} key(s) ({importResult.format.toUpperCase()}):{' '}
                <strong>+{importResult.added_keys.length} added</strong> ·{' '}
                <strong>~{importResult.updated_keys.length} updated</strong> ·{' '}
                <strong>={importResult.unchanged_keys.length} unchanged</strong> ·{' '}
                <strong>{importResult.stale_translations_flagged} stale flagged</strong>
              </div>
            )}

            <button
              type="submit"
              disabled={importing}
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {importing ? 'Importing...' : 'Run Import & Key Diff'}
            </button>
          </form>
        )}
      </div>

      {actionBanner && (
        <div className="rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-medium text-indigo-900">
          {actionBanner}
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 p-3.5">
          <div className="relative min-w-[200px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              aria-label="Search keys"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search key, source copy, or translation..."
              className="w-full rounded-md border border-slate-200 py-1.5 pl-8 pr-3 text-xs focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-md border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700"
          >
            <option value="all">All Statuses</option>
            <option value="missing">Missing</option>
            <option value="draft">Draft</option>
            <option value="in_review">In Review</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={onlyErrors}
              onChange={(e) => setOnlyErrors(e.target.checked)}
            />
            QA Errors Only
          </label>
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={onlyStale}
              onChange={(e) => setOnlyStale(e.target.checked)}
            />
            Stale Only
          </label>
        </div>

        <div className="divide-y divide-slate-100">
          {filteredEntries.map((entry) => {
            const tr = entry.translation;
            const currentVal = draftEdits[entry.source_key_id] ?? tr?.translated_text ?? '';
            const status = tr?.status ?? 'missing';
            const findings = tr?.qa_findings ?? [];
            const insight = aiInsights[entry.source_key_id];
            const isBusy = busyKeyId === entry.source_key_id;

            return (
              <div key={entry.source_key_id} className="space-y-2.5 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <code className="rounded bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-800">
                      {entry.key_name}
                    </code>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold capitalize ${
                        status === 'approved'
                          ? 'bg-emerald-100 text-emerald-800'
                          : status === 'in_review'
                          ? 'bg-indigo-100 text-indigo-800'
                          : status === 'rejected'
                          ? 'bg-rose-100 text-rose-800'
                          : status === 'missing'
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-slate-100 text-slate-700'
                      }`}
                    >
                      {status.replace('_', ' ')}
                    </span>
                    {tr?.is_stale && (
                      <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                        Stale
                      </span>
                    )}
                    {tr && (
                      <span className="text-[11px] text-slate-400">via {tr.provider}</span>
                    )}
                    {entry.max_length !== null && (
                      <span className="text-[11px] text-slate-500">
                        max {entry.max_length} chars
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleAiDraft(entry)}
                      className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                    >
                      <Sparkles className="h-3 w-3" />
                      AI Draft
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleSaveTranslation(entry, 'draft')}
                      className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                    >
                      Save Draft
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleSaveTranslation(entry, 'in_review')}
                      className="inline-flex items-center gap-1 rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                    >
                      <Check className="h-3 w-3" />
                      Send to Review
                    </button>
                  </div>
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                  <div className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
                    <p className="text-[11px] font-medium text-slate-500">
                      Source ({project.source_locale})
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-slate-800">
                      {entry.source_text}
                    </p>
                    {entry.context && (
                      <p className="mt-1 text-[11px] text-slate-500">Context: {entry.context}</p>
                    )}
                    {entry.placeholders.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {entry.placeholders.map((ph) => (
                          <span
                            key={ph}
                            className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-indigo-700 ring-1 ring-indigo-100"
                          >
                            {ph}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div>
                    <textarea
                      aria-label={`Translation for ${entry.key_name}`}
                      dir={isRtl ? 'rtl' : 'ltr'}
                      rows={2}
                      value={currentVal}
                      onChange={(e) =>
                        setDraftEdits((prev) => ({
                          ...prev,
                          [entry.source_key_id]: e.target.value,
                        }))
                      }
                      placeholder={`Enter ${selectedLocale} translation...`}
                      className="w-full rounded-lg border border-slate-200 p-2.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                </div>

                {findings.length > 0 && (
                  <div className="space-y-1">
                    {findings.map((finding) => (
                      <div
                        key={finding.id}
                        className={`flex items-start gap-2 rounded-md px-2.5 py-1.5 text-xs ${
                          finding.severity === 'error'
                            ? 'bg-rose-50 text-rose-800'
                            : finding.severity === 'warning'
                            ? 'bg-amber-50 text-amber-900'
                            : 'bg-sky-50 text-sky-900'
                        }`}
                      >
                        {finding.severity === 'error' ? (
                          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        ) : (
                          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        )}
                        <div>
                          <span className="font-semibold">[{finding.rule_code}]</span>{' '}
                          {finding.message}
                          {finding.suggestion && (
                            <span className="block text-[11px] opacity-85">
                              Suggestion: {finding.suggestion}
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {insight && insight.tm_matches.length > 0 && (
                  <div className="rounded-md border border-indigo-100 bg-indigo-50/50 px-2.5 py-1.5 text-[11px] text-indigo-900">
                    TM Reference ({Math.round(insight.tm_matches[0].similarity_score * 100)}%{' '}
                    {insight.tm_matches[0].match_type}):{' '}
                    <span className="font-medium">{insight.tm_matches[0].target_text}</span>
                  </div>
                )}
              </div>
            );
          })}

          {filteredEntries.length === 0 && (
            <p className="p-6 text-center text-xs text-slate-500">
              No catalog keys match the current filters.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

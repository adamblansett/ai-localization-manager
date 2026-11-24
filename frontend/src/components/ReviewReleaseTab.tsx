import { useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileCode2,
  GitBranch,
  History,
  XCircle,
} from 'lucide-react';
import { apiClient, ApiError } from '../api/client';
import type {
  AuditEvent,
  BundleFormat,
  CiGateResult,
  ExportBundleResult,
  Project,
  PseudoLocalizeResult,
  ReviewQueueItem,
} from '../types/api';

interface ReviewReleaseTabProps {
  project: Project;
  selectedLocale: string;
  reviewQueue: ReviewQueueItem[];
  auditEvents: AuditEvent[];
  onRefresh: () => Promise<void>;
}

export function ReviewReleaseTab({
  project,
  selectedLocale,
  reviewQueue,
  auditEvents,
  onRefresh,
}: ReviewReleaseTabProps) {
  const [reviewer, setReviewer] = useState('Elena Vance (Lead Linguist)');
  const [comments, setComments] = useState<Record<string, string>>({});
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [forceFlags, setForceFlags] = useState<Record<string, boolean>>({});
  const [reviewFeedback, setReviewFeedback] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);

  const [pseudoMode, setPseudoMode] = useState<'accented' | 'rtl_mirror'>('accented');
  const [pseudoFormat, setPseudoFormat] = useState<BundleFormat>(project.default_format || 'json');
  const [pseudoText, setPseudoText] = useState('');
  const [pseudoResult, setPseudoResult] = useState<PseudoLocalizeResult | null>(null);

  const [failMissing, setFailMissing] = useState(true);
  const [failStale, setFailStale] = useState(true);
  const [failQaErrors, setFailQaErrors] = useState(true);
  const [requireApproved, setRequireApproved] = useState(false);
  const [ciGateResult, setCiGateResult] = useState<CiGateResult | null>(null);

  const [exportFormat, setExportFormat] = useState<BundleFormat>(project.default_format || 'json');
  const [approvedOnly, setApprovedOnly] = useState(true);
  const [exportResult, setExportResult] = useState<ExportBundleResult | null>(null);

  async function handleDecision(
    item: ReviewQueueItem,
    decision: 'approved' | 'rejected' | 'in_review',
  ) {
    setReviewError(null);
    setReviewFeedback(null);
    const overrideText = overrides[item.translation_id];
    const comment = comments[item.translation_id] ?? '';
    const forceApprove = Boolean(forceFlags[item.translation_id]);

    try {
      const res = await apiClient.submitReviewDecision(project.id, item.translation_id, {
        decision,
        reviewer: reviewer.trim() || 'Lead Linguist',
        comment,
        override_text: overrideText !== undefined ? overrideText : undefined,
        force_approve: forceApprove,
      });
      setReviewFeedback(
        `${item.key_name} (${item.locale}) marked ${res.translation.status}${
          res.tm_harvested ? ' and harvested into Translation Memory.' : '.'
        }`,
      );
      await onRefresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setReviewError(err.message);
      } else {
        setReviewError(err instanceof Error ? err.message : 'Review submission failed');
      }
    }
  }

  async function handlePseudoRun() {
    const res = await apiClient.pseudoLocalize(project.id, {
      text: pseudoText.trim() ? pseudoText.trim() : undefined,
      mode: pseudoMode,
      format: pseudoFormat,
    });
    setPseudoResult(res);
  }

  async function handleCiGate() {
    const res = await apiClient.runCiGate(project.id, {
      fail_on_missing: failMissing,
      fail_on_stale: failStale,
      fail_on_qa_errors: failQaErrors,
      require_approved: requireApproved,
    });
    setCiGateResult(res);
  }

  async function handleExport() {
    const res = await apiClient.exportBundle(project.id, {
      locale: selectedLocale,
      format: exportFormat,
      approvedOnly,
    });
    setExportResult(res);
    await onRefresh();
  }

  function handleDownloadExport() {
    if (!exportResult) return;
    const blob = new Blob([exportResult.content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = exportResult.filename;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Human-in-the-Loop Linguist Sign-Off Queue ({reviewQueue.length})
            </h3>
            <p className="text-xs text-slate-500">
              Approving a translation commits an immutable audit entry and auto-harvests it to TM.
            </p>
          </div>
          <label className="text-xs font-medium text-slate-700">
            Reviewer
            <input
              aria-label="Reviewer Name"
              value={reviewer}
              onChange={(e) => setReviewer(e.target.value)}
              className="ml-2 rounded-md border border-slate-300 px-2.5 py-1 text-xs"
            />
          </label>
        </div>

        {reviewFeedback && (
          <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
            {reviewFeedback}
          </div>
        )}
        {reviewError && (
          <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900">
            {reviewError}
          </div>
        )}

        <div className="mt-4 space-y-3">
          {reviewQueue.map((item) => {
            const overrideVal = overrides[item.translation_id] ?? item.translated_text;
            const commentVal = comments[item.translation_id] ?? '';

            return (
              <div
                key={item.translation_id}
                className="space-y-2.5 rounded-lg border border-slate-200 p-3.5 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <code className="rounded bg-slate-100 px-2 py-0.5 font-semibold text-slate-800">
                      {item.key_name}
                    </code>
                    <span className="rounded bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700">
                      {item.locale}
                    </span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 capitalize text-slate-700">
                      {item.status.replace('_', ' ')}
                    </span>
                    {item.qa_error_count > 0 && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 font-semibold text-rose-800">
                        <AlertCircle className="h-3 w-3" />
                        {item.qa_error_count} QA error(s)
                      </span>
                    )}
                  </div>
                </div>

                <p className="rounded bg-slate-50 p-2 text-slate-700">
                  <strong>Source:</strong> {item.source_text}
                </p>

                <textarea
                  aria-label={`Review override for ${item.key_name} ${item.locale}`}
                  rows={2}
                  value={overrideVal}
                  onChange={(e) =>
                    setOverrides((prev) => ({
                      ...prev,
                      [item.translation_id]: e.target.value,
                    }))
                  }
                  className="w-full rounded-md border border-slate-200 p-2 text-xs"
                />

                {item.qa_findings.length > 0 && (
                  <ul className="space-y-1">
                    {item.qa_findings.map((f) => (
                      <li
                        key={f.id}
                        className={`rounded px-2 py-1 text-[11px] ${
                          f.severity === 'error'
                            ? 'bg-rose-50 text-rose-800'
                            : 'bg-amber-50 text-amber-900'
                        }`}
                      >
                        <strong>[{f.rule_code}]</strong> {f.message}
                      </li>
                    ))}
                  </ul>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <input
                    aria-label={`Review comment for ${item.key_name} ${item.locale}`}
                    value={commentVal}
                    onChange={(e) =>
                      setComments((prev) => ({
                        ...prev,
                        [item.translation_id]: e.target.value,
                      }))
                    }
                    placeholder="Linguist sign-off or rejection note..."
                    className="min-w-[200px] flex-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs"
                  />
                  {item.qa_error_count > 0 && (
                    <label className="inline-flex items-center gap-1 text-[11px] text-rose-700">
                      <input
                        type="checkbox"
                        checked={Boolean(forceFlags[item.translation_id])}
                        onChange={(e) =>
                          setForceFlags((prev) => ({
                            ...prev,
                            [item.translation_id]: e.target.checked,
                          }))
                        }
                      />
                      Force Approve
                    </label>
                  )}
                  <button
                    type="button"
                    onClick={() => void handleDecision(item, 'approved')}
                    className="inline-flex items-center gap-1 rounded-md bg-emerald-700 px-2.5 py-1 font-semibold text-white hover:bg-emerald-800"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Approve
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDecision(item, 'rejected')}
                    className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-100"
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    Reject
                  </button>
                </div>
              </div>
            );
          })}

          {reviewQueue.length === 0 && (
            <p className="py-4 text-center text-xs text-slate-500">
              All translated keys are currently signed off!
            </p>
          )}
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2">
            <FileCode2 className="h-4 w-4 text-indigo-600" />
            <h3 className="text-sm font-semibold text-slate-900">Pseudo-Localization Check</h3>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <select
              aria-label="Pseudo Mode"
              value={pseudoMode}
              onChange={(e) => setPseudoMode(e.target.value as 'accented' | 'rtl_mirror')}
              className="rounded-md border border-slate-300 px-2 py-1"
            >
              <option value="accented">Accented Expansion (+35%)</option>
              <option value="rtl_mirror">RTL Mirror (BiDi Isolates)</option>
            </select>
            <select
              aria-label="Pseudo Bundle Format"
              value={pseudoFormat}
              onChange={(e) => setPseudoFormat(e.target.value as BundleFormat)}
              className="rounded-md border border-slate-300 px-2 py-1"
            >
              <option value="json">JSON</option>
              <option value="po">PO</option>
              <option value="arb">ARB</option>
              <option value="markdown">Markdown</option>
            </select>
            <button
              type="button"
              onClick={() => void handlePseudoRun()}
              className="rounded-md bg-indigo-600 px-3 py-1 font-semibold text-white hover:bg-indigo-700"
            >
              Preview Pseudo-L10n
            </button>
          </div>
          <input
            aria-label="Ad-hoc pseudo text"
            value={pseudoText}
            onChange={(e) => setPseudoText(e.target.value)}
            placeholder="Optional ad-hoc text (leave blank to preview entire project bundle)..."
            className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs"
          />
          {pseudoResult && (
            <pre className="max-h-56 overflow-auto rounded-lg bg-slate-900 p-3 text-[11px] text-slate-100">
              {pseudoResult.preview_text ?? pseudoResult.bundle_content}
            </pre>
          )}
        </section>

        <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2">
            <GitBranch className="h-4 w-4 text-emerald-600" />
            <h3 className="text-sm font-semibold text-slate-900">CI Missing-Key Release Gate</h3>
          </div>
          <div className="flex flex-wrap gap-3 text-xs text-slate-700">
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={failMissing}
                onChange={(e) => setFailMissing(e.target.checked)}
              />
              Fail on Missing
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={failStale}
                onChange={(e) => setFailStale(e.target.checked)}
              />
              Fail on Stale
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={failQaErrors}
                onChange={(e) => setFailQaErrors(e.target.checked)}
              />
              Fail on QA Errors
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={requireApproved}
                onChange={(e) => setRequireApproved(e.target.checked)}
              />
              Require Approved
            </label>
          </div>
          <button
            type="button"
            onClick={() => void handleCiGate()}
            className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            Run CI Release Gate
          </button>

          {ciGateResult && (
            <div
              className={`rounded-lg border p-3 text-xs ${
                ciGateResult.passed
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-950'
                  : 'border-rose-200 bg-rose-50 text-rose-950'
              }`}
            >
              <p className="font-bold">
                CI Verdict: {ciGateResult.passed ? 'PASSED' : 'BLOCKED'} (exit code{' '}
                {ciGateResult.exit_code})
              </p>
              {ciGateResult.blocking_issues.length > 0 && (
                <ul className="mt-2 list-disc space-y-1 pl-4">
                  {ciGateResult.blocking_issues.map((issue, idx) => (
                    <li key={`${issue.locale}-${issue.type}-${idx}`}>
                      <strong>[{issue.locale}]</strong> {issue.message}{' '}
                      {issue.keys.length > 0 && (
                        <span className="font-mono text-[11px]">
                          ({issue.keys.slice(0, 4).join(', ')}
                          {issue.keys.length > 4 ? '…' : ''})
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <pre className="overflow-x-auto rounded-lg bg-slate-50 p-2.5 text-[10px] text-slate-700">
            {`curl -fsS -X POST http://localhost:8000/api/v1/projects/${project.id}/review/ci-gate -H "Content-Type: application/json" -d '{"fail_on_missing":true,"fail_on_qa_errors":true}'`}
          </pre>
        </section>
      </div>

      <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Download className="h-4 w-4 text-indigo-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Export Localized Bundle ({selectedLocale})
            </h3>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <select
              aria-label="Export Format"
              value={exportFormat}
              onChange={(e) => setExportFormat(e.target.value as BundleFormat)}
              className="rounded-md border border-slate-300 px-2 py-1"
            >
              <option value="json">JSON</option>
              <option value="po">PO</option>
              <option value="arb">ARB</option>
              <option value="markdown">Markdown</option>
            </select>
            <label className="inline-flex items-center gap-1.5 text-slate-700">
              <input
                type="checkbox"
                checked={approvedOnly}
                onChange={(e) => setApprovedOnly(e.target.checked)}
              />
              Approved Only
            </label>
            <button
              type="button"
              onClick={() => void handleExport()}
              className="rounded-md bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-700"
            >
              Generate Export
            </button>
            {exportResult && (
              <button
                type="button"
                onClick={handleDownloadExport}
                className="rounded-md border border-slate-300 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50"
              >
                Download {exportResult.filename}
              </button>
            )}
          </div>
        </div>

        {exportResult && (
          <pre className="max-h-56 overflow-auto rounded-lg bg-slate-900 p-3 text-[11px] text-slate-100">
            {exportResult.content}
          </pre>
        )}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2">
          <History className="h-4 w-4 text-slate-600" />
          <h3 className="text-sm font-semibold text-slate-900">Immutable Audit Trail</h3>
        </div>
        <div className="mt-3 max-h-60 overflow-y-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-3">Action</th>
                <th className="py-2 pr-3">Actor</th>
                <th className="py-2 pr-3">Entity</th>
                <th className="py-2">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {auditEvents.map((ev) => (
                <tr key={ev.id}>
                  <td className="py-2 pr-3 font-mono font-medium text-slate-800">{ev.action}</td>
                  <td className="py-2 pr-3 text-slate-600">{ev.actor}</td>
                  <td className="py-2 pr-3 text-slate-500">{ev.entity_type}</td>
                  <td className="py-2 font-mono text-[11px] text-slate-500">
                    {JSON.stringify(ev.details)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

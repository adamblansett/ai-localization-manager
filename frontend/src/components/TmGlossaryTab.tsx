import { useState, type FormEvent } from 'react';
import { BookOpen, Database, Search, Trash2 } from 'lucide-react';
import { apiClient } from '../api/client';
import type { GlossaryTerm, Project, TmMatch, TmSegment } from '../types/api';

interface TmGlossaryTabProps {
  project: Project;
  selectedLocale: string;
  tmSegments: TmSegment[];
  glossaryTerms: GlossaryTerm[];
  onRefresh: () => Promise<void>;
}

export function TmGlossaryTab({
  project,
  selectedLocale,
  tmSegments,
  glossaryTerms,
  onRefresh,
}: TmGlossaryTabProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [searchMatches, setSearchMatches] = useState<TmMatch[] | null>(null);
  const [searching, setSearching] = useState(false);

  const [tmSource, setTmSource] = useState('');
  const [tmTarget, setTmTarget] = useState('');
  const [tmDomain, setTmDomain] = useState('product-ui');

  const [sourceTerm, setSourceTerm] = useState('');
  const [termLocale, setTermLocale] = useState(selectedLocale);
  const [targetTerm, setTargetTerm] = useState('');
  const [dnt, setDnt] = useState(false);
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [forbiddenRaw, setForbiddenRaw] = useState('');
  const [termNotes, setTermNotes] = useState('');

  async function handleTmSearch(e: FormEvent) {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    setSearching(true);
    try {
      const results = await apiClient.searchTm(project.id, {
        source_text: searchQuery.trim(),
        target_locale: selectedLocale,
        min_score: 0.35,
        limit: 8,
      });
      setSearchMatches(results);
    } finally {
      setSearching(false);
    }
  }

  async function handleAddTm(e: FormEvent) {
    e.preventDefault();
    if (!tmSource.trim() || !tmTarget.trim()) return;
    await apiClient.createTmSegment(project.id, {
      source_locale: project.source_locale,
      target_locale: selectedLocale,
      source_text: tmSource.trim(),
      target_text: tmTarget.trim(),
      domain_tag: tmDomain.trim() || 'general',
    });
    setTmSource('');
    setTmTarget('');
    await onRefresh();
  }

  async function handleAddGlossary(e: FormEvent) {
    e.preventDefault();
    if (!sourceTerm.trim()) return;
    await apiClient.createGlossaryTerm(project.id, {
      source_term: sourceTerm.trim(),
      target_locale: dnt ? '*' : termLocale.trim() || selectedLocale,
      target_term: dnt ? sourceTerm.trim() : targetTerm.trim() || sourceTerm.trim(),
      do_not_translate: dnt,
      case_sensitive: caseSensitive,
      forbidden_variants: forbiddenRaw
        .split(',')
        .map((v) => v.trim())
        .filter(Boolean),
      notes: termNotes.trim() || undefined,
    });
    setSourceTerm('');
    setTargetTerm('');
    setForbiddenRaw('');
    setTermNotes('');
    setDnt(false);
    await onRefresh();
  }

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-indigo-600" />
          <h3 className="text-sm font-semibold text-slate-900">
            Translation Memory ({selectedLocale})
          </h3>
        </div>

        <form onSubmit={handleTmSearch} className="flex gap-2">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              aria-label="Semantic TM Query"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={`Search fuzzy TM matches for ${selectedLocale}...`}
              className="w-full rounded-md border border-slate-300 py-1.5 pl-8 pr-3 text-xs"
            />
          </div>
          <button
            type="submit"
            disabled={searching}
            className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            {searching ? 'Searching...' : 'Fuzzy Match'}
          </button>
        </form>

        {searchMatches !== null && (
          <div className="space-y-1.5 rounded-lg border border-indigo-100 bg-indigo-50/40 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-indigo-700">
              Similarity Matches ({searchMatches.length})
            </p>
            {searchMatches.length === 0 ? (
              <p className="text-xs text-slate-500">No TM matches above threshold.</p>
            ) : (
              searchMatches.map((m) => (
                <div
                  key={m.segment_id}
                  className="rounded-md border border-indigo-100 bg-white p-2 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-800">{m.source_text}</span>
                    <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-800">
                      {Math.round(m.similarity_score * 100)}% · {m.match_type}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-600">{m.target_text}</p>
                </div>
              ))
            )}
          </div>
        )}

        <form onSubmit={handleAddTm} className="space-y-2 border-t border-slate-100 pt-3">
          <p className="text-xs font-semibold text-slate-700">Add TM Segment</p>
          <input
            aria-label="TM Source Text"
            value={tmSource}
            onChange={(e) => setTmSource(e.target.value)}
            placeholder={`Source (${project.source_locale})`}
            required
            className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
          />
          <div className="grid grid-cols-3 gap-2">
            <input
              aria-label="TM Target Text"
              value={tmTarget}
              onChange={(e) => setTmTarget(e.target.value)}
              placeholder={`Target (${selectedLocale})`}
              required
              className="col-span-2 rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              aria-label="TM Domain"
              value={tmDomain}
              onChange={(e) => setTmDomain(e.target.value)}
              placeholder="domain"
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
          <button
            type="submit"
            className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            Save Segment
          </button>
        </form>

        <div className="max-h-72 space-y-2 overflow-y-auto border-t border-slate-100 pt-3">
          {tmSegments.map((seg) => (
            <div
              key={seg.id}
              className="flex items-start justify-between gap-2 rounded-lg border border-slate-100 p-2.5 text-xs"
            >
              <div>
                <p className="font-medium text-slate-800">{seg.source_text}</p>
                <p className="mt-0.5 text-slate-600">{seg.target_text}</p>
                <p className="mt-1 text-[10px] text-slate-400">
                  {seg.target_locale} · {seg.domain_tag} · used {seg.usage_count}x
                </p>
              </div>
              <button
                type="button"
                aria-label={`Delete TM segment ${seg.source_text}`}
                onClick={() => void apiClient.deleteTmSegment(project.id, seg.id).then(onRefresh)}
                className="text-slate-400 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </section>

      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2">
          <BookOpen className="h-4 w-4 text-emerald-600" />
          <h3 className="text-sm font-semibold text-slate-900">
            Controlled Glossary & Do-Not-Translate Rules
          </h3>
        </div>

        <form onSubmit={handleAddGlossary} className="space-y-2">
          <div className="grid grid-cols-2 gap-2">
            <input
              aria-label="Glossary Source Term"
              value={sourceTerm}
              onChange={(e) => setSourceTerm(e.target.value)}
              placeholder="Source term (e.g. Workspace)"
              required
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              aria-label="Glossary Target Locale"
              value={dnt ? '*' : termLocale}
              disabled={dnt}
              onChange={(e) => setTermLocale(e.target.value)}
              placeholder="Target locale (e.g. es-MX)"
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs disabled:bg-slate-50"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <input
              aria-label="Glossary Target Term"
              value={dnt ? sourceTerm : targetTerm}
              disabled={dnt}
              onChange={(e) => setTargetTerm(e.target.value)}
              placeholder="Approved translation"
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs disabled:bg-slate-50"
            />
            <input
              aria-label="Forbidden Variants"
              value={forbiddenRaw}
              onChange={(e) => setForbiddenRaw(e.target.value)}
              placeholder="Forbidden variants (comma separated)"
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
          <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700">
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={dnt} onChange={(e) => setDnt(e.target.checked)} />
              Do Not Translate (DNT)
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={caseSensitive}
                onChange={(e) => setCaseSensitive(e.target.checked)}
              />
              Case Sensitive
            </label>
          </div>
          <input
            aria-label="Glossary Notes"
            value={termNotes}
            onChange={(e) => setTermNotes(e.target.value)}
            placeholder="Usage notes for linguists (optional)"
            className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
          />
          <button
            type="submit"
            className="rounded-md bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
          >
            Add Term Rule
          </button>
        </form>

        <div className="max-h-96 space-y-2 overflow-y-auto border-t border-slate-100 pt-3">
          {glossaryTerms.map((term) => (
            <div
              key={term.id}
              className="flex items-start justify-between gap-2 rounded-lg border border-slate-100 p-2.5 text-xs"
            >
              <div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-semibold text-slate-900">{term.source_term}</span>
                  <span className="text-slate-400">→</span>
                  <span className="font-medium text-emerald-800">{term.target_term}</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                    {term.target_locale || '*'}
                  </span>
                  {term.do_not_translate && (
                    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                      DNT
                    </span>
                  )}
                </div>
                {term.forbidden_variants.length > 0 && (
                  <p className="mt-1 text-[11px] text-rose-700">
                    Forbidden: {term.forbidden_variants.join(', ')}
                  </p>
                )}
                {term.notes && <p className="mt-0.5 text-[11px] text-slate-500">{term.notes}</p>}
              </div>
              <button
                type="button"
                aria-label={`Delete glossary term ${term.source_term}`}
                onClick={() =>
                  void apiClient.deleteGlossaryTerm(project.id, term.id).then(onRefresh)
                }
                className="text-slate-400 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, Check, FileText, Loader2, PanelRightClose, Search, Upload, X } from 'lucide-react';
import { FORMAT_META, getDocumentType } from '../../lib/documents';
import { cn } from '../../lib/utils';
import { Paper } from '../../types';

interface MentorContextPanelProps {
  papers: Paper[];
  libraryLoading: boolean;
  selected: Set<string>;
  onTogglePaper: (id: string) => void;
  onClearSelection: () => void;
  onSelectVisible: (ids: string[]) => void;
  onCollapse?: () => void;
  onCloseMobile?: () => void;
  isMobileOverlay?: boolean;
}

type FilterTab = 'all' | 'selected' | 'indexed';

export const MentorContextPanel: React.FC<MentorContextPanelProps> = ({
  papers,
  libraryLoading,
  selected,
  onTogglePaper,
  onClearSelection,
  onSelectVisible,
  onCollapse,
  onCloseMobile,
  isMobileOverlay = false,
}) => {
  const [query, setQuery] = useState('');
  const [tab, setTab] = useState<FilterTab>('all');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return papers.filter((p) => {
      if (tab === 'selected' && !selected.has(p.id)) return false;
      if (tab === 'indexed') {
        const st = (p.status || '').toLowerCase();
        if (!['indexed', 'extracted', 'summarized', 'summary generated'].some((k) => st.includes(k))) {
          return false;
        }
      }
      if (!q) return true;
      const haystack = `${p.title} ${(p.authors || []).join(' ')} ${p.year || ''} ${p.fileType || ''}`.toLowerCase();
      return haystack.includes(q);
    });
  }, [papers, selected, tab, query]);

  return (
    <aside
      aria-label="Research papers in context"
      className={cn(
        'flex h-full flex-col bg-white border-l border-[#E3E7ED]',
        isMobileOverlay ? 'w-full' : 'w-80 xl:w-[340px]',
      )}
    >
      {/* Header */}
      <div className="px-4 pt-3 pb-3 border-b border-[#E3E7ED] space-y-2.5 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <BookOpen className="w-4 h-4 text-[#35415A] shrink-0" aria-hidden="true" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#202735] truncate">
              Research Context
            </h2>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {onCollapse && (
              <button
                type="button"
                onClick={onCollapse}
                title="Collapse context panel"
                aria-label="Collapse research context panel"
                className="p-1.5 rounded-lg text-[#737D8C] hover:bg-[#F5F6F8] hover:text-[#202735] cursor-pointer transition-colors"
              >
                <PanelRightClose className="w-4 h-4" />
              </button>
            )}
            {onCloseMobile && (
              <button
                type="button"
                onClick={onCloseMobile}
                aria-label="Close context drawer"
                className="p-1.5 rounded-lg text-[#737D8C] hover:bg-[#F5F6F8] hover:text-[#202735] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        {/* Selection status + actions */}
        <div className="flex items-center justify-between gap-2 rounded-lg bg-[#F5F6F8] px-2.5 py-1.5 text-[11px]">
          <span className="font-medium text-[#202735]">
            {selected.size === 0
              ? `Auto-search (${papers.length} available)`
              : `${selected.size} paper${selected.size === 1 ? '' : 's'} selected`}
          </span>
          <div className="flex items-center gap-2">
            {filtered.length > 0 && (
              <button
                type="button"
                onClick={() => onSelectVisible(filtered.map((p) => p.id))}
                className="text-[#35415A] hover:text-[#202735] font-medium hover:underline cursor-pointer"
              >
                Select shown
              </button>
            )}
            {selected.size > 0 && (
              <button
                type="button"
                onClick={onClearSelection}
                className="text-[#737D8C] hover:text-[#B86D72] font-medium cursor-pointer"
              >
                Reset
              </button>
            )}
          </div>
        </div>

        {/* Search input */}
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-[#737D8C] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter by title, author, year…"
            aria-label="Filter papers in context"
            className="w-full rounded-lg border border-[#E3E7ED] bg-[#F5F6F8] pl-8 pr-2.5 py-1.5 text-xs text-[#202735] placeholder:text-[#737D8C] focus:bg-white focus:border-[#35415A] focus:outline-none"
          />
        </div>

        {/* Filter pills */}
        <div className="flex items-center gap-1">
          {([
            { id: 'all', label: `All (${papers.length})` },
            { id: 'selected', label: `Selected (${selected.size})` },
            { id: 'indexed', label: 'Indexed' },
          ] as { id: FilterTab; label: string }[]).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={cn(
                'px-2.5 py-1 rounded-md text-[11px] font-medium transition-colors cursor-pointer',
                tab === t.id
                  ? 'bg-[#202735] text-white'
                  : 'bg-[#F5F6F8] text-[#737D8C] hover:text-[#202735]',
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Scrollable vertical paper cards — handles 29+ papers comfortably */}
      <div className="flex-1 min-h-0 overflow-y-auto p-3 space-y-2">
        {libraryLoading ? (
          <div className="flex items-center justify-center gap-2 py-10 text-xs text-[#737D8C]">
            <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" />
            Loading your research library…
          </div>
        ) : papers.length === 0 ? (
          <div className="rounded-xl border border-[#E3E7ED] bg-[#F5F6F8] p-4 text-center space-y-2.5">
            <FileText className="w-5 h-5 text-[#737D8C] mx-auto" />
            <p className="text-xs text-[#737D8C] leading-relaxed">
              Upload research documents to ground answers with page citations.
            </p>
            <Link
              to="/upload"
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#B6D894] px-3 py-1.5 text-xs font-medium text-[#202735] hover:bg-[#A6CE7E]"
            >
              <Upload className="w-3.5 h-3.5" />
              Upload Documents
            </Link>
          </div>
        ) : filtered.length === 0 ? (
          <p className="py-8 text-center text-xs text-[#737D8C]">
            No papers match the current filter.
          </p>
        ) : (
          filtered.map((p) => {
            const isSelected = selected.has(p.id);
            const authorPreview =
              p.authors && p.authors.length > 0
                ? p.authors.slice(0, 2).join(', ') + (p.authors.length > 2 ? ' et al.' : '')
                : null;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => onTogglePaper(p.id)}
                aria-pressed={isSelected}
                className={cn(
                  'w-full text-left rounded-xl border p-2.5 transition-all cursor-pointer flex items-start gap-2.5',
                  isSelected
                    ? 'bg-[#EFFCE1]/75 border-[#B6D894] shadow-soft'
                    : 'bg-white border-[#E3E7ED] hover:border-[#35415A]/45 hover:bg-[#F5F6F8]/60',
                )}
              >
                <span
                  className={cn(
                    'mt-0.5 w-4 h-4 rounded flex items-center justify-center shrink-0 border transition-colors',
                    isSelected
                      ? 'bg-[#202735] border-[#202735] text-[#B6D894]'
                      : 'bg-white border-[#CBD2DC] text-transparent',
                  )}
                  aria-hidden="true"
                >
                  <Check className="w-3 h-3 stroke-[2.5]" />
                </span>
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="text-xs font-medium text-[#202735] leading-snug line-clamp-2 break-words">
                    {p.title}
                  </p>
                  <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-[#737D8C]">
                    <span className="px-1.5 py-0.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] font-mono text-[#35415A]">
                      {FORMAT_META[getDocumentType(p)]?.label ?? getDocumentType(p).toUpperCase()}
                    </span>
                    {p.year && <span className="font-mono">{p.year}</span>}
                    {authorPreview && <span className="truncate max-w-[140px]">{authorPreview}</span>}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>

      {/* Footer note */}
      <div className="px-4 py-2.5 border-t border-[#E3E7ED] bg-[#F5F6F8]/70 text-[11px] text-[#737D8C] shrink-0">
        {selected.size === 0
          ? 'No filter set — MiniLM searches your top matching library documents automatically.'
          : 'Responses retrieve passages exclusively from the selected documents.'}
      </div>
    </aside>
  );
};

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  BookOpen,
  CheckSquare,
  Download,
  FileSpreadsheet,
  FileText,
  GitCompare,
  Plus,
  Presentation,
  RefreshCw,
  Search,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-react';
import { Paper } from '../types';
import { api } from '../lib/api';
import { FORMAT_META, formatUnitCount, getDocumentType } from '../lib/documents';
import { triggerDownload } from '../lib/export';
import { useLibrary } from '../contexts/LibraryContext';
import { useToast } from '../context/ToastContext';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Modal } from '../components/common/Modal';
import { PaperCardSkeleton } from '../components/common/Skeleton';
import { PaperDetailsModal } from '../components/papers/PaperDetailsModal';
import { formatBytes, formatDate } from '../lib/utils';

type Tab = 'mine' | 'demo';
type SortOption = 'newest' | 'oldest' | 'title' | 'pages';
type StatusFilter =
  | 'all'
  | 'Uploaded'
  | 'Extracting'
  | 'Extracted'
  | 'Embedding generation'
  | 'Indexed'
  | 'Summary generated'
  | 'Failed';

const ErrorNotice: React.FC<{ message: string; onRetry: () => void }> = ({ message, onRetry }) => (
  <div role="alert" className="flex items-start justify-between gap-3 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4">
    <div className="flex items-start gap-2.5 text-sm text-[#9B3B42]">
      <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
      <div>
        <div className="font-semibold">Couldn’t load papers</div>
        <div className="text-xs mt-0.5 opacity-90">{message}</div>
      </div>
    </div>
    <Button variant="outline" size="sm" onClick={onRetry}>
      Retry
    </Button>
  </div>
);

export const PapersPage: React.FC = () => {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const library = useLibrary();

  const [tab, setTab] = useState<Tab>(searchParams.get('tab') === 'demo' ? 'demo' : 'mine');
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [formatFilter, setFormatFilter] = useState<string>('all');
  const [sortBy, setSortBy] = useState<SortOption>('newest');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  const [demoPapers, setDemoPapers] = useState<Paper[] | null>(null);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [demoLoading, setDemoLoading] = useState(false);

  const [activePaper, setActivePaper] = useState<Paper | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Paper | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const loadDemo = useCallback(async () => {
    setDemoLoading(true);
    setDemoError(null);
    try {
      setDemoPapers(await api.getDemoPapers());
    } catch (err) {
      setDemoError(err instanceof Error ? err.message : 'Could not load the Demo Library.');
    } finally {
      setDemoLoading(false);
    }
  }, []);

  useEffect(() => {
    if (tab === 'demo' && demoPapers === null && !demoLoading && !demoError) void loadDemo();
  }, [tab, demoPapers, demoLoading, demoError, loadDemo]);

  const paperParam = searchParams.get('paper');
  const pageParam = Number(searchParams.get('page') || '0');
  const [retryingId, setRetryingId] = useState<string | null>(null);

  useEffect(() => {
    if (!paperParam) return;
    const fromLibrary = library.papers.find((p) => p.id === paperParam);
    if (fromLibrary) {
      setActivePaper(fromLibrary);
      return;
    }
    if (library.status === 'loading') return;
    let cancelled = false;
    api
      .getPaperById(paperParam)
      .then((p) => {
        if (cancelled) return;
        if (p) setActivePaper(p);
        else showToast('That paper could not be found in your library.', 'error');
      })
      .catch((err) => !cancelled && showToast(err instanceof Error ? err.message : 'Could not open the paper.', 'error'));
    return () => {
      cancelled = true;
    };
  }, [paperParam, library.papers, library.status, showToast]);

  const switchTab = (next: Tab) => {
    setTab(next);
    setQuery('');
    setSelectedIds([]);
    setSearchParams(next === 'demo' ? { tab: 'demo' } : {});
  };

  const closeDetails = () => {
    setActivePaper(null);
    if (paperParam || pageParam) {
      const next = new URLSearchParams(searchParams);
      next.delete('paper');
      next.delete('page');
      setSearchParams(next, { replace: true });
    }
  };

  const handleRetryProcessing = async (paper: Paper) => {
    setRetryingId(paper.id);
    try {
      await api.retryPaperProcessing(paper.id);
      showToast(`Retrying processing for "${paper.title}"`, 'info');
      await library.refresh();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Retry failed', 'error');
    } finally {
      setRetryingId(null);
    }
  };

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    setIsDeleting(true);
    try {
      await api.deletePaper(pendingDelete.id);
      setSelectedIds((prev) => prev.filter((id) => id !== pendingDelete.id));
      showToast('Paper deleted', 'success');
      setPendingDelete(null);
      await library.refresh();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not delete the paper.', 'error');
    } finally {
      setIsDeleting(false);
    }
  };

  const matches = useCallback(
    (p: Paper) => {
      if (statusFilter !== 'all' && p.status !== statusFilter) return false;
      if (formatFilter !== 'all' && getDocumentType(p) !== formatFilter) return false;
      const q = query.trim().toLowerCase();
      if (!q) return true;
      return (
        p.title.toLowerCase().includes(q) ||
        (p.originalFilename ?? '').toLowerCase().includes(q) ||
        p.authors.some((a) => a.toLowerCase().includes(q)) ||
        (p.abstract ?? '').toLowerCase().includes(q)
      );
    },
    [query, statusFilter, formatFilter],
  );

  const myPapers = useMemo(() => {
    const filtered = library.papers.filter(matches);
    return filtered.sort((a, b) => {
      if (sortBy === 'title') return a.title.localeCompare(b.title);
      if (sortBy === 'pages') return (b.pageCount ?? 0) - (a.pageCount ?? 0);
      if (sortBy === 'oldest') return (a.uploadedAt ?? '').localeCompare(b.uploadedAt ?? '');
      return (b.uploadedAt ?? '').localeCompare(a.uploadedAt ?? '');
    });
  }, [library.papers, matches, sortBy]);

  const demoList = useMemo(() => (demoPapers ?? []).filter(matches), [demoPapers, matches]);

  const tabClass = (active: boolean) =>
    `flex items-center gap-2 px-4 py-2.5 text-sm border-b-2 -mb-px transition-colors cursor-pointer ${
      active
        ? 'border-[#202735] text-[#202735] font-semibold'
        : 'border-transparent text-[#737D8C] hover:text-[#202735]'
    }`;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
            My Research Papers
          </h1>
          <p className="text-sm text-[#737D8C] mt-1">
            Search, inspect documents across all formats, generate structured summaries, or select files for review and comparison.
          </p>
        </div>
        <Button variant="primary" size="md" leftIcon={<Plus className="w-4 h-4" />} onClick={() => navigate('/upload')}>
          Upload Documents
        </Button>
      </div>

      {/* Tabs */}
      <div role="tablist" aria-label="Library" className="flex items-center border-b border-[#E3E7ED]">
        <button role="tab" aria-selected={tab === 'mine'} className={tabClass(tab === 'mine')} onClick={() => switchTab('mine')}>
          My Research Papers
          {library.count !== null && <span className="text-xs font-mono text-[#737D8C]">{library.count}</span>}
        </button>
        <button role="tab" aria-selected={tab === 'demo'} className={tabClass(tab === 'demo')} onClick={() => switchTab('demo')}>
          Demo Library
          {demoPapers && <span className="text-xs font-mono text-[#737D8C]">{demoPapers.length}</span>}
        </button>
      </div>

      {tab === 'demo' && (
        <div className="rounded-xl border border-[#E7D4A6] bg-[#FBF4E4] p-3.5 text-xs text-[#7D5817]">
          Curated example papers for exploring PaperPilot. They are separate from your uploads and never counted in your library metrics.
        </div>
      )}

      {/* Search, Filter & Sort Controls */}
      {(tab === 'mine' ? library.count !== 0 : demoPapers !== null && demoPapers.length > 0) && (
        <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
          <div className="relative flex-1 max-w-md">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-[#737D8C]" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={tab === 'mine' ? 'Search by title, author, or filename…' : 'Search demo papers…'}
              aria-label="Search papers"
              className="w-full bg-white border border-[#E3E7ED] rounded-lg pl-9 pr-3 py-2 text-sm text-[#202735] placeholder-[#737D8C] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
            />
          </div>

          {tab === 'mine' && (
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
                aria-label="Filter by status"
                className="bg-white border border-[#E3E7ED] rounded-lg px-3 py-2 text-xs text-[#202735] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
              >
                <option value="all">All statuses</option>
                <option value="Uploaded">Uploaded</option>
                <option value="Extracting">Extracting</option>
                <option value="Extracted">Extracted</option>
                <option value="Embedding generation">Embedding generation</option>
                <option value="Indexed">Indexed</option>
                <option value="Summary generated">Summary generated</option>
                <option value="Failed">Failed</option>
              </select>

              <select
                value={formatFilter}
                onChange={(e) => setFormatFilter(e.target.value)}
                aria-label="Filter by format"
                className="bg-white border border-[#E3E7ED] rounded-lg px-3 py-2 text-xs text-[#202735] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
              >
                <option value="all">All formats</option>
                <option value="pdf">PDF</option>
                <option value="docx">DOCX</option>
                <option value="doc">DOC</option>
                <option value="txt">TXT</option>
                <option value="md">Markdown (.md)</option>
                <option value="pptx">PPTX</option>
                <option value="xlsx">XLSX</option>
                <option value="csv">CSV</option>
              </select>

              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as SortOption)}
                aria-label="Sort papers"
                className="bg-white border border-[#E3E7ED] rounded-lg px-3 py-2 text-xs text-[#202735] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
              >
                <option value="newest">Newest first</option>
                <option value="oldest">Oldest first</option>
                <option value="title">Title (A–Z)</option>
                <option value="pages">Most sections / pages</option>
              </select>
            </div>
          )}
        </div>
      )}

      {/* Multi-select action bar */}
      {selectedIds.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#B6D894] bg-[#EFFCE1] px-4 py-3 shadow-soft">
          <div className="text-xs font-medium text-[#202735]">
            <strong>{selectedIds.length}</strong> paper{selectedIds.length === 1 ? '' : 's'} selected
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              leftIcon={<BookOpen className="w-3.5 h-3.5" />}
              onClick={() => navigate(`/literature-review?papers=${encodeURIComponent(selectedIds.join(','))}`)}
            >
              Generate Literature Review
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={selectedIds.length < 2}
              leftIcon={<GitCompare className="w-3.5 h-3.5" />}
              onClick={() => navigate(`/literature-review?mode=comparative&papers=${encodeURIComponent(selectedIds.join(','))}`)}
            >
              Compare ({selectedIds.length})
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelectedIds([])}>
              Clear
            </Button>
          </div>
        </div>
      )}

      {/* Content */}
      {tab === 'mine' ? (
        library.status === 'loading' ? (
          <div className="grid grid-cols-1 gap-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <PaperCardSkeleton key={i} />
            ))}
          </div>
        ) : library.status === 'error' ? (
          <ErrorNotice message={library.error ?? 'Unknown error.'} onRetry={() => void library.refresh()} />
        ) : library.papers.length === 0 ? (
          <div className="text-center py-14 rounded-xl border border-[#E3E7ED] bg-white shadow-soft space-y-3">
            <div className="w-12 h-12 mx-auto rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] flex items-center justify-center text-[#35415A]">
              <FileText className="w-5 h-5" />
            </div>
            <h2 className="text-base font-semibold font-serif text-[#202735]">No research papers yet</h2>
            <p className="text-sm text-[#737D8C] max-w-sm mx-auto">
              Upload your first scientific PDF to start summarizing and synthesizing literature.
            </p>
            <Button variant="primary" size="md" leftIcon={<Plus className="w-4 h-4" />} onClick={() => navigate('/upload')}>
              Upload Research Papers
            </Button>
          </div>
        ) : myPapers.length === 0 ? (
          <p className="text-sm text-[#737D8C] py-10 text-center">No papers match the current search or filter.</p>
        ) : (
          <ul className="divide-y divide-[#E3E7ED] rounded-xl border border-[#E3E7ED] bg-white shadow-soft overflow-hidden">
            {myPapers.map((paper) => {
              const isSelected = selectedIds.includes(paper.id);
              return (
                <li
                  key={paper.id}
                  className={`flex flex-col sm:flex-row sm:items-center gap-3 px-4 py-3.5 transition-colors ${
                    isSelected ? 'bg-[#EFFCE1]/80' : 'hover:bg-[#F5F6F8]/80'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => toggleSelect(paper.id)}
                    aria-label={isSelected ? `Deselect ${paper.title}` : `Select ${paper.title}`}
                    className="text-[#737D8C] hover:text-[#202735] shrink-0 self-start sm:self-center mt-0.5 sm:mt-0 cursor-pointer"
                  >
                    {isSelected ? (
                      <CheckSquare className="w-4 h-4 text-[#202735]" />
                    ) : (
                      <Square className="w-4 h-4" />
                    )}
                  </button>

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 min-w-0">
                      {(() => {
                        const dt = getDocumentType(paper);
                        const meta = FORMAT_META[dt] || { label: dt.toUpperCase(), badgeVariant: 'neutral' as const };
                        const Icon = dt === 'xlsx' || dt === 'csv' ? FileSpreadsheet : dt === 'pptx' ? Presentation : FileText;
                        return (
                          <span className="inline-flex items-center gap-1 shrink-0 text-[10px] font-mono font-semibold uppercase px-1.5 py-0.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] text-[#35415A]">
                            <Icon className="w-3 h-3" />
                            {meta.label}
                          </span>
                        );
                      })()}
                      <button
                        type="button"
                        onClick={() => setActivePaper(paper)}
                        className="text-sm font-semibold text-[#202735] hover:text-[#35415A] text-left truncate max-w-full block cursor-pointer"
                        title={paper.title}
                      >
                        {paper.title}
                      </button>
                    </div>
                    <div className="mt-1 text-xs text-[#737D8C] flex flex-wrap items-center gap-x-2">
                      <span className="truncate max-w-[14rem]">{paper.originalFilename ?? 'Document'}</span>
                      <span aria-hidden="true">·</span>
                      <span>{paper.uploadedAt ? formatDate(paper.uploadedAt) : '—'}</span>
                      <span aria-hidden="true">·</span>
                      <span>{formatBytes(paper.sizeBytes)}</span>
                      {paper.pageCount ? (
                        <>
                          <span aria-hidden="true">·</span>
                          <span>{formatUnitCount(paper.pageCount, getDocumentType(paper), paper.unitLabel)}</span>
                        </>
                      ) : null}
                    </div>
                    {paper.status === 'Failed' && paper.processingError && (
                      <p className="mt-1 text-xs text-[#9B3B42]">{paper.processingError}</p>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <Badge
                      variant={
                        paper.status === 'Failed'
                          ? 'danger'
                          : paper.status === 'Summary generated' || paper.status === 'Indexed' || paper.status === 'Analyzed'
                            ? 'success'
                            : paper.status === 'Extracting' || paper.status === 'Embedding generation' || paper.status === 'Extracted'
                              ? 'lime'
                              : 'neutral'
                      }
                    >
                      {paper.status}
                    </Badge>
                    {paper.status === 'Failed' && (
                      <Button
                        variant="outline"
                        size="sm"
                        isLoading={retryingId === paper.id}
                        leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                        onClick={() => handleRetryProcessing(paper)}
                      >
                        Retry
                      </Button>
                    )}
                    <Button variant="outline" size="sm" onClick={() => setActivePaper(paper)}>
                      View
                    </Button>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const { blob, filename } = await api.downloadPaperFile(paper.id);
                          triggerDownload(blob, filename || paper.originalFilename || `${paper.id}.bin`);
                        } catch (err) {
                          showToast(err instanceof Error ? err.message : 'Download failed', 'error');
                        }
                      }}
                      aria-label={`Download ${paper.title}`}
                      title="Download original file"
                      className="p-1.5 rounded-lg text-[#737D8C] hover:text-[#202735] hover:bg-[#F5F6F8] transition-colors cursor-pointer"
                    >
                      <Download className="w-4 h-4" />
                    </button>
                    <Button
                      variant="secondary"
                      size="sm"
                      leftIcon={<Sparkles className="w-3.5 h-3.5 text-[#B6D894]" />}
                      onClick={() => navigate(`/summarizer?paper=${encodeURIComponent(paper.id)}`)}
                    >
                      Summarize
                    </Button>
                    <button
                      type="button"
                      onClick={() => setPendingDelete(paper)}
                      aria-label={`Delete ${paper.title}`}
                      className="p-1.5 rounded-lg text-[#737D8C] hover:text-[#B34852] hover:bg-[#FDF2F3] transition-colors cursor-pointer"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )
      ) : demoLoading || (demoPapers === null && !demoError) ? (
        <div className="grid grid-cols-1 gap-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <PaperCardSkeleton key={i} />
          ))}
        </div>
      ) : demoError ? (
        <ErrorNotice message={demoError} onRetry={() => void loadDemo()} />
      ) : demoList.length === 0 ? (
        <p className="text-sm text-[#737D8C] py-8 text-center">
          {query ? `No demo papers match “${query}”.` : 'The Demo Library is empty.'}
        </p>
      ) : (
        <ul className="divide-y divide-[#E3E7ED] rounded-xl border border-[#E3E7ED] bg-white shadow-soft overflow-hidden">
          {demoList.map((paper) => {
            const isSelected = selectedIds.includes(paper.id);
            return (
              <li
                key={paper.id}
                className={`flex flex-col sm:flex-row sm:items-center gap-3 px-4 py-3.5 transition-colors ${
                  isSelected ? 'bg-[#EFFCE1]/80' : 'hover:bg-[#F5F6F8]/80'
                }`}
              >
                <button
                  type="button"
                  onClick={() => toggleSelect(paper.id)}
                  aria-label={isSelected ? `Deselect ${paper.title}` : `Select ${paper.title}`}
                  className="text-[#737D8C] hover:text-[#202735] shrink-0 self-start sm:self-center cursor-pointer"
                >
                  {isSelected ? <CheckSquare className="w-4 h-4 text-[#202735]" /> : <Square className="w-4 h-4" />}
                </button>
                <div className="min-w-0 flex-1">
                  <button
                    type="button"
                    onClick={() => setActivePaper(paper)}
                    className="text-sm font-semibold text-[#202735] hover:text-[#35415A] text-left block max-w-full cursor-pointer"
                  >
                    {paper.title}
                  </button>
                  <div className="mt-0.5 text-xs text-[#737D8C]">
                    {paper.authors.length > 2 ? `${paper.authors[0]} et al.` : paper.authors.join(', ')} · {paper.year} · {paper.venue}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <Badge variant="warning">Demo</Badge>
                  <Button variant="outline" size="sm" onClick={() => setActivePaper(paper)}>
                    View
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <PaperDetailsModal
        paper={activePaper}
        isOpen={!!activePaper}
        onClose={closeDetails}
        onUpdated={() => void library.refresh()}
        initialShowPdf={pageParam > 0}
        initialPage={pageParam > 0 ? pageParam : 1}
      />

      <Modal
        isOpen={!!pendingDelete}
        onClose={() => !isDeleting && setPendingDelete(null)}
        title="Delete this paper?"
        subtitle={pendingDelete?.originalFilename ?? pendingDelete?.title}
        maxWidth="sm"
      >
        <div className="space-y-4">
          <p className="text-sm text-[#737D8C]">
            This permanently deletes the paper, its stored PDF, and any generated summary from your library.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" disabled={isDeleting} onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button variant="danger" size="sm" isLoading={isDeleting} onClick={confirmDelete}>
              Delete paper
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
};

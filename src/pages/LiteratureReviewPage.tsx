import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Edit3,
  ExternalLink,
  FileText,
  GitCompare,
  History,
  Lightbulb,
  ListOrdered,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Sparkles,
  Upload,
  XCircle,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { ComparativeAnalysisWorkspace } from '../components/studio/ComparativeAnalysisWorkspace';
import { ResearchGapsWorkspace } from '../components/studio/ResearchGapsWorkspace';
import { StudioHistoryPanel } from '../components/studio/StudioHistoryPanel';
import { useLibrary } from '../contexts/LibraryContext';
import { useToast } from '../context/ToastContext';
import { useStudioJobPolling } from '../hooks/useStudioJobPolling';
import { api, clearApiCache } from '../lib/api';
import { SUPPORTED_ACCEPT, formatUnitCount, getDocumentType } from '../lib/documents';
import { downloadDocx, downloadMarkdown, downloadPdf, downloadPlainText } from '../lib/export';
import { Paper, ReviewJob, ReviewSection } from '../types';

type StudioMode = 'general' | 'comparative' | 'gaps' | 'history';

const JOB_STATUS_LABEL: Record<ReviewJob['status'], string> = {
  queued: 'Queued',
  running: 'Processing',
  processing: 'Processing',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

const EXPECTED_SECTIONS_BLUEPRINT = [
  '1. Introduction and Research Background',
  '2. Overview of Existing Research',
  '3. Theoretical Foundations',
  '4. Methodologies and Approaches',
  '5. Algorithms and Models',
  '6. Datasets and Experimental Settings',
  '7. Comparative Analysis',
  '8. Key Findings',
  '9. Contradictions and Research Disagreements',
  '10. Limitations of Existing Studies',
  '11. Identified Research Gaps',
  '12. Future Research Directions',
  '13. Conclusion',
  '14. References & Bibliography',
];

function renderFormattedParagraphs(content: string): React.ReactNode {
  const paragraphs = content.split(/\n{2,}/).filter((p) => p.trim().length > 0);
  return paragraphs.map((para, pIdx) => {
    const parts = para.split(/(\[\d+(?:\s*,\s*\d+)*\])/g);
    return (
      <p key={pIdx} className="text-[15px] text-[#202735] leading-[1.72] mb-3.5 last:mb-0">
        {parts.map((part, idx) =>
          /^\[\d+(?:\s*,\s*\d+)*\]$/.test(part) ? (
            <span
              key={idx}
              className="inline-flex items-center px-1.5 py-0.2 mx-0.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] font-mono text-[11.5px] font-semibold text-[#35415A] align-baseline"
            >
              {part}
            </span>
          ) : (
            <React.Fragment key={idx}>{part}</React.Fragment>
          ),
        )}
      </p>
    );
  });
}

export const LiteratureReviewPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { papers, refresh } = useLibrary();
  const { showToast } = useToast();

  const rawMode = searchParams.get('mode');
  const mode: StudioMode =
    rawMode === 'comparative'
      ? 'comparative'
      : rawMode === 'gaps'
        ? 'gaps'
        : rawMode === 'history'
          ? 'history'
          : 'general';
  const [visitedTabs, setVisitedTabs] = useState<StudioMode[]>(() => [mode]);
  const mountedTabs = new Set<StudioMode>([...visitedTabs, mode]);

  const [selectedComparisonJobId, setSelectedComparisonJobId] = useState<string | null>(null);
  const [selectedGapReportId, setSelectedGapReportId] = useState<string | null>(null);
  const [historyRefresh, setHistoryRefresh] = useState(0);

  const preselected = (searchParams.get('papers') || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);

  const [selectedIds, setSelectedIds] = useState<string[]>(preselected);
  const [paperFilter, setPaperFilter] = useState('');
  const [includeDemo, setIncludeDemo] = useState(false);
  const [demoPapers, setDemoPapers] = useState<Paper[]>([]);
  const [topic, setTopic] = useState('');
  const [instructions, setInstructions] = useState('');
  const [uploadingInline, setUploadingInline] = useState(false);

  const [job, setJob] = useState<ReviewJob | null>(null);
  const [history, setHistory] = useState<ReviewJob[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [editedTitle, setEditedTitle] = useState('');
  const [editedSections, setEditedSections] = useState<ReviewSection[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [savingEdits, setSavingEdits] = useState(false);
  const [exportingDocx, setExportingDocx] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api
      .listReviewJobs()
      .then((rows) => {
        setHistory(rows);
        setJob((current) => {
          if (current) return current;
          return rows.find((r) => r.status === 'queued' || r.status === 'processing' || r.status === 'running') || null;
        });
      })
      .catch(() => setHistory([]));
  }, []);

  useEffect(() => {
    if (includeDemo && demoPapers.length === 0) {
      api.getDemoPapers().then(setDemoPapers).catch(() => setDemoPapers([]));
    }
  }, [includeDemo, demoPapers.length]);

  useEffect(() => {
    if (job?.status === 'completed' && job.result) {
      setEditedTitle(job.title || job.result.title || '');
      setEditedSections(job.result.sections);
    }
  }, [job?.id, job?.status, job?.result, job?.title]);

  const isJobActive = job?.status === 'queued' || job?.status === 'processing' || job?.status === 'running';

  const { elapsedSeconds, pollWarning, pollNow } = useStudioJobPolling<ReviewJob>({
    job,
    fetcher: (id) => api.getReviewJob(id),
    onUpdate: setJob,
    onTerminal: (updated) => {
      clearApiCache();
      setHistoryRefresh((n) => n + 1);
      api.listReviewJobs().then(setHistory).catch(() => undefined);
      if (updated.status === 'completed') showToast('Literature review generated', 'success');
      if (updated.status === 'failed') showToast(updated.error || 'Generation failed', 'error');
    },
    onConnectionLost: (msg) => showToast(msg, 'error'),
  });

  const switchMode = (next: StudioMode) => {
    setVisitedTabs((prev) => (prev.includes(next) ? prev : [...prev, next]));
    const nextParams = new URLSearchParams(searchParams);
    if (next === 'general') nextParams.delete('mode');
    else nextParams.set('mode', next);
    setSearchParams(nextParams, { replace: true });
  };

  const availablePapers = useMemo(
    () => (includeDemo ? [...papers, ...demoPapers] : papers),
    [includeDemo, papers, demoPapers],
  );

  const filteredPapers = useMemo(() => {
    const q = paperFilter.trim().toLowerCase();
    if (!q) return availablePapers;
    return availablePapers.filter(
      (p) =>
        p.title.toLowerCase().includes(q) ||
        (p.authors || []).some((a) => a.toLowerCase().includes(q)),
    );
  }, [availablePapers, paperFilter]);

  const togglePaper = (id: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= 12) {
        showToast('Maximum 12 papers per review job', 'warning');
        return prev;
      }
      return [...prev, id];
    });
  };

  const handleSelectAllFiltered = () => {
    const ids = filteredPapers.slice(0, 12).map((p) => p.id);
    setSelectedIds(ids);
  };

  const handleInlineUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = '';
    if (files.length === 0) return;
    setUploadingInline(true);
    try {
      const { papers: newPapers, items } = await api.uploadPapers(files, true);
      await refresh();
      const addedIds = [
        ...newPapers.map((p) => p.id),
        ...items.filter((i) => i.status === 'duplicate' && i.paperId).map((i) => i.paperId!),
      ];
      setSelectedIds((prev) => Array.from(new Set([...prev, ...addedIds])).slice(0, 12));
      showToast(`${newPapers.length} paper(s) added`, 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Inline upload failed', 'error');
    } finally {
      setUploadingInline(false);
    }
  };

  const handleGenerate = async () => {
    if (selectedIds.length === 0) {
      showToast('Select at least 1 paper', 'warning');
      return;
    }
    setSubmitting(true);
    try {
      const created = await api.startGeneralReview(selectedIds, topic.trim(), instructions.trim());
      setJob(created);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not start review generation', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelJob = async () => {
    if (!job) return;
    try {
      const updated = await api.cancelReviewJob(job.id);
      setJob(updated);
      setHistoryRefresh((n) => n + 1);
      api.listReviewJobs().then(setHistory).catch(() => undefined);
      showToast('Review job cancelled', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not cancel job', 'error');
    }
  };

  const handleRetryJob = async () => {
    if (!job) return;
    try {
      const updated = await api.retryReviewJob(job.id);
      setJob(updated);
      setHistoryRefresh((n) => n + 1);
      showToast('Retrying literature review job…', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not retry job', 'error');
    }
  };

  const handleSaveEdits = async () => {
    if (!job || !result) return;
    setSavingEdits(true);
    try {
      const updated = await api.updateReviewReport(job.id, {
        title: editedTitle.trim() || result.title,
        sections: editedSections,
      });
      setJob(updated);
      setEditingId(null);
      setHistoryRefresh((n) => n + 1);
      api.listReviewJobs().then(setHistory).catch(() => undefined);
      showToast('Report edits saved', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not save report edits', 'error');
    } finally {
      setSavingEdits(false);
    }
  };

  const handleOpenHistoryReview = async (jobId: string) => {
    try {
      const loaded = await api.getReviewJob(jobId);
      setJob(loaded);
      switchMode('general');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not load review', 'error');
    }
  };

  const result = job?.status === 'completed' ? job.result : null;
  const activeTitle = editedTitle || result?.title || 'Literature Review';
  const activeSections = editedSections.length > 0 ? editedSections : result?.sections ?? [];
  const refsList = (result?.references ?? []).map((r) => r.text);

  const handleCopy = async () => {
    if (!result) return;
    const text =
      `${activeTitle}\n\n` +
      activeSections.map((s) => `${s.title}\n${s.content}`).join('\n\n') +
      `\n\n14. References\n${refsList.join('\n')}`;
    await navigator.clipboard.writeText(text);
    setCopied(true);
    showToast('Literature review copied', 'success');
    setTimeout(() => setCopied(false), 1800);
  };

  const buildRichExportPayload = (filename: string) => ({
    kind: 'general_review',
    title: activeTitle,
    subtitle: result?.isSinglePaper
      ? 'Single-Paper Analysis & Review Draft'
      : `Multi-Paper Literature Synthesis (${result?.paperCount ?? 0} papers)`,
    topic: result?.topic || topic.trim(),
    selectedPapers: (result?.references ?? []).map((r) => `${r.citationId} ${r.title}`),
    generatedAt: job?.completedAt ? new Date(job.completedAt).toLocaleString() : undefined,
    sections: activeSections.map((s) => ({ title: s.title, content: s.content })),
    references: refsList,
    filename,
  });

  const handleDocx = async () => {
    if (!result) return;
    setExportingDocx(true);
    try {
      await downloadDocx(buildRichExportPayload('PaperPilot_Literature_Review.docx'));
      showToast('DOCX downloaded', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'DOCX export failed', 'error');
    } finally {
      setExportingDocx(false);
    }
  };

  const handlePdf = async () => {
    if (!result) return;
    setExportingPdf(true);
    try {
      await downloadPdf(buildRichExportPayload('PaperPilot_Literature_Review.pdf'));
      showToast('PDF downloaded', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'PDF export failed', 'error');
    } finally {
      setExportingPdf(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Unified Studio Header & Aligned Tab Navigation */}
      <div className="flex flex-col xl:flex-row xl:items-end xl:justify-between gap-4 border-b border-[#E3E7ED] pb-5">
        <div className="space-y-1">
          <p className="text-[11px] font-mono uppercase tracking-[0.12em] text-[#35415A] font-semibold">
            Integrated Research Synthesis
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
            Literature Review Studio
          </h1>
          <p className="text-sm text-[#737D8C] max-w-2xl">
            Synthesize multi-paper literature reviews, compare experimental methodologies, and identify evidence-grounded research gaps.
          </p>
        </div>

        <nav
          role="tablist"
          aria-label="Literature Review Studio Tabs"
          className="inline-flex flex-wrap items-center gap-1 rounded-xl bg-[#F5F6F8] p-1 border border-[#E3E7ED] self-start xl:self-auto"
        >
          {(
            [
              { id: 'general', label: 'Generate Literature Review', icon: BookOpen },
              { id: 'comparative', label: 'Multi-Paper Comparison', icon: GitCompare },
              { id: 'gaps', label: 'Research Gaps', icon: Lightbulb },
              { id: 'history', label: 'Research History', icon: History },
            ] as const
          ).map((tab) => {
            const Icon = tab.icon;
            const active = mode === tab.id;
            return (
              <button
                key={tab.id}
                role="tab"
                type="button"
                aria-selected={active}
                onClick={() => switchMode(tab.id)}
                className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-medium transition-colors cursor-pointer whitespace-nowrap ${
                  active
                    ? 'bg-[#202735] text-white shadow-sm'
                    : 'text-[#737D8C] hover:text-[#202735] hover:bg-white/70'
                }`}
              >
                <Icon className={`w-3.5 h-3.5 ${active ? 'text-[#B6D894]' : 'text-[#35415A]'}`} />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>
      </div>

      {/* Tab Panels — keep mounted tabs alive across switches */}
      <div className={mode === 'comparative' ? 'block' : 'hidden'} role="tabpanel" aria-hidden={mode !== 'comparative'}>
        {mountedTabs.has('comparative') && <ComparativeAnalysisWorkspace externalJobId={selectedComparisonJobId} />}
      </div>

      <div className={mode === 'gaps' ? 'block' : 'hidden'} role="tabpanel" aria-hidden={mode !== 'gaps'}>
        {mountedTabs.has('gaps') && <ResearchGapsWorkspace onSwitchMode={switchMode} externalReportId={selectedGapReportId} />}
      </div>

      <div className={mode === 'history' ? 'block' : 'hidden'} role="tabpanel" aria-hidden={mode !== 'history'}>
        {mountedTabs.has('history') && (
          <StudioHistoryPanel
            refreshSignal={historyRefresh}
            onOpenReview={(id) => void handleOpenHistoryReview(id)}
            onOpenComparison={(id) => {
              setSelectedComparisonJobId(id);
              switchMode('comparative');
            }}
            onOpenGapReport={(id) => {
              setSelectedGapReportId(id);
              switchMode('gaps');
            }}
          />
        )}
      </div>

      {/* General Literature Review — Balanced 35% Left Configuration / 65% Right Academic Document */}
      <div className={mode === 'general' ? 'block' : 'hidden'} role="tabpanel" aria-hidden={mode !== 'general'}>
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(300px,35%)_minmax(0,1fr)] gap-6 items-start">
          {/* Left Configuration Panel (~35%) */}
          <Card className="p-5 sm:p-6 space-y-5 lg:sticky lg:top-5">
            <div className="flex items-start justify-between gap-3 border-b border-[#E3E7ED] pb-4">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-semibold text-[#202735]">Configure Synthesis</h2>
                  <Badge variant={selectedIds.length > 0 ? 'lime' : 'neutral'} size="sm">
                    {selectedIds.length}/12 selected
                  </Badge>
                </div>
                <p className="text-xs text-[#737D8C] mt-0.5">
                  Choose uploaded documents to synthesize.
                </p>
              </div>
              <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[#F5F6F8] hover:bg-[#E3E7ED]/70 border border-[#E3E7ED] text-xs font-medium text-[#202735] cursor-pointer shrink-0 transition-colors">
                <Upload className="w-3.5 h-3.5 text-[#35415A]" />
                <span>{uploadingInline ? 'Adding…' : 'Add Documents'}</span>
                <input type="file" multiple accept={SUPPORTED_ACCEPT} className="hidden" onChange={handleInlineUpload} disabled={uploadingInline} />
              </label>
            </div>

            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2 text-xs">
                <label className="inline-flex items-center gap-2 text-[#737D8C] cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={includeDemo}
                    onChange={(e) => setIncludeDemo(e.target.checked)}
                    className="rounded border-[#CBD2DC] text-[#35415A] focus:ring-[#B6D894]"
                  />
                  <span>Include Demo Library</span>
                </label>
                {availablePapers.length > 0 && (
                  <div className="flex items-center gap-2 font-medium">
                    <button
                      type="button"
                      onClick={handleSelectAllFiltered}
                      className="text-[#35415A] hover:text-[#202735] hover:underline cursor-pointer"
                    >
                      Select up to 12
                    </button>
                    {selectedIds.length > 0 && (
                      <>
                        <span className="text-[#CBD2DC]">·</span>
                        <button
                          type="button"
                          onClick={() => setSelectedIds([])}
                          className="text-[#737D8C] hover:text-[#202735] hover:underline cursor-pointer"
                        >
                          Clear
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>

              {availablePapers.length > 4 && (
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-[#737D8C] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    type="text"
                    value={paperFilter}
                    onChange={(e) => setPaperFilter(e.target.value)}
                    placeholder="Filter library by title or author…"
                    className="w-full rounded-lg border border-[#E3E7ED] bg-[#F5F6F8]/80 pl-8 pr-3 py-1.5 text-xs text-[#202735] placeholder-[#737D8C] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                  />
                </div>
              )}

              {availablePapers.length === 0 ? (
                <div className="p-4 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] text-xs text-[#737D8C] space-y-2.5">
                  <p>No documents found in your library yet.</p>
                  <Button size="sm" variant="outline" onClick={() => navigate('/upload')}>
                    Upload Documents
                  </Button>
                </div>
              ) : filteredPapers.length === 0 ? (
                <p className="text-xs text-[#737D8C] py-3 text-center">No papers match “{paperFilter}”.</p>
              ) : (
                <div className="space-y-1.5 max-h-60 overflow-y-auto pr-1">
                  {filteredPapers.map((p) => {
                    const checked = selectedIds.includes(p.id);
                    const ftype = getDocumentType(p).toUpperCase();
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => togglePaper(p.id)}
                        className={`w-full text-left px-3 py-2.5 rounded-lg border text-xs transition-colors cursor-pointer flex items-start gap-2.5 ${
                          checked
                            ? 'bg-[#E0F8C7]/65 border-[#B6D894] text-[#202735]'
                            : 'bg-[#F5F6F8]/60 border-[#E3E7ED] hover:bg-[#F5F6F8] hover:border-[#CBD2DC] text-[#202735]'
                        }`}
                      >
                        <span
                          className={`mt-0.5 w-4 h-4 rounded flex items-center justify-center border shrink-0 ${
                            checked ? 'bg-[#202735] border-[#202735] text-[#B6D894]' : 'bg-white border-[#CBD2DC]'
                          }`}
                        >
                          {checked && <Check className="w-3 h-3" />}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className={`block truncate ${checked ? 'font-semibold' : 'font-medium'}`}>{p.title}</span>
                          <span className="flex items-center gap-2 text-[11px] text-[#737D8C] mt-0.5">
                            <span>{ftype}</span>
                            <span>·</span>
                            <span>{formatUnitCount(p.pageCount, p.fileType, p.unitLabel) || 'Ready'}</span>
                            {p.is_demo && <Badge variant="warning" size="sm">Demo</Badge>}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="space-y-2 pt-1 border-t border-[#E3E7ED]">
              <label htmlFor="rev-topic" className="block text-xs font-semibold text-[#202735]">
                Research Topic or Question
              </label>
              <input
                id="rev-topic"
                type="text"
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                placeholder="e.g., Retrieval architectures, embeddings, and reranking in RAG"
                className="w-full rounded-lg border border-[#E3E7ED] bg-[#F5F6F8]/70 px-3 py-2 text-xs text-[#202735] placeholder-[#737D8C] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
              />
            </div>

            <div className="space-y-2">
              <label htmlFor="rev-instructions" className="block text-xs font-semibold text-[#202735]">
                Synthesis Focus &amp; Instructions <span className="font-normal text-[#737D8C]">(optional)</span>
              </label>
              <textarea
                id="rev-instructions"
                rows={3}
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
                placeholder="e.g., Compare datasets, evaluation metrics, factual grounding gains, and unresolved limitations"
                className="w-full rounded-lg border border-[#E3E7ED] bg-[#F5F6F8]/70 px-3 py-2 text-xs text-[#202735] placeholder-[#737D8C] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
              />
            </div>

            <Button
              variant="primary"
              size="md"
              className="w-full font-semibold"
              isLoading={submitting || isJobActive}
              disabled={selectedIds.length === 0 || submitting || isJobActive}
              leftIcon={<Sparkles className="w-4 h-4" />}
              onClick={handleGenerate}
            >
              Generate Literature Review ({selectedIds.length})
            </Button>

            {history.length > 0 && (
              <div className="pt-3 border-t border-[#E3E7ED] space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-mono uppercase tracking-wider text-[#737D8C]">Recent Reviews</span>
                  <button
                    type="button"
                    onClick={() => switchMode('history')}
                    className="text-[11px] text-[#35415A] hover:underline cursor-pointer"
                  >
                    View all
                  </button>
                </div>
                <div className="space-y-1 max-h-40 overflow-y-auto">
                  {history.slice(0, 5).map((h) => (
                    <button
                      key={h.id}
                      type="button"
                      onClick={() => setJob(h)}
                      className={`w-full text-left px-2.5 py-2 rounded-lg text-xs border flex items-center justify-between gap-2 cursor-pointer transition-colors ${
                        job?.id === h.id
                          ? 'bg-[#E0F8C7]/45 border-[#B6D894]'
                          : 'bg-transparent border-transparent hover:bg-[#F5F6F8] hover:border-[#E3E7ED]'
                      }`}
                    >
                      <span className="truncate text-[#202735]">{h.title || h.topic || 'Literature Review'}</span>
                      <Badge variant={h.status === 'completed' ? 'success' : h.status === 'failed' ? 'danger' : 'neutral'} size="sm">
                        {JOB_STATUS_LABEL[h.status]}
                      </Badge>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </Card>

          {/* Right Academic Document Workspace (~65%) */}
          <div className="min-w-0 space-y-4">
            {job && isJobActive && (
              <Card className="p-6 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 text-sm font-semibold text-[#202735]">
                    <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" />
                    <span>{JOB_STATUS_LABEL[job.status]} · {job.stage || 'Synthesizing literature review…'}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-mono text-[#737D8C]">{elapsedSeconds}s elapsed</span>
                    <Button size="sm" variant="ghost" leftIcon={<RefreshCw className="w-3.5 h-3.5" />} onClick={pollNow}>
                      Refresh
                    </Button>
                    <Button size="sm" variant="secondary" leftIcon={<XCircle className="w-3.5 h-3.5" />} onClick={handleCancelJob}>
                      Cancel
                    </Button>
                  </div>
                </div>
                {job.progress > 0 && (
                  <div className="space-y-1.5">
                    <div className="w-full h-2 rounded-full bg-[#E3E7ED] overflow-hidden">
                      <div
                        className="h-full bg-[#35415A] transition-all duration-300"
                        style={{ width: `${Math.min(100, Math.max(4, job.progress))}%` }}
                      />
                    </div>
                    <div className="flex items-center justify-between text-[11px] font-mono text-[#737D8C]">
                      <span>{job.progress}% complete</span>
                      <span>Heartbeat: {new Date(job.updatedAt).toLocaleTimeString()}</span>
                    </div>
                  </div>
                )}
                {pollWarning && (
                  <p className="text-xs text-[#7D5817] bg-[#FBF4E4] border border-[#E7D4A6] rounded-lg px-3 py-2">
                    {pollWarning}
                  </p>
                )}
                <p className="text-xs text-[#737D8C]">
                  Persisted background job via Qwen2.5-0.5B-Instruct + PaperPilot LoRA &amp; MiniLM semantic retrieval.
                </p>
              </Card>
            )}

            {(job?.status === 'failed' || job?.status === 'cancelled') && (
              <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4 text-sm text-[#9B3B42]">
                <div className="flex items-start gap-2">
                  <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                  <span>{job.status === 'cancelled' ? 'Literature review generation was cancelled.' : job.error || 'Literature review generation failed.'}</span>
                </div>
                <Button size="sm" variant="secondary" leftIcon={<RotateCcw className="w-3.5 h-3.5" />} onClick={handleRetryJob}>
                  Retry Generation
                </Button>
              </div>
            )}

            {!result && (!job || (!isJobActive && job.status !== 'failed' && job.status !== 'cancelled')) && (
              <Card className="p-6 sm:p-8 space-y-6">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#E3E7ED] pb-5">
                  <div className="space-y-1.5">
                    <div className="inline-flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-[#35415A]">
                      <FileText className="w-3.5 h-3.5" />
                      <span>Academic Synthesis Workspace</span>
                    </div>
                    <h3 className="text-xl font-semibold font-serif text-[#202735]">
                      Structured Literature Review Document
                    </h3>
                    <p className="text-sm text-[#737D8C] max-w-xl">
                      Select 1–12 papers on the left and enter a research question. PaperPilot retrieves MiniLM-grounded passages, synthesizes methodologies and findings via Qwen2.5 + LoRA, verifies citations, and exports cleanly to A4 PDF, DOCX, or Markdown.
                    </p>
                  </div>
                </div>

                <div className="space-y-3">
                  <div className="flex items-center gap-2 text-xs font-semibold text-[#202735]">
                    <ListOrdered className="w-4 h-4 text-[#35415A]" />
                    <span>Generated Academic Report Structure</span>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {EXPECTED_SECTIONS_BLUEPRINT.map((secTitle) => (
                      <div
                        key={secTitle}
                        className="px-3 py-2 rounded-lg bg-[#F5F6F8]/80 border border-[#E3E7ED] text-xs text-[#35415A] font-medium"
                      >
                        {secTitle}
                      </div>
                    ))}
                  </div>
                </div>
              </Card>
            )}

            {result && (
              <div className="space-y-4">
                {/* Export & Actions Bar */}
                <div className="flex flex-wrap items-center justify-between gap-3 p-3.5 rounded-xl bg-white border border-[#E3E7ED] shadow-soft">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={result.isSinglePaper ? 'lime' : 'accent'}>
                      {result.isSinglePaper ? 'Single-Paper Review Draft' : `Multi-Paper Synthesis (${result.paperCount})`}
                    </Badge>
                    {result.verification.allCitationsValid && (
                      <Badge variant="success">
                        <CheckCircle2 className="w-3 h-3" /> Citations verified
                      </Badge>
                    )}
                    {result.telemetry?.stageTimingsMs?.totalMs && (
                      <span className="text-[11px] font-mono text-[#737D8C] px-2 py-0.5 rounded bg-[#F5F6F8] border border-[#E3E7ED]">
                        {(result.telemetry.stageTimingsMs.totalMs / 1000).toFixed(1)}s
                        {result.telemetry.tokenUsage?.inputTokens
                          ? ` · ${result.telemetry.tokenUsage.inputTokens}→${result.telemetry.tokenUsage.outputTokens} tok`
                          : ''}
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button size="sm" variant="outline" isLoading={savingEdits} onClick={handleSaveEdits} leftIcon={<Save className="w-3.5 h-3.5" />}>
                      Save Edits
                    </Button>
                    <Button size="sm" variant="ghost" onClick={handleCopy} leftIcon={copied ? <Check className="w-3.5 h-3.5 text-[#3E6B47]" /> : <Copy className="w-3.5 h-3.5" />}>
                      {copied ? 'Copied' : 'Copy'}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => downloadMarkdown(activeTitle, job?.modelVersion || '', activeSections, refsList, 'PaperPilot_Literature_Review.md')}
                    >
                      Markdown
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => downloadPlainText(activeTitle, job?.modelVersion || '', activeSections, refsList, 'PaperPilot_Literature_Review.txt')}
                    >
                      TXT
                    </Button>
                    <Button size="sm" variant="outline" isLoading={exportingDocx} onClick={handleDocx}>
                      DOCX
                    </Button>
                    <Button
                      size="sm"
                      variant="primary"
                      isLoading={exportingPdf}
                      leftIcon={<Download className="w-3.5 h-3.5" />}
                      onClick={handlePdf}
                    >
                      Export PDF
                    </Button>
                  </div>
                </div>

                {(Boolean(result.verification.ungroundedClaims?.length) || Boolean(result.verification.unverifiedNumbers?.length)) && (
                  <div className="rounded-xl border border-[#E7D4A6] bg-[#FBF4E4] p-4 text-xs text-[#7D5817] space-y-1.5">
                    <div className="flex items-center gap-2 font-semibold">
                      <AlertTriangle className="w-4 h-4 shrink-0" />
                      <span>Citation &amp; Evidence Quality Notices</span>
                    </div>
                    {result.verification.ungroundedClaims && result.verification.ungroundedClaims.length > 0 && (
                      <ul className="list-disc pl-5 space-y-0.5">
                        {result.verification.ungroundedClaims.slice(0, 4).map((claim, idx) => (
                          <li key={idx}>Sentence without explicit [N] marker: {claim}</li>
                        ))}
                      </ul>
                    )}
                    {result.verification.unverifiedNumbers && result.verification.unverifiedNumbers.length > 0 && (
                      <p>Numbers not matched verbatim in source abstracts/chunks: {result.verification.unverifiedNumbers.slice(0, 8).join(', ')}</p>
                    )}
                  </div>
                )}

                {/* Document Reader Card */}
                <Card className="p-6 sm:p-10 space-y-8 bg-white">
                  <header className="border-b-2 border-[#202735] pb-5 space-y-2">
                    <span className="text-[11px] font-mono uppercase tracking-[0.12em] text-[#35415A] font-semibold">
                      {result.isSinglePaper ? 'Single-Paper Analysis & Review Draft' : 'Structured Academic Literature Review'}
                    </span>
                    <input
                      type="text"
                      value={editedTitle || result.title}
                      onChange={(e) => setEditedTitle(e.target.value)}
                      aria-label="Report Title"
                      className="block w-full bg-transparent text-2xl sm:text-[26px] font-semibold font-serif text-[#202735] border-b border-transparent focus:border-[#B6D894] focus:outline-none leading-snug"
                    />
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[#737D8C]">
                      <span>{result.paperCount} supplied source{result.paperCount === 1 ? '' : 's'}</span>
                      <span>·</span>
                      <span>{job?.modelVersion}</span>
                      {job?.completedAt && (
                        <>
                          <span>·</span>
                          <span>Completed {new Date(job.completedAt).toLocaleString()}</span>
                        </>
                      )}
                    </div>
                  </header>

                  {/* Table of Contents / Section Jump Strip */}
                  <nav aria-label="Document Table of Contents" className="rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] p-4 space-y-2">
                    <span className="text-[11px] font-mono uppercase tracking-wider text-[#35415A] font-semibold">
                      Contents
                    </span>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1">
                      {activeSections.map((sec) => (
                        <a
                          key={sec.id}
                          href={`#review-sec-${sec.id}`}
                          className="text-xs text-[#35415A] hover:text-[#202735] hover:underline truncate py-0.5"
                        >
                          {sec.title}
                        </a>
                      ))}
                      <a
                        href="#review-sec-references"
                        className="text-xs text-[#35415A] hover:text-[#202735] hover:underline truncate py-0.5"
                      >
                        14. References &amp; Bibliography
                      </a>
                    </div>
                  </nav>

                  {/* Body Sections */}
                  <article className="max-w-[74ch] space-y-7">
                    {activeSections.map((sec) => {
                      const isEditing = editingId === sec.id;
                      return (
                        <section key={sec.id} id={`review-sec-${sec.id}`} className="scroll-mt-6 space-y-2.5">
                          <div className="flex items-center justify-between gap-2 border-b border-[#E3E7ED] pb-1.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <h3 className="text-lg font-semibold font-serif text-[#202735]">{sec.title}</h3>
                              {sec.evidenceRole && (
                                <Badge variant={sec.evidenceRole === 'author_documented' ? 'success' : 'neutral'} size="sm">
                                  {sec.evidenceRole === 'author_documented' ? 'Author-Documented' : 'Model Synthesis'}
                                </Badge>
                              )}
                            </div>
                            <button
                              type="button"
                              onClick={() => setEditingId(isEditing ? null : sec.id)}
                              className="inline-flex items-center gap-1 text-[11px] text-[#737D8C] hover:text-[#202735] px-2 py-0.5 rounded hover:bg-[#F5F6F8] cursor-pointer"
                            >
                              <Edit3 className="w-3 h-3" />
                              <span>{isEditing ? 'Done' : 'Edit'}</span>
                            </button>
                          </div>
                          {isEditing ? (
                            <textarea
                              rows={6}
                              value={sec.content}
                              onChange={(e) =>
                                setEditedSections((prev) =>
                                  prev.map((s) => (s.id === sec.id ? { ...s, content: e.target.value } : s)),
                                )
                              }
                              className="w-full rounded-xl border border-[#B6D894] bg-[#F5F6F8] p-3 text-sm text-[#202735] leading-relaxed focus:outline-none"
                            />
                          ) : (
                            <div>{renderFormattedParagraphs(sec.content)}</div>
                          )}
                        </section>
                      );
                    })}
                  </article>

                  {/* Section 14 — References */}
                  <section id="review-sec-references" className="scroll-mt-6 pt-6 border-t border-[#E3E7ED] space-y-3">
                    <h3 className="text-lg font-semibold font-serif text-[#202735]">14. References &amp; Bibliography</h3>
                    <ol className="space-y-2 text-xs text-[#202735] font-mono">
                      {result.references.map((ref) => (
                        <li
                          key={ref.citationId}
                          className="p-3 rounded-lg bg-[#F5F6F8] border border-[#E3E7ED] flex items-center justify-between gap-3"
                        >
                          <span className="leading-relaxed">{ref.text}</span>
                          {ref.paperId && !ref.paperId.startsWith('demo-') && (
                            <Link
                              to={`/papers?paper=${encodeURIComponent(ref.paperId)}&page=1`}
                              className="shrink-0 inline-flex items-center gap-1 text-[11px] font-sans font-semibold text-[#35415A] hover:text-[#202735] hover:underline"
                            >
                              Open PDF <ExternalLink className="w-3 h-3" />
                            </Link>
                          )}
                        </li>
                      ))}
                    </ol>
                  </section>
                </Card>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

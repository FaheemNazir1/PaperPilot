import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  AlertTriangle,
  Award,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileSpreadsheet,
  GitCompare,
  Loader2,
  RefreshCw,
  RotateCcw,
  Upload,
  XCircle,
} from 'lucide-react';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';
import { Card } from '../common/Card';
import { useLibrary } from '../../contexts/LibraryContext';
import { useToast } from '../../context/ToastContext';
import { useStudioJobPolling } from '../../hooks/useStudioJobPolling';
import { api, clearApiCache } from '../../lib/api';
import { downloadDocx, downloadMarkdown, downloadPdf, downloadPlainText, triggerDownload } from '../../lib/export';
import { ComparisonJob, Paper } from '../../types';

const JOB_STATUS_LABEL: Record<ComparisonJob['status'], string> = {
  queued: 'Queued',
  running: 'Processing',
  processing: 'Processing',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

const CRITERIA_OPTIONS = [
  'Technical contribution',
  'Methodological novelty',
  'Experimental strength',
  'Performance',
  'Efficiency',
  'Practical impact',
  'Reproducibility',
  'Overall research contribution',
];

interface ComparativeAnalysisWorkspaceProps {
  externalJobId?: string | null;
}

export const ComparativeAnalysisWorkspace: React.FC<ComparativeAnalysisWorkspaceProps> = ({ externalJobId }) => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { papers, refresh } = useLibrary();
  const { showToast } = useToast();

  const [demoPapers, setDemoPapers] = useState<Paper[]>([]);
  const [includeDemo, setIncludeDemo] = useState(false);

  const preselected = (searchParams.get('papers') || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);

  const [selectedIds, setSelectedIds] = useState<string[]>(preselected);
  const [objective, setObjective] = useState('');
  const [criteria, setCriteria] = useState<string[]>(CRITERIA_OPTIONS.slice(0, 4));
  const [uploadingInline, setUploadingInline] = useState(false);

  const [job, setJob] = useState<ComparisonJob | null>(null);
  const [history, setHistory] = useState<ComparisonJob[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [exportingDocx, setExportingDocx] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api
      .listComparisonJobs()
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
    if (!externalJobId) return;
    api.getComparisonJob(externalJobId).then(setJob).catch(() => undefined);
  }, [externalJobId]);

  useEffect(() => {
    if (includeDemo && demoPapers.length === 0) {
      api.getDemoPapers().then(setDemoPapers).catch(() => setDemoPapers([]));
    }
  }, [includeDemo, demoPapers.length]);

  const isJobActive = job?.status === 'queued' || job?.status === 'processing' || job?.status === 'running';

  const { elapsedSeconds, pollWarning, pollNow } = useStudioJobPolling<ComparisonJob>({
    job,
    fetcher: (id) => api.getComparisonJob(id),
    onUpdate: setJob,
    onTerminal: (updated) => {
      clearApiCache();
      api.listComparisonJobs().then(setHistory).catch(() => undefined);
      if (updated.status === 'completed') showToast('Comparative analysis complete', 'success');
      if (updated.status === 'failed') showToast(updated.error || 'Comparison failed', 'error');
    },
    onConnectionLost: (msg) => showToast(msg, 'error'),
  });

  const handleCancelJob = async () => {
    if (!job) return;
    try {
      const updated = await api.cancelComparisonJob(job.id);
      setJob(updated);
      api.listComparisonJobs().then(setHistory).catch(() => undefined);
      showToast('Comparison job cancelled', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not cancel comparison', 'error');
    }
  };

  const handleRetryJob = async () => {
    if (!job) return;
    try {
      const updated = await api.retryComparisonJob(job.id);
      setJob(updated);
      showToast('Retrying comparative analysis…', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not retry comparison', 'error');
    }
  };

  const availablePapers = includeDemo ? [...papers, ...demoPapers] : papers;

  const togglePaper = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleCriterion = (c: string) => {
    setCriteria((prev) => (prev.includes(c) ? prev.filter((x) => x !== c) : [...prev, c]));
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
      setSelectedIds((prev) => Array.from(new Set([...prev, ...addedIds])));
      showToast(`${newPapers.length} paper(s) added`, 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Inline PDF upload failed', 'error');
    } finally {
      setUploadingInline(false);
    }
  };

  const handleGenerate = async () => {
    if (selectedIds.length < 2) {
      showToast('Select at least 2 papers to compare', 'warning');
      return;
    }
    if (!objective.trim()) {
      showToast('Enter a research objective for evidence-based ranking', 'warning');
      return;
    }
    setSubmitting(true);
    try {
      const created = await api.startComparison(selectedIds, objective.trim(), criteria);
      setJob(created);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not start comparative analysis', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRerunWithCriteria = async (chosenCriteria: string[]) => {
    const targetIds =
      selectedIds.length >= 2
        ? selectedIds
        : (job?.paperIds || result?.papers.map((p) => p.paperId) || []);
    const targetObjective = (objective.trim() || result?.objective || job?.objective || '').trim();
    if (targetIds.length < 2 || !targetObjective) {
      showToast('Select at least 2 papers and an objective', 'warning');
      return;
    }
    setCriteria(chosenCriteria);
    setSubmitting(true);
    try {
      const created = await api.startComparison(targetIds, targetObjective, chosenCriteria);
      setJob(created);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not re-run comparative analysis', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const result = job?.status === 'completed' ? job.result : null;

  const buildExportPayload = () => {
    if (!result) return null;
    const headers = ['Criteria', ...result.papers.map((p) => `[${p.refIndex}] ${p.title}`)];
    const rows = result.comparisonMatrix.map((row) => [
      row.label,
      ...result.papers.map((p) => row.values[p.paperId] || 'Not reported in the paper.'),
    ]);
    const comp = result.comparability;
    const bibLines = result.papers.map(
      (p) =>
        `[${p.refIndex}] ${p.title}\nAuthors: ${p.authorsDisplay || (p.authors?.length ? p.authors.join(', ') : 'Unavailable')} | Year: ${p.yearDisplay || p.year || 'Unavailable'} | Venue: ${p.venue || 'Unavailable'} | DOI/arXiv: ${p.doi && p.doi !== 'Unavailable' ? p.doi : p.arxivId || 'Unavailable'}${p.lifecycleStage ? ` | Scope: ${p.lifecycleStage}` : ''}`,
    );
    const rankingLines: string[] = [];
    if (result.ranking.metricComparabilityWarning) {
      rankingLines.push(result.ranking.metricComparabilityWarning);
    }
    if (result.ranking.scoringMethodology) {
      rankingLines.push(result.ranking.scoringMethodology);
    }
    if (result.ranking.clarificationRequired || !result.ranking.sufficientEvidence) {
      rankingLines.push(result.ranking.insufficientReason);
      if (result.ranking.clarificationPrompt) {
        rankingLines.push(result.ranking.clarificationPrompt);
      }
    } else {
      rankingLines.push(
        ...result.ranking.rankedPapers.map(
          (rp) =>
            `#${rp.rank} [${rp.refIndex}] ${rp.title} — Weighted Score: ${rp.overallScore}/100` +
            (rp.formulaSummary ? ` (${rp.formulaSummary})` : '') +
            `\n${rp.reasoning}`,
        ),
      );
    }
    const gaps = result.researchGapAnalysis;
    const gapBlocks: string[] = [
      '1. Author-Documented Limitations:',
      ...(gaps.authorReportedLimitations.length > 0
        ? gaps.authorReportedLimitations.map((l) => `- [${l.refIndex}] ${l.paperTitle}: ${l.limitation}`)
        : ['- None explicitly extracted from uploaded sections.']),
      '',
      '2. Explicit Future Work (Author-Stated):',
      ...((gaps.explicitFutureWork && gaps.explicitFutureWork.length > 0)
        ? gaps.explicitFutureWork.map((f) => `- [${f.refIndex}] ${f.paperTitle}: ${f.statement}`)
        : ['- None explicitly stated in source sections.']),
      '',
      '3. Cross-Paper Contrasts & Non-Comparable Scopes:',
      ...((gaps.crossPaperContradictions && gaps.crossPaperContradictions.length > 0)
        ? gaps.crossPaperContradictions.map((c) => `- ${c}`)
        : ['- No direct contradictions detected within shared tasks.']),
      '',
      '4. Model-Inferred Research Hypotheses (Not Proven Gaps):',
      ...(((gaps.inferredHypotheses || gaps.inferredLimitations).length > 0)
        ? (gaps.inferredHypotheses || gaps.inferredLimitations).map((g) => `- ${g.limitation} (${g.rationale})`)
        : ['- None inferred.']),
    ];

    const sections = [
      { title: 'Research Objective & Scope', content: result.objective },
      ...(bibLines.length > 0
        ? [{ title: 'Bibliographic Metadata Overview', content: bibLines.join('\n\n') }]
        : []),
      ...(comp
        ? [
            {
              title: 'Domain Comparability & Scope Boundaries',
              content: [
                `Shared Domain: ${comp.sharedDomain} (${comp.heterogeneityLevel})`,
                comp.heterogeneityWarning,
                comp.fairComparisonDimensions?.length
                  ? `Fairly Comparable Dimensions: ${comp.fairComparisonDimensions.join('; ')}`
                  : '',
                comp.nonComparableDimensions?.length
                  ? `Non-Comparable Dimensions: ${comp.nonComparableDimensions.join('; ')}`
                  : '',
                ...(comp.pairwiseNotes || []),
              ]
                .filter(Boolean)
                .join('\n\n'),
            },
          ]
        : []),
      ...(result.comparativeSynthesis
        ? [{ title: 'Cross-Paper Comparative Synthesis', content: result.comparativeSynthesis }]
        : []),
      {
        title: 'Criteria-Weighted Ranking & Methodology Distinctions',
        content: rankingLines.filter(Boolean).join('\n\n'),
      },
      {
        title: 'Comparative Research Gap Analysis',
        content: gapBlocks.join('\n'),
      },
    ];
    const refs = result.references.map((r) => r.text);
    return { headers, rows, sections, refs };
  };

  const handleExportCsv = () => {
    const p = buildExportPayload();
    if (!p) return;
    const escape = (v: string) => `"${String(v).replace(/"/g, '""')}"`;
    const csv = [p.headers.map(escape).join(','), ...p.rows.map((r) => r.map(escape).join(','))].join('\n');
    triggerDownload(new Blob([csv], { type: 'text/csv;charset=utf-8' }), 'paperpilot-comparison-matrix.csv');
    showToast('CSV matrix exported', 'success');
  };

  const handleCopy = async () => {
    const p = buildExportPayload();
    if (!p || !result) return;
    const text =
      `Comparative Research Analysis: ${result.objective}\n\n` +
      p.sections.map((s) => `${s.title}\n${s.content}`).join('\n\n') +
      `\n\nReferences\n${p.refs.join('\n')}`;
    await navigator.clipboard.writeText(text);
    setCopied(true);
    showToast('Comparison report copied', 'success');
    setTimeout(() => setCopied(false), 1800);
  };

  const handleDocx = async () => {
    const p = buildExportPayload();
    if (!p || !result) return;
    setExportingDocx(true);
    try {
      await downloadDocx({
        kind: 'comparative_analysis',
        title: 'Comparative Research Analysis',
        subtitle: `Objective: ${result.objective}`,
        sections: p.sections,
        table: { headers: p.headers, rows: p.rows },
        references: p.refs,
        filename: 'paperpilot-comparative-analysis.docx',
      });
      showToast('DOCX downloaded', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'DOCX export failed', 'error');
    } finally {
      setExportingDocx(false);
    }
  };

  const handlePdf = async () => {
    const p = buildExportPayload();
    if (!p || !result) return;
    setExportingPdf(true);
    try {
      await downloadPdf({
        kind: 'comparative_analysis',
        title: 'Comparative Research Analysis',
        subtitle: `Objective: ${result.objective}`,
        topic: result.objective,
        selectedPapers: result.papers.map((x) => `[${x.refIndex}] ${x.title}`),
        generatedAt: job?.completedAt ? new Date(job.completedAt).toLocaleString() : undefined,
        sections: p.sections,
        table: { headers: p.headers, rows: p.rows },
        references: p.refs,
        filename: 'PaperPilot_Comparative_Analysis.pdf',
      });
      showToast('PDF downloaded', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'PDF export failed', 'error');
    } finally {
      setExportingPdf(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(300px,35%)_minmax(0,1fr)] gap-6 items-start">
        {/* Left setup panel (~35%) */}
        <Card className="space-y-5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[#202735]">1. Select Papers (2–10)</h2>
              <p className="text-xs text-[#737D8C]">Each paper is analyzed independently across 14 dimensions.</p>
            </div>
            <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[#F5F6F8] hover:bg-[#E3E7ED]/60 border border-[#E3E7ED] text-xs font-medium text-[#202735] cursor-pointer">
              <Upload className="w-3.5 h-3.5 text-[#35415A]" />
              <span>{uploadingInline ? 'Uploading…' : 'Add PDFs'}</span>
              <input type="file" multiple accept=".pdf,application/pdf" className="hidden" onChange={handleInlineUpload} disabled={uploadingInline} />
            </label>
          </div>

          <label className="flex items-center gap-2 text-xs text-[#737D8C] cursor-pointer">
            <input
              type="checkbox"
              checked={includeDemo}
              onChange={(e) => setIncludeDemo(e.target.checked)}
              className="rounded border-[#CBD2DC] text-[#35415A] focus:ring-[#B6D894]"
            />
            <span>Include Demo Library papers</span>
          </label>

          {availablePapers.length === 0 ? (
            <div className="p-4 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] text-xs text-[#737D8C] space-y-2">
              <p>No papers in your library yet.</p>
              <Button size="sm" variant="outline" onClick={() => navigate('/upload')}>
                Upload PDFs
              </Button>
            </div>
          ) : (
            <div className="space-y-1.5 max-h-56 overflow-y-auto pr-1">
              {availablePapers.map((p) => {
                const checked = selectedIds.includes(p.id);
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => togglePaper(p.id)}
                    className={`w-full text-left p-2.5 rounded-xl border text-xs transition-all cursor-pointer ${
                      checked
                        ? 'bg-[#E0F8C7]/70 border-[#B6D894] text-[#202735] font-medium'
                        : 'bg-[#F5F6F8]/70 border-[#E3E7ED] hover:border-[#35415A]/40 text-[#202735]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate">{p.title}</span>
                      {p.is_demo && <Badge variant="warning" size="sm">Demo</Badge>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          <div className="space-y-2">
            <label htmlFor="comp-objective" className="block text-xs font-semibold text-[#202735]">
              2. Research Objective
            </label>
            <textarea
              id="comp-objective"
              rows={3}
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
              placeholder="e.g., Evaluate parameter-efficient fine-tuning methods for low-resource scientific summarization"
              className="w-full rounded-xl border border-[#E3E7ED] bg-[#F5F6F8]/70 px-3 py-2 text-xs text-[#202735] placeholder-[#737D8C] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
            />
          </div>

          <div className="space-y-2">
            <span className="block text-xs font-semibold text-[#202735]">3. Priority Criteria</span>
            <div className="flex flex-wrap gap-1.5">
              {CRITERIA_OPTIONS.map((c) => {
                const active = criteria.includes(c);
                return (
                  <button
                    key={c}
                    type="button"
                    onClick={() => toggleCriterion(c)}
                    className={`px-2.5 py-1 rounded-full text-[11px] border transition-colors cursor-pointer ${
                      active
                        ? 'bg-[#E0F8C7] border-[#B6D894] text-[#202735] font-medium'
                        : 'bg-white border-[#E3E7ED] text-[#737D8C] hover:text-[#202735]'
                    }`}
                  >
                    {c}
                  </button>
                );
              })}
            </div>
          </div>

          <Button
            variant="primary"
            size="md"
            className="w-full"
            isLoading={submitting || isJobActive}
            disabled={selectedIds.length < 2 || !objective.trim() || submitting || isJobActive}
            leftIcon={<GitCompare className="w-4 h-4" />}
            onClick={handleGenerate}
          >
            Generate Comparison ({selectedIds.length})
          </Button>

          {history.length > 0 && (
            <div className="pt-3 border-t border-[#E3E7ED] space-y-2">
              <span className="text-[11px] font-mono uppercase tracking-wider text-[#737D8C]">Recent Comparisons</span>
              <div className="space-y-1 max-h-36 overflow-y-auto">
                {history.slice(0, 5).map((h) => (
                  <button
                    key={h.id}
                    type="button"
                    onClick={() => setJob(h)}
                    className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs hover:bg-[#F5F6F8] border border-transparent hover:border-[#E3E7ED] flex items-center justify-between gap-2 cursor-pointer"
                  >
                    <span className="truncate text-[#202735]">{h.objective}</span>
                    <Badge variant={h.status === 'completed' ? 'success' : h.status === 'failed' ? 'danger' : 'neutral'} size="sm">
                      {JOB_STATUS_LABEL[h.status]}
                    </Badge>
                  </button>
                ))}
              </div>
            </div>
          )}
        </Card>

        {/* Right results panel (~65%) */}
        <div className="min-w-0 space-y-5">
          {job && isJobActive && (
            <Card className="p-6 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm font-medium text-[#202735]">
                <span className="flex items-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" />
                  <span>{JOB_STATUS_LABEL[job.status]} · {job.stage || 'Running comparative analysis…'}</span>
                </span>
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
                <div className="w-full h-1.5 rounded-full bg-[#E3E7ED] overflow-hidden">
                  <div
                    className="h-full bg-[#35415A] transition-all duration-300"
                    style={{ width: `${Math.min(100, Math.max(4, job.progress))}%` }}
                  />
                </div>
              )}
              {pollWarning && (
                <p className="text-xs text-[#7D5817] bg-[#FBF4E4] border border-[#E7D4A6] rounded-lg px-3 py-1.5">
                  {pollWarning}
                </p>
              )}
              <p className="text-xs text-[#737D8C]">
                Background job persisted in SQLite ({job.progress > 0 ? `${job.progress}% · ` : ''}last update {new Date(job.updatedAt).toLocaleTimeString()}). You may switch tabs or return via Research History.
              </p>
            </Card>
          )}

          {(job?.status === 'failed' || job?.status === 'cancelled') && (
            <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4 text-sm text-[#9B3B42]">
              <div className="flex items-start gap-2">
                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                <span>{job.status === 'cancelled' ? 'Comparative analysis was cancelled.' : job.error || 'Comparative analysis failed.'}</span>
              </div>
              <Button size="sm" variant="secondary" leftIcon={<RotateCcw className="w-3.5 h-3.5" />} onClick={handleRetryJob}>
                Retry
              </Button>
            </div>
          )}

          {!result && (!job || (!isJobActive && job.status !== 'failed' && job.status !== 'cancelled')) && (
            <Card className="py-16 text-center space-y-3">
              <GitCompare className="w-7 h-7 text-[#35415A] mx-auto" />
              <h3 className="text-base font-semibold font-serif text-[#202735]">Comparative Research Analysis</h3>
              <p className="text-sm text-[#737D8C] max-w-md mx-auto">
                Select 2 or more papers, state your research objective, and PaperPilot will build a 14-dimension comparison matrix, transparent ranking, and evidence-backed gap analysis.
              </p>
            </Card>
          )}

          {result && (
            <div className="space-y-6">
              {/* Export Toolbar */}
              <div className="no-print flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-white border border-[#E3E7ED] shadow-soft">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="accent">{result.papers.length} papers compared</Badge>
                  <span className="text-xs font-mono text-[#737D8C]">{job?.modelVersion}</span>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button size="sm" variant="ghost" onClick={handleCopy} leftIcon={copied ? <Check className="w-3.5 h-3.5 text-[#3E6B47]" /> : <Copy className="w-3.5 h-3.5" />}>
                    {copied ? 'Copied' : 'Copy'}
                  </Button>
                  <Button size="sm" variant="outline" leftIcon={<FileSpreadsheet className="w-3.5 h-3.5" />} onClick={handleExportCsv}>
                    CSV
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    leftIcon={<Download className="w-3.5 h-3.5" />}
                    onClick={() => {
                      const p = buildExportPayload();
                      if (p) downloadMarkdown('Comparative Research Analysis', result.objective, p.sections, p.refs, 'paperpilot-comparison.md', { headers: p.headers, rows: p.rows });
                    }}
                  >
                    Markdown
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const p = buildExportPayload();
                      if (p) downloadPlainText('Comparative Research Analysis', result.objective, p.sections, p.refs, 'paperpilot-comparison.txt', { headers: p.headers, rows: p.rows });
                    }}
                  >
                    TXT
                  </Button>
                  <Button size="sm" variant="outline" isLoading={exportingDocx} onClick={handleDocx}>
                    DOCX
                  </Button>
                  <Button size="sm" variant="primary" isLoading={exportingPdf} leftIcon={<Download className="w-3.5 h-3.5" />} onClick={handlePdf}>
                    Export PDF
                  </Button>
                </div>
              </div>

              {/* Bibliographic Metadata & Comparability Scope */}
              <div className="grid grid-cols-1 gap-4">
                {result.comparability && (
                  <Card className="space-y-3 border border-[#E3E7ED]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold text-[#202735]">
                          Domain Comparability &amp; Lifecycle Scope
                        </h3>
                        <p className="text-xs text-[#737D8C]">
                          Shared domain: <strong className="text-[#202735]">{result.comparability.sharedDomain}</strong>
                        </p>
                      </div>
                      <Badge
                        variant={result.comparability.heterogeneityLevel === 'homogeneous' ? 'success' : 'warning'}
                        size="sm"
                      >
                        {result.comparability.heterogeneityLevel.replace('_', ' ')}
                      </Badge>
                    </div>
                    {result.comparability.heterogeneityWarning && (
                      <div className="p-3 rounded-xl bg-[#FBF4E4] border border-[#E7D4A6] text-xs text-[#7D5817] flex items-start gap-2">
                        <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                        <p>{result.comparability.heterogeneityWarning}</p>
                      </div>
                    )}
                    {result.comparability.pairwiseNotes && result.comparability.pairwiseNotes.length > 0 && (
                      <ul className="space-y-1 text-xs text-[#35415A] list-disc pl-4">
                        {result.comparability.pairwiseNotes.map((note, idx) => (
                          <li key={idx}>{note}</li>
                        ))}
                      </ul>
                    )}
                  </Card>
                )}

                <Card className="p-0 overflow-hidden">
                  <div className="px-5 py-3 border-b border-[#E3E7ED] bg-[#F5F6F8] flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-[#202735]">Bibliographic Metadata &amp; Scope</h3>
                    <span className="text-[11px] font-mono text-[#737D8C]">{result.papers.length} papers verified</span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-[#E3E7ED] bg-white text-[#737D8C]">
                          <th className="py-2.5 px-4 font-medium">Paper</th>
                          <th className="py-2.5 px-3 font-medium">Authors</th>
                          <th className="py-2.5 px-3 font-medium">Year</th>
                          <th className="py-2.5 px-3 font-medium">Venue / Identifier</th>
                          <th className="py-2.5 px-4 font-medium">Lifecycle Stage</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E7ED]">
                        {result.papers.map((p) => (
                          <tr key={p.paperId} className="align-top hover:bg-[#F5F6F8]/60">
                            <td className="py-2.5 px-4 font-medium text-[#202735] min-w-[200px]">
                              <span className="font-mono text-[#35415A] mr-1">[{p.refIndex}]</span>
                              {p.title}
                            </td>
                            <td className="py-2.5 px-3 text-[#35415A] min-w-[160px]">
                              {p.authorsDisplay || (p.authors?.length ? p.authors.join(', ') : 'Unavailable')}
                            </td>
                            <td className="py-2.5 px-3 font-mono text-[#202735] whitespace-nowrap">
                              {p.yearDisplay || (p.year ? String(p.year) : 'Unavailable')}
                            </td>
                            <td className="py-2.5 px-3 text-[#737D8C] min-w-[140px]">
                              <div>{p.venue || 'Unavailable'}</div>
                              {p.doi && p.doi !== 'Unavailable' && (
                                <div className="font-mono text-[10px] text-[#35415A]">{p.doi}</div>
                              )}
                            </td>
                            <td className="py-2.5 px-4 text-[#202735]">
                              {p.lifecycleStage || 'Research Study'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>

                {result.comparativeSynthesis && (
                  <Card className="space-y-2 border border-[#E3E7ED]">
                    <h3 className="text-sm font-semibold text-[#202735]">Cross-Paper Comparative Synthesis</h3>
                    <p className="text-xs text-[#35415A] leading-relaxed">{result.comparativeSynthesis}</p>
                  </Card>
                )}
              </div>

              {/* Dynamic Comparison Matrix */}
              <Card className="p-0 overflow-hidden">
                <div className="px-5 py-4 border-b border-[#E3E7ED] bg-[#202735] text-white">
                  <h3 className="text-base font-semibold font-serif text-white">Comparison Matrix (14 Dimensions)</h3>
                  <p className="text-xs text-[#CBD2DC] mt-0.5">Objective: {result.objective}</p>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-[#F5F6F8] border-b border-[#E3E7ED]">
                        <th className="py-3 px-4 font-semibold text-[#202735] w-44 sticky left-0 bg-[#F5F6F8] border-r border-[#E3E7ED]">
                          Criteria
                        </th>
                        {result.papers.map((p) => (
                          <th key={p.paperId} className="py-3 px-4 font-semibold text-[#202735] min-w-[220px]">
                            <span className="font-mono text-[#35415A] mr-1">[{p.refIndex}]</span>
                            {p.paperId.startsWith('demo-') ? (
                              p.title
                            ) : (
                              <Link to={`/papers?paper=${encodeURIComponent(p.paperId)}&page=1`} className="hover:underline inline-flex items-center gap-1">
                                <span>{p.title}</span>
                                <ExternalLink className="w-3 h-3 text-[#737D8C] shrink-0" />
                              </Link>
                            )}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E7ED]">
                      {result.comparisonMatrix.map((row) => (
                        <tr key={row.key} className="hover:bg-[#F5F6F8]/70 align-top">
                          <td className="py-3 px-4 font-semibold text-[#35415A] sticky left-0 bg-white border-r border-[#E3E7ED]">
                            {row.label}
                          </td>
                          {result.papers.map((p) => (
                            <td key={p.paperId} className="py-3 px-4 text-[#202735] leading-relaxed">
                              {row.values[p.paperId]}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>

              {/* Evidence-Based Ranking */}
              <Card className="space-y-4">
                <div className="flex items-center gap-2">
                  <Award className="w-4 h-4 text-[#35415A]" />
                  <h3 className="text-base font-semibold font-serif text-[#202735]">
                    Objective-Driven Evidence Ranking
                  </h3>
                </div>

                {result.ranking.metricComparabilityWarning && (
                  <div className="p-3.5 rounded-xl bg-[#FBF4E4] border border-[#E7D4A6] text-xs text-[#7D5817] flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                    <p>{result.ranking.metricComparabilityWarning}</p>
                  </div>
                )}

                {result.ranking.scoringMethodology && (
                  <p className="text-xs text-[#35415A] bg-[#F5F6F8] border border-[#E3E7ED] rounded-xl px-3.5 py-2.5">
                    {result.ranking.scoringMethodology}
                  </p>
                )}

                {result.ranking.clarificationRequired ? (
                  <div className="p-4 rounded-xl bg-[#EFFCE1]/60 border border-[#B6D894] space-y-3 text-xs">
                    <div className="font-semibold text-[#202735]">Clarification Required Before Ranking</div>
                    <p className="text-[#35415A] leading-relaxed">{result.ranking.insufficientReason}</p>
                    <p className="text-[#202735] font-medium">{result.ranking.clarificationPrompt}</p>
                    <div className="flex flex-wrap gap-1.5">
                      {(result.ranking.suggestedCriteria || CRITERIA_OPTIONS).map((crit) => {
                        const selected = criteria.includes(crit);
                        return (
                          <button
                            key={crit}
                            type="button"
                            onClick={() => toggleCriterion(crit)}
                            className={`px-2.5 py-1 rounded-full text-[11px] border transition-colors cursor-pointer ${
                              selected
                                ? 'bg-[#202735] border-[#202735] text-white font-medium'
                                : 'bg-white border-[#E3E7ED] text-[#202735] hover:border-[#35415A]'
                            }`}
                          >
                            {crit}
                          </button>
                        );
                      })}
                    </div>
                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      {criteria.length > 0 && (
                        <Button
                          size="sm"
                          variant="primary"
                          isLoading={submitting || isJobActive}
                          onClick={() => handleRerunWithCriteria(criteria)}
                        >
                          Rank with Selected Criteria ({criteria.length})
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="outline"
                        isLoading={submitting || isJobActive}
                        onClick={() => handleRerunWithCriteria(['Overall research contribution'])}
                      >
                        Apply &ldquo;Overall research contribution&rdquo; (25/20/20/15/10/10% weights)
                      </Button>
                    </div>
                  </div>
                ) : !result.ranking.sufficientEvidence ? (
                  <div className="p-4 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] text-xs text-[#737D8C]">
                    {result.ranking.insufficientReason}
                  </div>
                ) : (
                  <>
                    {/* Distinctions */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
                      {Object.entries(result.ranking.distinctions || {}).map(([k, v]) =>
                        v ? (
                          <div key={k} className="p-3 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED]">
                            <div className="text-[10px] font-mono uppercase tracking-wider text-[#35415A] font-semibold">
                              {k.replace(/([A-Z])/g, ' $1').trim()}
                            </div>
                            <div className="text-[#202735] font-medium mt-1">{v}</div>
                          </div>
                        ) : null,
                      )}
                    </div>

                    {/* Ranked list */}
                    <div className="space-y-3">
                      {result.ranking.rankedPapers.map((rp) => (
                        <div
                          key={rp.paperId}
                          className={`p-4 rounded-xl border space-y-2 ${
                            rp.rank === 1
                              ? 'border-[#B6D894] bg-[#EFFCE1]/40'
                              : 'border-[#E3E7ED] bg-white'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="text-sm font-semibold text-[#202735]">
                              <span
                                className={`inline-flex items-center justify-center w-6 h-6 rounded-full font-mono text-xs mr-2 ${
                                  rp.rank === 1
                                    ? 'bg-[#202735] text-[#B6D894]'
                                    : 'bg-[#E0F8C7] text-[#202735]'
                                }`}
                              >
                                #{rp.rank}
                              </span>
                              [{rp.refIndex}] {rp.title}
                            </div>
                            <div className="flex items-center gap-1.5">
                              {typeof rp.evidenceScore === 'number' && (
                                <Badge variant="neutral" size="sm">Evidence: {rp.evidenceScore}</Badge>
                              )}
                              <Badge variant={rp.rank === 1 ? 'lime' : 'accent'}>Weighted: {rp.overallScore}/100</Badge>
                            </div>
                          </div>
                          {rp.formulaSummary && (
                            <div className="text-[11px] font-mono text-[#35415A] bg-[#F5F6F8] px-2.5 py-1 rounded-lg">
                              Calculation: {rp.formulaSummary}
                            </div>
                          )}
                          <p className="text-xs text-[#737D8C] leading-relaxed">{rp.reasoning}</p>
                          {rp.breakdown && rp.breakdown.length > 0 ? (
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5 pt-1 text-[11px]">
                              {rp.breakdown.map((b, bi) => (
                                <div key={bi} className="p-2 rounded-lg bg-[#F5F6F8]/80 border border-[#E3E7ED]">
                                  <div className="flex items-center justify-between font-medium text-[#202735]">
                                    <span>{b.criterion} ({b.weightPct}%)</span>
                                    <span className="font-mono">{b.score}/100</span>
                                  </div>
                                  <div className="text-[10px] text-[#737D8C] mt-0.5">
                                    {b.assessmentType === 'qualitative_assessment' ? 'Qualitative assessment' : 'Evidence metric'} — {b.justification}
                                  </div>
                                </div>
                              ))}
                            </div>
                          ) : rp.criteriaScores && (
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {Object.entries(rp.criteriaScores).map(([ck, val]) => (
                                <Badge key={ck} variant="neutral" size="sm" className="font-mono">
                                  {ck.replace(/([A-Z])/g, ' $1').trim()}: {val}/10
                                </Badge>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </Card>

              {/* Research Gap Analysis (4-Part Evidence Separation) */}
              <Card className="space-y-4">
                <h3 className="text-base font-semibold font-serif text-[#202735]">
                  Comparative Research Gap Analysis
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                  <div className="p-4 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#202735]">1. Author-Documented Limitations</span>
                      <Badge variant="success" size="sm">
                        <CheckCircle2 className="w-3 h-3" /> Author-reported
                      </Badge>
                    </div>
                    {result.researchGapAnalysis.authorReportedLimitations.length === 0 ? (
                      <p className="text-[#737D8C]">Not explicitly reported in uploaded sections.</p>
                    ) : (
                      <ul className="space-y-2">
                        {result.researchGapAnalysis.authorReportedLimitations.map((item, idx) => (
                          <li key={idx} className="text-[#202735] leading-relaxed">
                            <strong className="font-mono text-[#35415A]">[{item.refIndex}]</strong> {item.limitation}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="p-4 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#202735]">2. Explicit Future Work</span>
                      <Badge variant="neutral" size="sm">Author-stated</Badge>
                    </div>
                    {(!result.researchGapAnalysis.explicitFutureWork || result.researchGapAnalysis.explicitFutureWork.length === 0) ? (
                      <p className="text-[#737D8C]">No explicit future work items isolated in source sections.</p>
                    ) : (
                      <ul className="space-y-2">
                        {result.researchGapAnalysis.explicitFutureWork.map((item, idx) => (
                          <li key={idx} className="text-[#202735] leading-relaxed">
                            <strong className="font-mono text-[#35415A]">[{item.refIndex}]</strong> {item.statement}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="p-4 rounded-xl bg-[#FBF4E4]/60 border border-[#E7D4A6] space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#202735]">3. Cross-Paper Contradictions &amp; Scope Limits</span>
                      <Badge variant="warning" size="sm">Cross-study</Badge>
                    </div>
                    {(!result.researchGapAnalysis.crossPaperContradictions || result.researchGapAnalysis.crossPaperContradictions.length === 0) ? (
                      <p className="text-[#737D8C]">No direct contradictions detected across shared evaluation tasks.</p>
                    ) : (
                      <ul className="space-y-2">
                        {result.researchGapAnalysis.crossPaperContradictions.map((c, idx) => (
                          <li key={idx} className="text-[#202735] leading-relaxed">{c}</li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="p-4 rounded-xl bg-[#EFFCE1]/70 border border-[#B6D894] space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#202735]">4. Hypothesis (Model-Inferred Opportunities)</span>
                      <Badge variant="lime" size="sm">Hypothesis (model-inferred)</Badge>
                    </div>
                    {(result.researchGapAnalysis.inferredHypotheses || result.researchGapAnalysis.inferredLimitations).length === 0 ? (
                      <p className="text-[#737D8C]">No model-inferred research hypotheses generated.</p>
                    ) : (
                      <ul className="space-y-2">
                        {(result.researchGapAnalysis.inferredHypotheses || result.researchGapAnalysis.inferredLimitations).map((item, idx) => (
                          <li key={idx} className="text-[#202735] leading-relaxed">
                            <span className="inline-block font-mono text-[10px] uppercase text-[#35415A] mr-1">
                              [Refs: {(item.affectedRefs || []).join(', ')}]
                            </span>
                            <strong>{item.limitation}</strong>
                            {item.rationale && <span className="block text-[#737D8C] mt-0.5">{item.rationale}</span>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>

                {result.researchGapAnalysis.futureDirections.length > 0 && (
                  <div className="p-4 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] text-xs space-y-1.5">
                    <div className="font-semibold text-[#202735]">Future Research Directions</div>
                    <ul className="list-disc pl-5 space-y-1 text-[#202735]">
                      {result.researchGapAnalysis.futureDirections.map((d, i) => (
                        <li key={i}>{d}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </Card>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

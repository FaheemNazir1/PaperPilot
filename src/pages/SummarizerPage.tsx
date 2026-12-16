import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  FileText,
  Loader2,
  Sparkles,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { EmptyState } from '../components/common/EmptyState';
import { useLibrary } from '../contexts/LibraryContext';
import { useToast } from '../context/ToastContext';
import { api } from '../lib/api';
import {
  formatSummaryCitationLocation,
  formatUnitCount,
  getDocumentType,
  getSummaryFieldLabel,
} from '../lib/documents';
import { downloadDocx, downloadMarkdown, downloadPdf, downloadPlainText } from '../lib/export';
import { StructuredPaperSummary } from '../types';

const SUMMARY_FIELDS: { key: keyof StructuredPaperSummary['structured']; label: string }[] = [
  { key: 'paperOverview', label: '1. Paper Overview' },
  { key: 'researchProblem', label: '2. Research Problem' },
  { key: 'researchObjectives', label: '3. Research Objectives' },
  { key: 'methodology', label: '4. Methodology' },
  { key: 'dataset', label: '5. Dataset' },
  { key: 'algorithmsAndTechnologies', label: '6. Algorithms & Technologies' },
  { key: 'experimentalSetup', label: '7. Experimental Setup' },
  { key: 'keyFindings', label: '8. Key Findings' },
  { key: 'results', label: '9. Results' },
  { key: 'limitations', label: '10. Limitations' },
  { key: 'conclusion', label: '11. Conclusion' },
  { key: 'futureScope', label: '12. Future Scope' },
];

export const SummarizerPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { papers, status: libStatus, refresh } = useLibrary();
  const { showToast } = useToast();

  const initialPaperId = searchParams.get('paper') || '';
  const [selectedId, setSelectedId] = useState<string>(initialPaperId);
  const [summary, setSummary] = useState<StructuredPaperSummary | null>(null);
  const [loadingExisting, setLoadingExisting] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [exportingDocx, setExportingDocx] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedId && papers.length > 0) {
      setSelectedId(papers[0].id);
    }
  }, [papers, selectedId]);

  useEffect(() => {
    if (!selectedId) {
      setSummary(null);
      return;
    }
    let cancelled = false;
    setLoadingExisting(true);
    setError(null);
    api
      .getStructuredSummary(selectedId)
      .then((res) => {
        if (!cancelled) setSummary(res);
      })
      .catch(() => {
        if (!cancelled) setSummary(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingExisting(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const activePaper = papers.find((p) => p.id === selectedId) || null;

  const handleSelectPaper = (id: string) => {
    setSelectedId(id);
    setSearchParams(id ? { paper: id } : {}, { replace: true });
  };

  const handleGenerate = async () => {
    if (!selectedId || generating) return;
    setGenerating(true);
    setError(null);
    try {
      const res = await api.generateStructuredSummary(selectedId);
      setSummary(res);
      showToast('Structured summary generated', 'success');
      await refresh();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Summary generation failed.';
      setError(msg);
      showToast(msg, 'error');
    } finally {
      setGenerating(false);
    }
  };

  const buildExportSections = () => {
    if (!summary) return [];
    return SUMMARY_FIELDS.map(({ key, label }) => {
      const entry = summary.structured[key];
      const cites =
        entry.citations.length > 0
          ? ` [Sources: ${entry.citations.map((c) => `${c.section}, p. ${c.page}`).join('; ')}]`
          : '';
      return { title: label, content: `${entry.content}${cites}` };
    });
  };

  const handleCopy = async () => {
    if (!summary || !activePaper) return;
    const secs = buildExportSections();
    const text = `${activePaper.title}\n\n` + secs.map((s) => `${s.title}\n${s.content}`).join('\n\n');
    await navigator.clipboard.writeText(text);
    setCopied(true);
    showToast('Summary copied to clipboard', 'success');
    setTimeout(() => setCopied(false), 1800);
  };

  const handleDocx = async () => {
    if (!summary || !activePaper) return;
    setExportingDocx(true);
    try {
      await downloadDocx({
        kind: 'summary',
        title: `Structured Summary: ${activePaper.title}`,
        subtitle: `${summary.model} · ${summary.pageCount} pages analyzed`,
        sections: buildExportSections(),
        references: [],
        filename: `${activePaper.title.slice(0, 40)}-summary.docx`,
      });
      showToast('DOCX downloaded', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'DOCX export failed', 'error');
    } finally {
      setExportingDocx(false);
    }
  };

  const handlePdf = async () => {
    if (!summary || !activePaper) return;
    setExportingPdf(true);
    try {
      await downloadPdf({
        kind: 'summary',
        title: `Structured Summary: ${activePaper.title}`,
        subtitle: `${summary.model} · ${summary.pageCount} pages analyzed`,
        selectedPapers: [activePaper.title],
        sections: buildExportSections(),
        references: [],
        filename: 'PaperPilot_Paper_Summary.pdf',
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
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4 border-b border-[#E3E7ED] pb-5">
        <div>
          <p className="text-xs font-mono uppercase tracking-wider text-[#35415A] font-medium mb-1">
            Hierarchical Full-Document Pipeline
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
            Paper Summarizer
          </h1>
          <p className="text-sm text-[#737D8C] mt-1">
            Reads every page of your uploaded PDF, detects sections, extracts 12 structured dimensions, and validates metrics and page citations.
          </p>
        </div>
      </div>

      {libStatus === 'loading' ? (
        <div className="flex items-center gap-2 text-sm text-[#737D8C] py-12 justify-center">
          <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" /> Loading your research library…
        </div>
      ) : papers.length === 0 ? (
        <EmptyState
          icon={FileText}
          title="No uploaded papers to summarize"
          description="Upload a scientific PDF first to generate a full-document 12-section structured summary."
          actionLabel="Upload Research Papers"
          onAction={() => navigate('/upload')}
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Paper selector */}
          <Card className="lg:col-span-4 space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-[#202735]">Select Paper</h2>
              <p className="text-xs text-[#737D8C] mt-0.5">Choose an uploaded PDF from your library.</p>
            </div>

            <div className="space-y-1.5 max-h-[26rem] overflow-y-auto pr-1">
              {papers.map((p) => {
                const active = p.id === selectedId;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => handleSelectPaper(p.id)}
                    className={`w-full text-left p-3 rounded-xl border transition-all cursor-pointer ${
                      active
                        ? 'bg-[#E0F8C7]/70 border-[#B6D894] text-[#202735]'
                        : 'bg-[#F5F6F8]/70 border-[#E3E7ED] hover:border-[#35415A]/40 text-[#202735]'
                    }`}
                  >
                    <div className="text-xs font-semibold truncate">{p.title}</div>
                    <div className="text-[11px] text-[#737D8C] mt-0.5 flex items-center justify-between gap-2">
                      <span>
                        {getDocumentType(p).toUpperCase()}
                        {p.pageCount ? ` · ${formatUnitCount(p.pageCount, getDocumentType(p), p.unitLabel)}` : ''}
                      </span>
                      <span>{p.status}</span>
                    </div>
                  </button>
                );
              })}
            </div>

            <Button
              variant="primary"
              size="md"
              className="w-full"
              isLoading={generating}
              disabled={!selectedId || generating}
              leftIcon={!generating ? <Sparkles className="w-4 h-4" /> : undefined}
              onClick={handleGenerate}
            >
              {generating ? 'Summarizing full document…' : summary ? 'Regenerate Summary' : 'Generate Structured Summary'}
            </Button>
          </Card>

          {/* Summary Report */}
          <div className="lg:col-span-8 space-y-4">
            {error && (
              <div role="alert" className="flex items-start gap-2 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4 text-sm text-[#9B3B42]">
                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {loadingExisting || generating ? (
              <Card className="py-16 text-center space-y-3">
                <Loader2 className="w-6 h-6 animate-spin text-[#35415A] mx-auto" />
                <p className="text-sm font-medium text-[#202735]">
                  {generating ? 'Extracting full PDF text, detecting sections & validating evidence…' : 'Checking saved summary…'}
                </p>
              </Card>
            ) : !summary ? (
              <Card className="py-14 text-center space-y-3">
                <Sparkles className="w-6 h-6 text-[#35415A] mx-auto" />
                <h3 className="text-base font-semibold font-serif text-[#202735]">Ready to analyze</h3>
                <p className="text-sm text-[#737D8C] max-w-md mx-auto">
                  Click <strong>Generate Structured Summary</strong> to extract all 12 research dimensions across the entire document with page-level citations.
                </p>
              </Card>
            ) : (
              <div className="space-y-4">
                {/* Export Bar */}
                <div className="no-print flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-white border border-[#E3E7ED] shadow-soft">
                  <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-[#737D8C]">
                    <Badge variant="accent">
                      {formatUnitCount(
                        summary.pageCount,
                        summary.evidence?.fileType || getDocumentType(activePaper),
                        summary.evidence?.unitLabel,
                      )}
                    </Badge>
                    <Badge variant="neutral">{summary.chunkCount} chunks</Badge>
                    {summary.evidence.allNumbersVerified ? (
                      <Badge variant="success">
                        <CheckCircle2 className="w-3 h-3" /> Metrics verified
                      </Badge>
                    ) : (
                      <Badge variant="warning">Review unverified numbers</Badge>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button size="sm" variant="ghost" onClick={handleCopy} leftIcon={copied ? <Check className="w-3.5 h-3.5 text-[#3E6B47]" /> : <Copy className="w-3.5 h-3.5" />}>
                      {copied ? 'Copied' : 'Copy'}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      leftIcon={<Download className="w-3.5 h-3.5" />}
                      onClick={() =>
                        activePaper &&
                        downloadMarkdown(
                          activePaper.title,
                          `${summary.model} · ${summary.pageCount} pages`,
                          buildExportSections(),
                          [],
                          `${activePaper.title.slice(0, 40)}-summary.md`,
                        )
                      }
                    >
                      Markdown
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        activePaper &&
                        downloadPlainText(
                          activePaper.title,
                          `${summary.model} · ${summary.pageCount} pages`,
                          buildExportSections(),
                          [],
                          `${activePaper.title.slice(0, 40)}-summary.txt`,
                        )
                      }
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

                {/* Summary Content */}
                <Card className="p-6 sm:p-8 space-y-5">
                  <div className="border-b border-[#E3E7ED] pb-4">
                    <span className="text-[11px] font-mono uppercase tracking-wider text-[#35415A] font-semibold">
                      Structured Document Summary ({(summary.evidence?.fileType || getDocumentType(activePaper)).toUpperCase()})
                    </span>
                    <h2 className="text-xl font-semibold font-serif text-[#202735] mt-1">
                      {activePaper?.title}
                    </h2>
                    <p className="text-xs text-[#737D8C] mt-1">
                      Model: {summary.model} · {summary.evidence.chunksAnalyzed} of {summary.evidence.totalChunks} chunks analyzed across{' '}
                      {formatUnitCount(
                        summary.pageCount,
                        summary.evidence?.fileType || getDocumentType(activePaper),
                        summary.evidence?.unitLabel,
                      )}
                    </p>
                  </div>

                  {summary.evidence.unverifiedNumbers.length > 0 && (
                    <div className="p-3 rounded-xl bg-[#FBF4E4] border border-[#E7D4A6] text-xs text-[#7D5817]">
                      <strong>Evidence check note:</strong> The following numeric expressions should be double-checked against the source document:{' '}
                      <span className="font-mono">{summary.evidence.unverifiedNumbers.join(', ')}</span>
                    </div>
                  )}

                  <div className="grid grid-cols-1 gap-4">
                    {SUMMARY_FIELDS.map(({ key, label }) => {
                      const field = summary.structured[key];
                      if (!field) return null;
                      const fileType = summary.evidence?.fileType || getDocumentType(activePaper);
                      const displayLabel = getSummaryFieldLabel(key, label, summary.evidence?.fieldLabels);
                      return (
                        <section key={key} className="p-4 rounded-xl bg-[#F5F6F8]/70 border border-[#E3E7ED] space-y-2">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <h3 className="text-sm font-semibold text-[#202735]">{displayLabel}</h3>
                            {field.citations.length > 0 && (
                              <div className="flex flex-wrap gap-1">
                                {field.citations.map((c, idx) => {
                                  const locText = formatSummaryCitationLocation(c, fileType);
                                  return (
                                    <button
                                      key={idx}
                                      type="button"
                                      onClick={() =>
                                        activePaper &&
                                        navigate(`/papers?paper=${encodeURIComponent(activePaper.id)}&page=${c.page}`)
                                      }
                                      title={c.excerpt || `Open document at ${locText}`}
                                      className="cursor-pointer"
                                    >
                                      <Badge variant="lime" size="sm" className="font-mono hover:bg-[#B6D894]">
                                        {locText} · {c.section}
                                      </Badge>
                                    </button>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                          <p className="text-sm text-[#202735] leading-relaxed whitespace-pre-line">{field.content}</p>
                        </section>
                      );
                    })}
                  </div>
                </Card>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

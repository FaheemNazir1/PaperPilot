import React, { Suspense, lazy, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Paper,
  StructuredPaperSummary,
} from '../../types';
import { Modal } from '../common/Modal';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';
import {
  FileText,
  Database,
  Cpu,
  CheckCircle,
  AlertTriangle,
  Info,
  Sparkles,
  ArrowLeft,
  Download,
  Eye,
  BookOpen,
} from 'lucide-react';
import { formatBytes, formatDate } from '../../lib/utils';
import {
  formatSummaryCitationLocation,
  formatUnitCount,
  getDocumentType,
  getSummaryFieldLabel,
} from '../../lib/documents';
import { triggerDownload } from '../../lib/export';
import { api } from '../../lib/api';

const PdfViewer = lazy(() => import('./PdfViewer').then((m) => ({ default: m.PdfViewer })));
const DocumentContentPreview = lazy(() =>
  import('./DocumentContentPreview').then((m) => ({ default: m.DocumentContentPreview })),
);

interface PaperDetailsModalProps {
  paper: Paper | null;
  isOpen: boolean;
  onClose: () => void;
  onUpdated?: () => void;
  initialShowPdf?: boolean;
  initialPage?: number;
}

const SUMMARY_LABELS: { key: keyof StructuredPaperSummary['structured']; label: string }[] = [
  { key: 'paperOverview', label: 'Paper Overview' },
  { key: 'researchProblem', label: 'Research Problem' },
  { key: 'researchObjectives', label: 'Research Objectives' },
  { key: 'methodology', label: 'Methodology' },
  { key: 'dataset', label: 'Dataset' },
  { key: 'algorithmsAndTechnologies', label: 'Algorithms & Technologies' },
  { key: 'experimentalSetup', label: 'Experimental Setup' },
  { key: 'keyFindings', label: 'Key Findings' },
  { key: 'results', label: 'Results' },
  { key: 'limitations', label: 'Limitations' },
  { key: 'conclusion', label: 'Conclusion' },
  { key: 'futureScope', label: 'Future Scope' },
];

const MetaRow: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div className="min-w-0">
    <dt className="text-xs text-[#737D8C]">{label}</dt>
    <dd className="text-sm text-[#202735] font-medium break-words mt-0.5">{children}</dd>
  </div>
);

const StructuredSummarySection: React.FC<{
  paperId: string;
  fileType?: string;
  onGenerated?: () => void;
  onJumpToPage?: (page: number) => void;
}> = ({ paperId, fileType = 'pdf', onGenerated, onJumpToPage }) => {
  const navigate = useNavigate();
  const [result, setResult] = useState<StructuredPaperSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [checkingExisting, setCheckingExisting] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setCheckingExisting(true);
    setError(null);
    api
      .getStructuredSummary(paperId)
      .then((res) => {
        if (!cancelled) setResult(res);
      })
      .catch(() => {
        if (!cancelled) setResult(null);
      })
      .finally(() => {
        if (!cancelled) setCheckingExisting(false);
      });
    return () => {
      cancelled = true;
    };
  }, [paperId]);

  const generate = async () => {
    if (loading) return;
    setLoading(true);
    setError(null);
    try {
      const generated = await api.generateStructuredSummary(paperId);
      setResult(generated);
      onGenerated?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not generate a structured summary.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-3 pt-2 border-t border-[#E3E7ED]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-semibold text-[#202735] uppercase tracking-wider flex items-center gap-1.5">
          <Sparkles className="w-3.5 h-3.5 text-[#35415A]" />
          Hierarchical Structured Summary
        </h4>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => navigate(`/summarizer?paper=${encodeURIComponent(paperId)}`)}
            leftIcon={<BookOpen className="w-3.5 h-3.5" />}
          >
            Full Summarizer
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={generate}
            isLoading={loading}
            disabled={loading || checkingExisting}
            leftIcon={!loading ? <Sparkles className="w-3.5 h-3.5" /> : undefined}
          >
            {loading ? 'Analyzing document…' : result ? 'Regenerate' : 'Generate Summary'}
          </Button>
        </div>
      </div>

      {!result && !loading && !error && !checkingExisting && (
        <p className="text-xs text-[#737D8C]">
          Extracts full document structure, summarizes content with Qwen2.5 + LoRA, and validates numbers and source citations.
        </p>
      )}

      {error && (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-3 text-xs text-[#9B3B42]">
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
          <p>{error}</p>
        </div>
      )}

      {result && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-[#737D8C] font-mono bg-[#F5F6F8] px-3 py-2 rounded-lg border border-[#E3E7ED]">
            <span>{result.model}</span>
            <span>·</span>
            <span>{formatUnitCount(result.pageCount, fileType, result.evidence?.unitLabel)}</span>
            <span>·</span>
            <span>{result.chunkCount} chunks</span>
          </div>
          <div className="grid grid-cols-1 gap-2.5 max-h-64 overflow-y-auto pr-1">
            {SUMMARY_LABELS.map(({ key, label }) => {
              const entry = result.structured[key];
              if (!entry) return null;
              const fieldLabel = getSummaryFieldLabel(key, label, result.evidence?.fieldLabels);
              return (
                <div key={key} className="p-3 rounded-lg border border-[#E3E7ED] bg-[#F5F6F8]/70 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-[#35415A]">{fieldLabel}</span>
                    {entry.citations.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {entry.citations.map((c, cIdx) => {
                          const locTxt = formatSummaryCitationLocation(c, fileType);
                          return (
                            <button
                              key={cIdx}
                              type="button"
                              onClick={() => onJumpToPage?.(c.page)}
                              title={c.excerpt || `Jump to ${locTxt}`}
                              className="text-[10px] font-mono text-[#35415A] hover:text-[#202735] bg-[#E0F8C7]/70 hover:bg-[#B6D894] px-1.5 py-0.5 rounded transition-colors cursor-pointer"
                            >
                              {locTxt}
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                  <p className="text-xs text-[#202735] leading-relaxed">{entry.content}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};

const UploadedPaperDetails: React.FC<{
  paper: Paper;
  onViewPdf: (page?: number) => void;
  onUpdated?: () => void;
}> = ({ paper, onViewPdf, onUpdated }) => {
  const fileType = getDocumentType(paper);
  const [downloading, setDownloading] = useState(false);

  const handleDownload = async () => {
    setDownloading(true);
    try {
      const { blob, filename } = await api.downloadPaperFile(paper.id);
      triggerDownload(blob, filename || paper.originalFilename || `${paper.id}.${fileType}`);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="primary" onClick={() => onViewPdf(1)} leftIcon={<Eye className="w-3.5 h-3.5" />}>
          {fileType === 'pdf' ? 'Open PDF Viewer' : `Preview ${fileType.toUpperCase()} Content`}
        </Button>
        <Button
          size="sm"
          variant="outline"
          isLoading={downloading}
          onClick={handleDownload}
          leftIcon={<Download className="w-3.5 h-3.5" />}
        >
          Download {fileType.toUpperCase()}
        </Button>
        <Badge
          variant={
            paper.status === 'Failed'
              ? 'danger'
              : paper.status === 'Summary generated' || paper.status === 'Indexed' || paper.status === 'Analyzed'
                ? 'success'
                : 'neutral'
          }
        >
          {paper.status}
        </Badge>
      </div>

      {paper.status === 'Failed' && paper.processingError && (
        <div className="rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-3 text-xs text-[#9B3B42]">
          <strong>Processing failed:</strong> {paper.processingError}
        </div>
      )}

      <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-3 bg-[#F5F6F8] p-4 rounded-xl border border-[#E3E7ED]">
        <div className="sm:col-span-2">
          <MetaRow label="Filename">{paper.originalFilename || paper.title}</MetaRow>
        </div>
        <MetaRow label="Format">{fileType.toUpperCase()}</MetaRow>
        <MetaRow label="File size">{formatBytes(paper.sizeBytes)}</MetaRow>
        <MetaRow label="Structure">{formatUnitCount(paper.pageCount, fileType, paper.unitLabel) || '—'}</MetaRow>
        <MetaRow label="Uploaded">{paper.uploadedAt ? formatDate(paper.uploadedAt) : '—'}</MetaRow>
        <MetaRow label="Year">{paper.year}</MetaRow>
        {paper.authors.length > 0 && (
          <div className="sm:col-span-2">
            <MetaRow label="Authors">{paper.authors.join(', ')}</MetaRow>
          </div>
        )}
      </dl>

      <StructuredSummarySection
        paperId={paper.id}
        fileType={fileType}
        onGenerated={onUpdated}
        onJumpToPage={(pg) => onViewPdf(pg)}
      />
    </div>
  );
};

const DemoPaperDetails: React.FC<{ paper: Paper }> = ({ paper }) => (
  <div className="space-y-4 text-xs text-[#202735]">
    <div className="flex items-start gap-2 rounded-xl border border-[#E7D4A6] bg-[#FBF4E4] p-3 text-[#7D5817]">
      <Info className="w-4 h-4 mt-0.5 shrink-0" />
      <p>Demo Library example paper for exploring PaperPilot. Not counted in My Research Papers.</p>
    </div>

    <div className="flex flex-wrap items-center gap-2">
      <Badge variant="accent">{paper.category}</Badge>
      {paper.pdfSize && <Badge variant="neutral">{paper.pdfSize}</Badge>}
      {paper.doi && <span className="text-[11px] font-mono text-[#737D8C] ml-auto">DOI: {paper.doi}</span>}
    </div>

    {paper.abstract && (
      <div>
        <h4 className="text-xs font-semibold text-[#202735] uppercase tracking-wider mb-1.5 flex items-center gap-1.5">
          <FileText className="w-3.5 h-3.5 text-[#35415A]" />
          Abstract
        </h4>
        <p className="p-3 bg-[#F5F6F8] rounded-xl border border-[#E3E7ED] leading-relaxed">{paper.abstract}</p>
      </div>
    )}

    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <div className="p-3 bg-[#F5F6F8] rounded-xl border border-[#E3E7ED]">
        <span className="text-[11px] text-[#737D8C] uppercase font-semibold flex items-center gap-1 mb-1">
          <Database className="w-3 h-3" /> Dataset
        </span>
        <span>{paper.dataset}</span>
      </div>
      <div className="p-3 bg-[#F5F6F8] rounded-xl border border-[#E3E7ED]">
        <span className="text-[11px] text-[#737D8C] uppercase font-semibold flex items-center gap-1 mb-1">
          <Cpu className="w-3 h-3" /> Model
        </span>
        <span>{paper.model}</span>
      </div>
    </div>

    {paper.methodology && (
      <div>
        <h4 className="text-xs font-semibold uppercase tracking-wider mb-1">Methodology</h4>
        <p className="leading-relaxed text-[#737D8C]">{paper.methodology}</p>
      </div>
    )}

    {paper.keyFindings.length > 0 && (
      <div>
        <h4 className="text-xs font-semibold uppercase tracking-wider mb-2 flex items-center gap-1.5">
          <CheckCircle className="w-3.5 h-3.5 text-[#3E6B47]" /> Key Findings
        </h4>
        <ul className="space-y-1.5">
          {paper.keyFindings.map((finding, idx) => (
            <li key={idx} className="bg-[#F5F6F8] p-2.5 rounded-lg border border-[#E3E7ED]">
              {finding}
            </li>
          ))}
        </ul>
      </div>
    )}

    {paper.limitations.length > 0 && (
      <div>
        <h4 className="text-xs font-semibold uppercase tracking-wider mb-2 flex items-center gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 text-[#9C7228]" /> Limitations
        </h4>
        <ul className="space-y-1.5">
          {paper.limitations.map((limitation, idx) => (
            <li key={idx} className="bg-[#F5F6F8] p-2.5 rounded-lg border border-[#E3E7ED]">
              {limitation}
            </li>
          ))}
        </ul>
      </div>
    )}
  </div>
);

export const PaperDetailsModal: React.FC<PaperDetailsModalProps> = ({
  paper,
  isOpen,
  onClose,
  onUpdated,
  initialShowPdf = false,
  initialPage = 1,
}) => {
  const [showPdf, setShowPdf] = useState(initialShowPdf);
  const [pdfPage, setPdfPage] = useState(initialPage > 0 ? initialPage : 1);

  useEffect(() => {
    setShowPdf(Boolean(initialShowPdf));
    setPdfPage(initialPage > 0 ? initialPage : 1);
  }, [paper?.id, isOpen, initialShowPdf, initialPage]);

  if (!paper) return null;

  const fileType = getDocumentType(paper);
  const subtitle = paper.is_demo
    ? `${paper.authors.join(', ')} · ${paper.venue} (${paper.year})`
    : `Uploaded ${fileType.toUpperCase()} Document`;

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={paper.title} subtitle={subtitle} maxWidth={showPdf ? '4xl' : '2xl'}>
      {paper.is_demo ? (
        <DemoPaperDetails paper={paper} />
      ) : showPdf ? (
        <div className="space-y-3">
          <Button size="sm" variant="ghost" onClick={() => setShowPdf(false)} leftIcon={<ArrowLeft className="w-3.5 h-3.5" />}>
            Back to document details
          </Button>
          {fileType === 'pdf' ? (
            <Suspense fallback={<div className="py-12 text-center text-xs text-[#737D8C]">Loading PDF viewer…</div>}>
              <PdfViewer paperId={paper.id} filename={paper.originalFilename || paper.title} initialPage={pdfPage} />
            </Suspense>
          ) : (
            <Suspense fallback={<div className="py-12 text-center text-xs text-[#737D8C]">Loading document preview…</div>}>
              <DocumentContentPreview
                paperId={paper.id}
                filename={paper.originalFilename || paper.title}
                fileType={fileType}
                initialUnit={pdfPage}
              />
            </Suspense>
          )}
        </div>
      ) : (
        <UploadedPaperDetails
          paper={paper}
          onViewPdf={(pg) => {
            setPdfPage(pg && pg > 0 ? pg : 1);
            setShowPdf(true);
          }}
          onUpdated={onUpdated}
        />
      )}
    </Modal>
  );
};

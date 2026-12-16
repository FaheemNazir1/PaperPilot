import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Feather,
  FileText,
  Lock,
  Printer,
  ShieldCheck,
  Sparkles,
  Upload,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../context/ToastContext';
import { api } from '../lib/api';
import {
  formatSummaryCitationLocation,
  formatUnitCount,
  getSummaryFieldLabel,
  isSupportedUploadFile,
  SUPPORTED_ACCEPT,
} from '../lib/documents';
import { downloadMarkdown, downloadPlainText, triggerDownload } from '../lib/export';
import { GuestSessionState, StructuredPaperSummary } from '../types';

type SummaryFieldKey = keyof StructuredPaperSummary['structured'];

const SUMMARY_FIELDS: { key: SummaryFieldKey; label: string }[] = [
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

const UPGRADE_BENEFITS = [
  'Unlimited eligible paper summaries subject to fair-use limits',
  'Personal research library with private persistent PDF storage',
  'Multi-paper literature reviews with citation verification',
  '14-dimension comparative analysis and evidence-based ranking',
  'Research gap discovery across your uploaded studies',
  'Evidence-grounded Research Mentor with clickable page citations',
  'Saved Research History with reopen, edit, and multi-format export',
];

export const GuestSummarizerPage: React.FC = () => {
  const { currentUser } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [session, setSession] = useState<GuestSessionState | null>(null);
  const [initializing, setInitializing] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [exportingDocx, setExportingDocx] = useState(false);
  const [migrating, setMigrating] = useState(false);
  const [copied, setCopied] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [importConsent, setImportConsent] = useState<boolean>(() => {
    try {
      return typeof sessionStorage !== 'undefined' && sessionStorage.getItem('pp_guest_import_consent') === '1';
    } catch {
      return true;
    }
  });

  const refreshSession = useCallback(async () => {
    setInitializing(true);
    setError(null);
    try {
      const state = await api.initGuestSession();
      setSession(state);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not initialize guest summarization session.');
    } finally {
      setInitializing(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const handleFileSelected = async (file: File | null | undefined) => {
    if (!file) return;
    if (session?.allowanceConsumed) {
      showToast('Free guest allowance already used. Create an account to summarize more documents.', 'warning');
      return;
    }
    if (!isSupportedUploadFile(file)) {
      const msg = 'Unsupported format. Allowed: PDF, DOCX, DOC, TXT, MD, PPTX, XLSX, CSV.';
      setError(msg);
      showToast(msg, 'error');
      return;
    }
    setError(null);
    setUploading(true);
    try {
      const updated = await api.uploadGuestPdf(file);
      setSession(updated);
      showToast('Document uploaded and verified. Click Generate Summary to analyze.', 'success');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not upload document.';
      setError(msg);
      showToast(msg, 'error');
    } finally {
      setUploading(false);
    }
  };

  const handleGenerate = async () => {
    if (!session?.hasUploadedFile || session.allowanceConsumed) return;
    setError(null);
    setGenerating(true);
    try {
      const completed = await api.summarizeGuestPdf();
      setSession(completed);
      showToast('Your first research summary is ready!', 'success');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Summarization failed. Your free allowance was not consumed.';
      setError(msg);
      showToast(msg, 'error');
      void api.getGuestSummary().then(setSession).catch(() => undefined);
    } finally {
      setGenerating(false);
    }
  };

  const summary = session?.summary || null;

  const exportSections = summary
    ? SUMMARY_FIELDS.map(({ key, label }) => {
        const entry = summary.structured[key];
        const cites = entry?.citations?.length
          ? ` (${entry.citations.map((c) => `p. ${c.page}`).join(', ')})`
          : '';
        return {
          title: label,
          content: `${entry?.content || 'Not clearly specified in the uploaded paper.'}${cites}`,
        };
      })
    : [];

  const handleCopy = async () => {
    if (!summary) return;
    const body =
      `${summary.paperTitle}\n${summary.modelVersion}\n\n` +
      exportSections.map((s) => `${s.title}\n${s.content}`).join('\n\n');
    await navigator.clipboard.writeText(body);
    setCopied(true);
    showToast('Summary copied to clipboard', 'success');
    setTimeout(() => setCopied(false), 1800);
  };

  const handleDocx = async () => {
    if (!summary) return;
    setExportingDocx(true);
    try {
      const blob = await api.exportGuestDocx('paperpilot-guest-summary.docx');
      triggerDownload(blob, 'paperpilot-guest-summary.docx');
      showToast('DOCX downloaded', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not export DOCX', 'error');
    } finally {
      setExportingDocx(false);
    }
  };

  const handleConsentChange = (checked: boolean) => {
    setImportConsent(checked);
    try {
      if (checked) sessionStorage.setItem('pp_guest_import_consent', '1');
      else sessionStorage.removeItem('pp_guest_import_consent');
    } catch {
      /* ignore */
    }
  };

  const handleDirectMigrate = async () => {
    if (!currentUser || !summary) return;
    setMigrating(true);
    try {
      const res = await api.migrateGuestToAccount(true);
      showToast('Guest paper and summary saved to your Research Library!', 'success');
      navigate(`/papers?paper=${encodeURIComponent(res.paperId)}`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not import guest summary', 'error');
    } finally {
      setMigrating(false);
    }
  };

  const goToAuth = (targetPath: '/register' | '/login') => {
    try {
      if (importConsent) sessionStorage.setItem('pp_guest_import_consent', '1');
      else sessionStorage.removeItem('pp_guest_import_consent');
    } catch {
      /* ignore */
    }
    navigate(`${targetPath}?fromGuest=1`);
  };

  return (
    <div className="min-h-screen bg-[#F5F6F8] text-[#202735] flex flex-col">
      {/* Guest Header */}
      <header className="no-print sticky top-0 z-20 bg-[#202735] text-white border-b border-[#35415A]">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <Link to="/login" className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-[#B6D894] flex items-center justify-center text-[#202735]">
              <Feather className="w-4 h-4" />
            </div>
            <div>
              <span className="font-serif font-semibold text-sm block">PaperPilot</span>
              <span className="text-[11px] text-[#B6D894] block leading-tight">Guest Trial Workspace</span>
            </div>
          </Link>

          <div className="flex items-center gap-2.5">
            <span className="hidden sm:inline-flex items-center gap-1.5 rounded-full bg-[#35415A] px-3 py-1 text-xs text-[#E0F8C7]">
              {session?.allowanceConsumed ? (
                <>
                  <Lock className="w-3 h-3" /> 0 free summaries left
                </>
              ) : (
                <>
                  <Sparkles className="w-3 h-3 text-[#B6D894]" /> 1 free summary available
                </>
              )}
            </span>
            {currentUser ? (
              <Button variant="primary" size="sm" onClick={() => navigate('/dashboard')}>
                Open Workspace
              </Button>
            ) : (
              <>
                <Button variant="secondary" size="sm" onClick={() => goToAuth('/login')}>
                  Sign in
                </Button>
                <Button variant="primary" size="sm" onClick={() => goToAuth('/register')}>
                  Create free account
                </Button>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 py-8 space-y-6">
        <div className="border-b border-[#E3E7ED] pb-5">
          <p className="text-xs font-mono uppercase tracking-wider text-[#35415A] font-medium mb-1">
            One-Time Free Research Preview
          </p>
          <h1 className="text-2xl sm:text-3xl font-serif font-semibold text-[#202735]">
            Try PaperPilot Summarizer Without Signing Up
          </h1>
          <p className="text-sm text-[#737D8C] mt-1 max-w-2xl">
            Upload one document (PDF, DOCX, DOC, TXT, MD, PPTX, XLSX, or CSV · up to 15 MB) to experience PaperPilot&apos;s hierarchical Qwen2.5 + LoRA summarizer with verified citations and full exports.
          </p>
        </div>

        {error && (
          <div role="alert" className="rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4 text-sm text-[#9B3B42] flex items-start gap-2.5">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Upload & Controls Column */}
          <div className="no-print lg:col-span-4 space-y-4">
            <Card className="space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-[#202735]">1. Upload Document</h2>
                <Badge variant={session?.allowanceConsumed ? 'warning' : 'lime'} size="sm">
                  {session?.allowanceConsumed ? 'Allowance Used' : '1 Free Trial'}
                </Badge>
              </div>

              {session?.allowanceConsumed ? (
                <div className="rounded-lg border border-[#E3E7ED] bg-[#F5F6F8] p-4 text-xs text-[#737D8C] space-y-2">
                  <div className="flex items-center gap-2 font-semibold text-[#202735]">
                    <Lock className="w-4 h-4 text-[#35415A]" />
                    <span>Free guest allowance consumed</span>
                  </div>
                  <p>
                    You can still view and download your generated summary below, or create a free account to analyze additional papers.
                  </p>
                </div>
              ) : (
                <label
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragActive(true);
                  }}
                  onDragLeave={() => setDragActive(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragActive(false);
                    const f = e.dataTransfer.files?.[0];
                    void handleFileSelected(f);
                  }}
                  className={`block rounded-xl border-2 border-dashed p-6 text-center transition-colors cursor-pointer ${
                    dragActive
                      ? 'border-[#35415A] bg-[#E0F8C7]/40'
                      : 'border-[#CBD2DC] bg-[#F5F6F8]/60 hover:border-[#35415A]'
                  }`}
                >
                  <Upload className="w-6 h-6 text-[#35415A] mx-auto mb-2" />
                  <p className="text-xs font-semibold text-[#202735]">
                    {uploading ? 'Uploading & validating document…' : 'Drop document here or click to browse'}
                  </p>
                  <p className="text-[11px] text-[#737D8C] mt-1">PDF, DOCX, DOC, TXT, MD, PPTX, XLSX, CSV · up to 15 MB</p>
                  <input
                    type="file"
                    accept={SUPPORTED_ACCEPT}
                    disabled={uploading || generating || initializing}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = '';
                      void handleFileSelected(f);
                    }}
                    className="hidden"
                  />
                </label>
              )}

              {session?.paper && (
                <div className="rounded-lg border border-[#E3E7ED] bg-[#F5F6F8] p-3 text-xs space-y-1">
                  <div className="flex items-center gap-2 font-semibold text-[#202735]">
                    <FileText className="w-3.5 h-3.5 text-[#35415A] shrink-0" />
                    <span className="truncate">{session.paper.title || session.paper.filename}</span>
                  </div>
                  <p className="text-[11px] text-[#737D8C]">
                    {session.paper.filename}
                    {session.paper.fileType ? ` (${session.paper.fileType.toUpperCase()})` : ''} ·{' '}
                    {formatUnitCount(session.paper.pageCount, session.paper.fileType)}
                  </p>
                </div>
              )}

              <Button
                variant="primary"
                size="md"
                className="w-full"
                isLoading={generating}
                disabled={initializing || uploading || generating || !session?.hasUploadedFile || Boolean(session?.allowanceConsumed)}
                leftIcon={<Sparkles className="w-4 h-4" />}
                onClick={handleGenerate}
              >
                {session?.allowanceConsumed ? 'Free Summary Generated' : generating ? 'Generating with Qwen + LoRA…' : 'Generate Summary'}
              </Button>
            </Card>

            {/* Restricted features preview */}
            <Card variant="subtle" className="space-y-2.5">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#202735]">
                <ShieldCheck className="w-4 h-4 text-[#35415A]" />
                <span>Full Account Features (Locked in Guest Mode)</span>
              </div>
              <ul className="space-y-1.5 text-[11px] text-[#737D8C]">
                <li>• Multi-paper Literature Review Studio</li>
                <li>• Comparative Analysis &amp; Research Gaps</li>
                <li>• Research Mentor Q&amp;A Chatbot</li>
                <li>• Permanent Personal Paper Library &amp; History</li>
              </ul>
            </Card>
          </div>

          {/* Result & Upgrade Conversion Column */}
          <div className="lg:col-span-8 space-y-5">
            {summary && (
              <Card className="no-print border-[#B6D894] bg-[#E0F8C7]/45 space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
                  <div>
                    <Badge variant="success" size="sm">
                      <CheckCircle2 className="w-3 h-3" /> Guest Summary Complete
                    </Badge>
                    <h2 className="text-lg sm:text-xl font-serif font-semibold text-[#202735] mt-2">
                      Your first research summary is ready!
                    </h2>
                    <p className="text-xs sm:text-sm text-[#35415A] mt-0.5">
                      Create your free account to unlock the full PaperPilot research workspace.
                    </p>
                  </div>
                </div>

                <ul className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs text-[#202735]">
                  {UPGRADE_BENEFITS.map((b) => (
                    <li key={b} className="flex items-start gap-1.5">
                      <CheckCircle2 className="w-3.5 h-3.5 text-[#3E6B47] shrink-0 mt-0.5" />
                      <span>{b}</span>
                    </li>
                  ))}
                </ul>

                {currentUser ? (
                  <div className="pt-2 flex flex-wrap items-center gap-3">
                    <Button variant="primary" size="md" isLoading={migrating} onClick={handleDirectMigrate}>
                      Import Paper &amp; Summary to My Library
                    </Button>
                  </div>
                ) : (
                  <div className="pt-2 border-t border-[#B6D894]/70 space-y-3">
                    <label className="flex items-start gap-2 text-xs text-[#202735] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={importConsent}
                        onChange={(e) => handleConsentChange(e.target.checked)}
                        className="mt-0.5 rounded border-[#35415A] text-[#202735] focus:ring-[#B6D894]"
                      />
                      <span>
                        Import this uploaded paper and generated summary into my newly created account after signing in.
                      </span>
                    </label>
                    <div className="flex flex-wrap items-center gap-2.5">
                      <Button variant="primary" size="md" rightIcon={<ArrowRight className="w-4 h-4" />} onClick={() => goToAuth('/register')}>
                        Create free account
                      </Button>
                      <Button variant="secondary" size="md" onClick={() => goToAuth('/login')}>
                        Sign in
                      </Button>
                    </div>
                  </div>
                )}
              </Card>
            )}

            {!summary ? (
              <Card className="py-16 text-center space-y-3">
                <FileText className="w-7 h-7 text-[#35415A] mx-auto" />
                <h2 className="text-base font-serif font-semibold text-[#202735]">
                  {generating ? 'Analyzing your paper with Qwen2.5 + LoRA…' : 'No guest summary generated yet'}
                </h2>
                <p className="text-sm text-[#737D8C] max-w-md mx-auto">
                  {generating
                    ? 'Extracting full-document structure, verifying citations and numeric claims, and synthesizing your summary.'
                    : 'Upload one supported document on the left and click Generate Summary to see structured insights and source citations.'}
                </p>
              </Card>
            ) : (
              <div className="space-y-4">
                {/* Export Bar */}
                <div className="no-print flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-white border border-[#E3E7ED] shadow-soft">
                  <div className="flex flex-wrap items-center gap-2">
                    {summary.evidence.allNumbersVerified && (
                      <Badge variant="success">
                        <CheckCircle2 className="w-3 h-3" /> Verified against source pages
                      </Badge>
                    )}
                    <span className="text-xs font-mono text-[#737D8C]">{summary.modelVersion}</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={handleCopy}
                      leftIcon={copied ? <Check className="w-3.5 h-3.5 text-[#3E6B47]" /> : <Copy className="w-3.5 h-3.5" />}
                    >
                      {copied ? 'Copied' : 'Copy'}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      leftIcon={<Download className="w-3.5 h-3.5" />}
                      onClick={() => downloadMarkdown(summary.paperTitle, summary.modelVersion, exportSections, [], 'paperpilot-guest-summary.md')}
                    >
                      Markdown
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => downloadPlainText(summary.paperTitle, summary.modelVersion, exportSections, [], 'paperpilot-guest-summary.txt')}
                    >
                      TXT
                    </Button>
                    <Button size="sm" variant="outline" isLoading={exportingDocx} onClick={handleDocx}>
                      DOCX
                    </Button>
                    <Button size="sm" variant="secondary" leftIcon={<Printer className="w-3.5 h-3.5" />} onClick={() => window.print()}>
                      Print / PDF
                    </Button>
                  </div>
                </div>

                {/* 12-Section Summary Report */}
                <Card className="p-6 sm:p-8 space-y-5">
                  <div className="border-b border-[#E3E7ED] pb-4">
                    <h2 className="text-xl font-serif font-semibold text-[#202735]">{summary.paperTitle}</h2>
                    <p className="text-xs text-[#737D8C] mt-1">
                      {summary.authors?.length ? `${summary.authors.join(', ')} · ` : ''}
                      {formatUnitCount(summary.pageCount, summary.fileType, summary.unitLabel)}
                    </p>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {SUMMARY_FIELDS.map(({ key, label }) => {
                      const entry = summary.structured[key];
                      const content = entry?.content || 'Not clearly specified in the uploaded document.';
                      const citations = entry?.citations || [];
                      const displayLabel = getSummaryFieldLabel(
                        key,
                        label,
                        summary.fieldLabels || summary.evidence?.fieldLabels,
                      );
                      return (
                        <div key={key} className="rounded-lg border border-[#E3E7ED] bg-[#F5F6F8]/60 p-4 space-y-2">
                          <div className="flex items-center justify-between gap-2">
                            <h3 className="text-xs font-mono uppercase tracking-wider text-[#35415A] font-semibold">
                              {displayLabel}
                            </h3>
                            {citations.length > 0 && (
                              <span className="text-[10px] font-mono text-[#737D8C]">
                                {citations.map((c) => formatSummaryCitationLocation(c, summary.fileType)).join(', ')}
                              </span>
                            )}
                          </div>
                          <p className="text-sm text-[#202735] leading-relaxed">{content}</p>
                        </div>
                      );
                    })}
                  </div>
                </Card>
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  );
};

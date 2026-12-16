import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  Download,
  GitCompare,
  Lightbulb,
  Loader2,
  RefreshCw,
  RotateCcw,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';
import { Card } from '../common/Card';
import { EmptyState } from '../common/EmptyState';
import { useToast } from '../../context/ToastContext';
import { useStudioJobPolling } from '../../hooks/useStudioJobPolling';
import { api, clearApiCache } from '../../lib/api';
import { downloadMarkdown } from '../../lib/export';
import { GapReportJob, ResearchGapsAggregate } from '../../types';

interface ResearchGapsWorkspaceProps {
  onSwitchMode?: (mode: 'general' | 'comparative' | 'gaps' | 'history') => void;
  externalReportId?: string | null;
}

export const ResearchGapsWorkspace: React.FC<ResearchGapsWorkspaceProps> = ({ onSwitchMode, externalReportId }) => {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [data, setData] = useState<ResearchGapsAggregate | null>(null);
  const [gapJob, setGapJob] = useState<GapReportJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [synthesizing, setSynthesizing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .getResearchGaps()
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load research gaps.'))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!externalReportId) return;
    api
      .getGapReport(externalReportId)
      .then((rep) => {
        setGapJob(rep);
        if (rep.result) setData(rep.result);
      })
      .catch(() => undefined);
  }, [externalReportId]);

  const isGapJobActive = gapJob?.status === 'queued' || gapJob?.status === 'processing';

  const { elapsedSeconds: gapElapsedSeconds, pollWarning: gapPollWarning } = useStudioJobPolling<GapReportJob>({
    job: gapJob,
    fetcher: (id) => api.getGapReport(id),
    onUpdate: setGapJob,
    onTerminal: (updated) => {
      clearApiCache();
      setSynthesizing(false);
      if (updated.status === 'completed') {
        if (updated.result) setData(updated.result);
        showToast('Research gaps synthesis ready', 'success');
      } else if (updated.status === 'failed') {
        setError(updated.error || 'Gap synthesis failed.');
      }
    },
    onConnectionLost: (msg) => {
      setSynthesizing(false);
      setError(msg);
    },
  });

  const handleSynthesize = (forceRefresh = false) => {
    setSynthesizing(true);
    setError(null);
    api
      .startGapJob(forceRefresh)
      .then((job) => {
        setGapJob(job);
        if (job.status === 'completed' && job.result) {
          setData(job.result);
          setSynthesizing(false);
          showToast('Research gaps synthesis ready', 'success');
        }
      })
      .catch((err) => {
        setSynthesizing(false);
        setError(err instanceof Error ? err.message : 'Could not synthesize research gaps with Qwen + LoRA.');
      });
  };

  const handleCancelGapJob = async () => {
    if (!gapJob) return;
    try {
      const updated = await api.cancelGapJob(gapJob.id);
      setGapJob(updated);
      setSynthesizing(false);
      showToast('Research gap job cancelled', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not cancel job', 'error');
    }
  };

  const handleRetryGapJob = async () => {
    if (!gapJob) return;
    setSynthesizing(true);
    setError(null);
    try {
      const updated = await api.retryGapJob(gapJob.id);
      setGapJob(updated);
    } catch (err) {
      setSynthesizing(false);
      setError(err instanceof Error ? err.message : 'Could not retry job');
    }
  };

  const handleCopy = async () => {
    if (!data) return;
    const lines: string[] = ['# Research Gaps & Limitations Synthesis', ''];
    if (data.synthesizedOverview) {
      lines.push(`## Qwen2.5 + LoRA Cross-Library Synthesis (${data.synthesizedOverview.modelVersion})`);
      lines.push(data.synthesizedOverview.synthesis, '');
    }
    if (data.documentedLimitations.length > 0) {
      lines.push('## Author-Documented Limitations');
      data.documentedLimitations.forEach((d) => lines.push(`- **${d.paperTitle}**: ${d.text}`));
      lines.push('');
    }
    if (data.inferredGaps.length > 0) {
      lines.push('## Inferred Cross-Paper Gaps');
      data.inferredGaps.forEach((g) => lines.push(`- **${g.objective}**: ${g.limitation}`));
      lines.push('');
    }
    if (data.futureDirections.length > 0) {
      lines.push('## Future Directions');
      data.futureDirections.forEach((f) => lines.push(`- **${f.paperTitle}**: ${f.text}`));
    }
    await navigator.clipboard.writeText(lines.join('\n'));
    setCopied(true);
    showToast('Research gaps copied', 'success');
    setTimeout(() => setCopied(false), 1800);
  };

  const handleExportMd = () => {
    if (!data) return;
    const sections = [
      ...(data.synthesizedOverview
        ? [{ title: 'Qwen2.5 + LoRA Cross-Library Synthesis', content: data.synthesizedOverview.synthesis }]
        : []),
      {
        title: 'Author-Documented Limitations',
        content: data.documentedLimitations.map((d) => `- ${d.paperTitle}: ${d.text}`).join('\n') || 'None extracted.',
      },
      {
        title: 'Inferred Cross-Paper Gaps',
        content: data.inferredGaps.map((g) => `- [${g.objective}] ${g.limitation}`).join('\n') || 'None surfaced.',
      },
      {
        title: 'Future Research Directions',
        content: data.futureDirections.map((f) => `- ${f.paperTitle}: ${f.text}`).join('\n') || 'None extracted.',
      },
    ];
    downloadMarkdown(
      'Research Gaps & Limitations Synthesis',
      data.synthesizedOverview?.modelVersion || 'PaperPilot Evidence Aggregation',
      sections,
      [],
      'paperpilot-research-gaps.md',
    );
  };

  const goToCompare = () => {
    if (onSwitchMode) onSwitchMode('comparative');
    else navigate('/literature-review?mode=comparative');
  };

  const hasContent =
    data &&
    (data.documentedLimitations.length > 0 || data.inferredGaps.length > 0 || data.futureDirections.length > 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            size="sm"
            leftIcon={synthesizing || isGapJobActive ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
            disabled={synthesizing || isGapJobActive || !hasContent}
            onClick={() => handleSynthesize(Boolean(data?.synthesisStale))}
          >
            {synthesizing || isGapJobActive
              ? gapJob?.stage || 'Synthesizing with Qwen + LoRA…'
              : data?.synthesisStale
                ? 'Refresh Synthesis (Library Updated)'
                : data?.synthesizedOverview
                  ? 'Synthesized (Up to Date)'
                  : 'Synthesize Gaps (Qwen + LoRA)'}
          </Button>
          {isGapJobActive && (
            <>
              <span className="text-xs font-mono text-[#737D8C]">{gapElapsedSeconds}s elapsed</span>
              <Button variant="secondary" size="sm" leftIcon={<XCircle className="w-3.5 h-3.5" />} onClick={handleCancelGapJob}>
                Cancel
              </Button>
            </>
          )}
          {gapPollWarning && (
            <span className="text-xs text-[#7D5817]">{gapPollWarning}</span>
          )}
          {(gapJob?.status === 'failed' || gapJob?.status === 'cancelled') && (
            <Button variant="secondary" size="sm" leftIcon={<RotateCcw className="w-3.5 h-3.5" />} onClick={handleRetryGapJob}>
              Retry
            </Button>
          )}
          {data?.synthesizedOverview && !data.synthesisStale && !isGapJobActive && (
            <Button
              variant="ghost"
              size="sm"
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
              disabled={synthesizing}
              onClick={() => handleSynthesize(true)}
              title="Force fresh Qwen + LoRA synthesis"
            >
              Regenerate
            </Button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {hasContent && (
            <>
              <Button
                variant="ghost"
                size="sm"
                leftIcon={copied ? <Check className="w-3.5 h-3.5 text-[#3E6B47]" /> : <Copy className="w-3.5 h-3.5" />}
                onClick={handleCopy}
              >
                {copied ? 'Copied' : 'Copy'}
              </Button>
              <Button variant="outline" size="sm" leftIcon={<Download className="w-3.5 h-3.5" />} onClick={handleExportMd}>
                Markdown
              </Button>
            </>
          )}
          <Button variant="outline" size="sm" leftIcon={<Sparkles className="w-3.5 h-3.5" />} onClick={() => navigate('/summarizer')}>
            Summarize Paper
          </Button>
          <Button variant="outline" size="sm" leftIcon={<GitCompare className="w-3.5 h-3.5" />} onClick={goToCompare}>
            Run Comparison
          </Button>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-[#737D8C]">
          <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" /> Aggregating limitations &amp; gaps from saved analyses…
        </div>
      ) : error ? (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4 text-sm text-[#9B3B42]">
          <span className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4" /> {error}
          </span>
          <Button size="sm" variant="outline" onClick={load}>
            Retry
          </Button>
        </div>
      ) : !hasContent ? (
        <EmptyState
          icon={Lightbulb}
          title="No research gaps extracted yet"
          description="Generate individual paper summaries or run a Multi-Paper Comparison to aggregate author-documented limitations and cross-paper research gaps."
          actionLabel={data?.totalPapers ? 'Summarize a Paper' : 'Upload Research Papers'}
          onAction={() => navigate(data?.totalPapers ? '/summarizer' : '/upload')}
          secondaryActionLabel="Compare Papers"
          onSecondaryAction={goToCompare}
        />
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Card className="p-4">
              <div className="text-xs text-[#737D8C]">Summarized Papers</div>
              <div className="text-2xl font-semibold font-serif text-[#202735] mt-1">{data.summarizedPapers}</div>
            </Card>
            <Card className="p-4">
              <div className="text-xs text-[#737D8C]">Completed Comparisons</div>
              <div className="text-2xl font-semibold font-serif text-[#202735] mt-1">{data.completedComparisons}</div>
            </Card>
            <Card className="p-4">
              <div className="text-xs text-[#737D8C]">Documented Limitations</div>
              <div className="text-2xl font-semibold font-serif text-[#202735] mt-1">{data.documentedLimitations.length}</div>
            </Card>
            <Card className="p-4">
              <div className="text-xs text-[#737D8C]">Inferred Gap Candidates</div>
              <div className="text-2xl font-semibold font-serif text-[#202735] mt-1">{data.inferredGaps.length}</div>
            </Card>
          </div>

          {data.synthesizedOverview && (
            <Card className="border-[#B6D894] bg-[#EFFCE1]/60 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-semibold font-serif text-[#202735]">
                  Qwen2.5 + LoRA Cross-Library Gap Synthesis
                </h2>
                <div className="flex items-center gap-2">
                  {data.synthesisStale && <Badge variant="warning">Library changed · refresh recommended</Badge>}
                  <Badge variant="lime">{data.synthesizedOverview.modelVersion}</Badge>
                </div>
              </div>
              <p className="text-sm text-[#202735] leading-relaxed">{data.synthesizedOverview.synthesis}</p>
            </Card>
          )}

          {((data.datasetLimitations?.length ?? 0) > 0 ||
            (data.methodologicalGaps?.length ?? 0) > 0 ||
            (data.missingExperiments?.length ?? 0) > 0) && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Card className="space-y-2.5">
                <h3 className="text-xs font-mono uppercase tracking-wider text-[#35415A]">Dataset Limitations</h3>
                {(data.datasetLimitations || []).length === 0 ? (
                  <p className="text-xs text-[#737D8C]">None surfaced from current papers.</p>
                ) : (
                  <ul className="space-y-2">
                    {(data.datasetLimitations || []).slice(0, 4).map((item, i) => (
                      <li key={i} className="text-xs text-[#202735] bg-[#F5F6F8] p-2.5 rounded-lg border border-[#E3E7ED]">
                        <span className="font-semibold block text-[#35415A] mb-0.5">{item.paperTitle || item.source}</span>
                        {item.text}
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
              <Card className="space-y-2.5">
                <h3 className="text-xs font-mono uppercase tracking-wider text-[#35415A]">Methodological Gaps</h3>
                {(data.methodologicalGaps || []).length === 0 ? (
                  <p className="text-xs text-[#737D8C]">None surfaced from current papers.</p>
                ) : (
                  <ul className="space-y-2">
                    {(data.methodologicalGaps || []).slice(0, 4).map((item, i) => (
                      <li key={i} className="text-xs text-[#202735] bg-[#F5F6F8] p-2.5 rounded-lg border border-[#E3E7ED]">
                        <span className="font-semibold block text-[#35415A] mb-0.5">{item.paperTitle || item.source}</span>
                        {item.text}
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
              <Card className="space-y-2.5">
                <h3 className="text-xs font-mono uppercase tracking-wider text-[#35415A]">Missing Experiments &amp; Directions</h3>
                {(data.missingExperiments || []).length === 0 ? (
                  <p className="text-xs text-[#737D8C]">None surfaced from current papers.</p>
                ) : (
                  <ul className="space-y-2">
                    {(data.missingExperiments || []).slice(0, 4).map((item, i) => (
                      <li key={i} className="text-xs text-[#202735] bg-[#F5F6F8] p-2.5 rounded-lg border border-[#E3E7ED]">
                        <span className="font-semibold block text-[#35415A] mb-0.5">{item.paperTitle || item.source}</span>
                        {item.text}
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <Card className="space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-base font-semibold font-serif text-[#202735]">
                  Author-Documented Limitations
                </h2>
                <Badge variant="success">
                  <CheckCircle2 className="w-3 h-3" /> Explicitly stated
                </Badge>
              </div>
              {data.documentedLimitations.length === 0 ? (
                <p className="text-xs text-[#737D8C]">No documented limitations extracted from summaries yet.</p>
              ) : (
                <div className="space-y-3">
                  {data.documentedLimitations.map((item, idx) => (
                    <div key={`${item.paperId}-${idx}`} className="p-3.5 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-[#202735]">{item.paperTitle}</span>
                        {item.citations.length > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {item.citations.slice(0, 4).map((c, ci) =>
                              item.paperId ? (
                                <Link
                                  key={ci}
                                  to={`/papers?paper=${encodeURIComponent(item.paperId)}&page=${c.page}`}
                                  className="text-[10px] font-mono text-[#35415A] hover:underline"
                                >
                                  p. {c.page}
                                </Link>
                              ) : (
                                <span key={ci} className="text-[10px] font-mono text-[#737D8C]">
                                  p. {c.page}
                                </span>
                              ),
                            )}
                          </div>
                        )}
                      </div>
                      <p className="text-xs text-[#202735] leading-relaxed">{item.text}</p>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card className="space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-base font-semibold font-serif text-[#202735]">
                  Inferred Cross-Paper Gaps
                </h2>
                <Badge variant="lime">Candidate · Verify</Badge>
              </div>
              {data.inferredGaps.length === 0 ? (
                <p className="text-xs text-[#737D8C]">Run a General Review or Multi-Paper Comparison to surface cross-paper gaps.</p>
              ) : (
                <div className="space-y-3">
                  {data.inferredGaps.map((g, idx) => (
                    <div key={`${g.jobId}-${idx}`} className="p-3.5 rounded-xl bg-[#EFFCE1]/80 border border-[#B6D894] space-y-1.5">
                      <div className="text-[11px] font-mono text-[#35415A]">{g.objective}</div>
                      <p className="text-xs font-medium text-[#202735] leading-relaxed">{g.limitation}</p>
                      {g.rationale && <p className="text-xs text-[#737D8C]">{g.rationale}</p>}
                      <button
                        type="button"
                        onClick={() =>
                          navigate(
                            `/assistant?prompt=${encodeURIComponent(`Evaluate this candidate research gap in my papers: ${g.limitation.slice(0, 220)}`)}`,
                          )
                        }
                        className="inline-flex items-center gap-1 text-[11px] font-medium text-[#35415A] hover:text-[#202735] pt-1 cursor-pointer"
                      >
                        <Bot className="w-3 h-3" /> Discuss with Research Mentor <ArrowRight className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>

          {data.conflictingResults.length > 0 && (
            <Card className="space-y-3">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-[#9C7228]" />
                <h2 className="text-base font-semibold font-serif text-[#202735]">Conflicting Findings Across Studies</h2>
              </div>
              <ul className="list-disc pl-5 space-y-1.5 text-xs text-[#202735]">
                {data.conflictingResults.map((c, idx) => (
                  <li key={idx}>{c}</li>
                ))}
              </ul>
            </Card>
          )}

          {data.futureDirections.length > 0 && (
            <Card className="space-y-3">
              <h2 className="text-base font-semibold font-serif text-[#202735]">Future Research Directions</h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {data.futureDirections.map((f, idx) => (
                  <div key={`${f.paperId}-${idx}`} className="p-3.5 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] space-y-1">
                    <div className="text-xs font-semibold text-[#202735]">{f.paperTitle}</div>
                    <p className="text-xs text-[#737D8C] leading-relaxed">{f.text}</p>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}
    </div>
  );
};

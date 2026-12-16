import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  Bot,
  CheckCircle2,
  Clock,
  FileText,
  GitCompare,
  Plus,
  Sparkles,
  Upload,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { AnimatedNumber, Reveal } from '../components/common/Motion';
import { PaperCardSkeleton } from '../components/common/Skeleton';
import { useLibrary } from '../contexts/LibraryContext';
import { api } from '../lib/api';
import { formatBytes, formatDate } from '../lib/utils';
import { LibraryStats } from '../types';

const RECENT_LIMIT = 5;

export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
  const { papers, count, status, error, refresh } = useLibrary();
  const [stats, setStats] = useState<LibraryStats | null>(null);

  useEffect(() => {
    api.getLibraryStats().then(setStats).catch(() => setStats(null));
  }, [count, papers.length]);

  const recent = [...papers]
    .sort((a, b) => (b.uploadedAt ?? '').localeCompare(a.uploadedAt ?? ''))
    .slice(0, RECENT_LIMIT);

  const isEmpty = status === 'ready' && papers.length === 0;

  const quickActions = [
    {
      title: 'Upload a Research Paper',
      desc: 'Add multi-PDF sources with SHA-256 deduplication',
      icon: Upload,
      path: '/upload',
      accent: 'bg-[#E0F8C7] text-[#202735] border-[#B6D894]',
    },
    {
      title: 'Summarize a Paper',
      desc: 'Full-document 12-section structured summary',
      icon: Sparkles,
      path: '/summarizer',
      accent: 'bg-[#202735] text-[#B6D894] border-[#202735]',
    },
    {
      title: 'Generate Literature Review',
      desc: '14-section grounded synthesis with citations',
      icon: BookOpen,
      path: '/literature-review',
      accent: 'bg-[#EFFCE1] text-[#202735] border-[#B6D894]',
    },
    {
      title: 'Compare Research Papers',
      desc: '14-dimension matrix & objective-based ranking',
      icon: GitCompare,
      path: '/literature-review?mode=comparative',
      accent: 'bg-[#35415A] text-white border-[#35415A]',
    },
    {
      title: 'Ask Research Mentor',
      desc: 'Grounded Q&A with page-level source citations',
      icon: Bot,
      path: '/assistant',
      accent: 'bg-[#F5F6F8] text-[#202735] border-[#E3E7ED]',
    },
  ];

  const kpis = [
    {
      label: 'My Papers',
      value: stats?.personalPapers ?? count,
      sub: 'Private library uploads',
    },
    {
      label: 'Papers Processed',
      value:
        stats?.processedPapers ??
        papers.filter((p) => p.status === 'Summary generated' || p.status === 'Indexed' || p.status === 'Analyzed').length,
      sub: 'Extracted & section-indexed',
    },
    {
      label: 'Summaries Generated',
      value: stats?.summariesGenerated ?? null,
      sub: '12-section structured reports',
    },
    {
      label: 'Reviews & Comparisons',
      value:
        stats !== null
          ? (stats.reviewsCreated ?? 0) + (stats.comparisonsCreated ?? 0)
          : null,
      sub: 'Completed studio analyses',
    },
  ];

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4 pb-6 border-b border-[#E3E7ED]">
        <div>
          <p className="text-xs font-mono uppercase tracking-wider text-[#35415A] font-medium mb-1">
            Research Overview
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
            Your Research Workspace
          </h1>
          <p className="text-sm text-[#737D8C] mt-1.5">
            Organize, understand and analyse scientific research with AI.
          </p>
        </div>
        <Button
          variant="primary"
          size="md"
          leftIcon={<Plus className="w-4 h-4" />}
          onClick={() => navigate('/upload')}
        >
          Upload Research Papers
        </Button>
      </div>

      {/* Real Database Metrics */}
      <Reveal>
        <section aria-label="Research statistics" className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {kpis.map((kpi) => (
            <Card key={kpi.label} className="p-4 sm:p-5">
              <div className="text-xs font-medium text-[#737D8C]">{kpi.label}</div>
              <div className="mt-2 text-2xl sm:text-3xl font-semibold font-serif text-[#202735]">
                <AnimatedNumber value={kpi.value} />
              </div>
              <div className="mt-1 text-[11px] text-[#737D8C]">{kpi.sub}</div>
            </Card>
          ))}
        </section>
      </Reveal>

      {/* Quick Actions */}
      <Reveal delayMs={40}>
        <section aria-labelledby="quick-actions-heading" className="space-y-3">
          <h2 id="quick-actions-heading" className="text-sm font-semibold text-[#202735]">
            Quick actions
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
            {quickActions.map((action) => {
              const Icon = action.icon;
              return (
                <button
                  key={action.path}
                  type="button"
                  onClick={() => navigate(action.path)}
                  className="text-left p-4 rounded-xl bg-white border border-[#E3E7ED] hover:border-[#B6D894] hover:shadow-elevated transition-all duration-150 shadow-soft group flex flex-col justify-between gap-3 cursor-pointer"
                >
                  <div className={`w-9 h-9 rounded-lg border flex items-center justify-center ${action.accent}`}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="text-sm font-semibold text-[#202735] group-hover:text-[#35415A] transition-colors flex items-center justify-between gap-1">
                      <span className="leading-snug">{action.title}</span>
                      <ArrowRight className="w-3.5 h-3.5 opacity-0 group-hover:opacity-100 text-[#35415A] transition-opacity shrink-0" />
                    </div>
                    <p className="text-xs text-[#737D8C] mt-1 leading-relaxed">{action.desc}</p>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      </Reveal>

      {/* Recently Uploaded Papers + Activity */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Reveal delayMs={80} className="lg:col-span-2 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[#202735] flex items-center gap-2">
              Recently Uploaded Papers
              {count !== null && (
                <span className="text-xs font-mono text-[#737D8C] tabular-nums">({count})</span>
              )}
            </h2>
            {(count ?? 0) > 0 && (
              <Link
                to="/papers"
                className="text-xs font-medium text-[#35415A] hover:text-[#202735] inline-flex items-center gap-1"
              >
                Open library <ArrowRight className="w-3 h-3" />
              </Link>
            )}
          </div>

          {status === 'loading' && (
            <div className="space-y-3">
              <PaperCardSkeleton />
              <PaperCardSkeleton />
            </div>
          )}

          {status === 'error' && (
            <div
              role="alert"
              className="flex items-start justify-between gap-3 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4"
            >
              <div className="flex items-start gap-2.5 text-sm text-[#9B3B42]">
                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                <div>
                  <div className="font-medium">Couldn’t load your papers</div>
                  <div className="text-xs mt-0.5 opacity-90">{error}</div>
                </div>
              </div>
              <Button variant="outline" size="sm" onClick={() => void refresh()}>
                Retry
              </Button>
            </div>
          )}

          {isEmpty && (
            <Card className="text-center py-12 space-y-3">
              <div className="w-11 h-11 mx-auto rounded-xl bg-[#F5F6F8] border border-[#E3E7ED] flex items-center justify-center text-[#35415A]">
                <FileText className="w-5 h-5" />
              </div>
              <h3 className="text-base font-semibold font-serif text-[#202735]">No research papers yet</h3>
              <p className="text-sm text-[#737D8C] max-w-sm mx-auto">
                Upload PDF papers to build your private library, generate structured summaries, and synthesize literature reviews.
              </p>
              <Button variant="primary" size="md" leftIcon={<Plus className="w-4 h-4" />} onClick={() => navigate('/upload')}>
                Upload Research Papers
              </Button>
            </Card>
          )}

          {status === 'ready' && recent.length > 0 && (
            <div className="divide-y divide-[#E3E7ED] rounded-xl border border-[#E3E7ED] bg-white shadow-soft overflow-hidden">
              {recent.map((paper) => (
                <div
                  key={paper.id}
                  className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-4 py-3.5 hover:bg-[#F5F6F8]/80 transition-colors"
                >
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-semibold text-[#202735] truncate" title={paper.title}>
                      {paper.title}
                    </div>
                    <div className="mt-1 text-xs text-[#737D8C] flex flex-wrap items-center gap-x-2 gap-y-0.5">
                      {paper.authors.length > 0 && (
                        <>
                          <span className="truncate max-w-[14rem]">{paper.authors.slice(0, 2).join(', ')}{paper.authors.length > 2 ? ' et al.' : ''}</span>
                          <span aria-hidden="true">·</span>
                        </>
                      )}
                      <span>{paper.year}</span>
                      <span aria-hidden="true">·</span>
                      <span>{paper.uploadedAt ? formatDate(paper.uploadedAt) : '—'}</span>
                      <span aria-hidden="true">·</span>
                      <span>{formatBytes(paper.sizeBytes)}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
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
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => navigate(`/papers?paper=${encodeURIComponent(paper.id)}`)}
                    >
                      View
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      leftIcon={<Sparkles className="w-3.5 h-3.5 text-[#B6D894]" />}
                      onClick={() => navigate(`/summarizer?paper=${encodeURIComponent(paper.id)}`)}
                    >
                      Summarize
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Reveal>

        {/* Recent Research Activity */}
        <Reveal delayMs={120} className="space-y-3">
          <h2 className="text-sm font-semibold text-[#202735]">Recent Research Activity</h2>
          <Card className="p-4">
            {!stats?.recentActivity || stats.recentActivity.length === 0 ? (
              <div className="py-8 text-center text-xs text-[#737D8C] space-y-2">
                <Clock className="w-5 h-5 mx-auto text-[#737D8C]" />
                <p>No recorded activity yet. Upload or summarize a paper to begin.</p>
              </div>
            ) : (
              <ul className="space-y-3">
                {stats.recentActivity.map((act, idx) => (
                  <li key={`${act.kind}-${act.id}-${idx}`} className="flex items-start gap-2.5 text-xs">
                    <span className="mt-1 shrink-0">
                      {act.status === 'completed' || act.status === 'Analyzed' ? (
                        <CheckCircle2 className="w-3.5 h-3.5 text-[#3E6B47]" />
                      ) : (
                        <Clock className="w-3.5 h-3.5 text-[#35415A]" />
                      )}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="font-medium text-[#202735] truncate" title={act.label}>
                        {act.label}
                      </div>
                      <div className="text-[11px] text-[#737D8C] capitalize">
                        {act.kind} · {act.status}
                        {act.ts ? ` · ${formatDate(act.ts)}` : ''}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </Reveal>
      </div>
    </div>
  );
};

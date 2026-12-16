import React, { useCallback, useEffect, useState } from 'react';
import {
  BookOpen,
  Clock,
  Edit3,
  ExternalLink,
  GitCompare,
  Lightbulb,
  Loader2,
  RefreshCw,
  Trash2,
  XCircle,
} from 'lucide-react';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';
import { Card } from '../common/Card';
import { useToast } from '../../context/ToastContext';
import { api } from '../../lib/api';
import { formatDate } from '../../lib/utils';
import { StudioHistoryItem } from '../../types';

interface StudioHistoryPanelProps {
  onOpenReview: (jobId: string) => void;
  onOpenComparison: (jobId: string) => void;
  onOpenGapReport: (reportId: string) => void;
  refreshSignal?: number;
}

const KIND_META: Record<StudioHistoryItem['kind'], { label: string; icon: React.ElementType }> = {
  review: { label: 'Literature Review', icon: BookOpen },
  comparison: { label: 'Comparison', icon: GitCompare },
  gaps: { label: 'Research Gaps', icon: Lightbulb },
};

const STATUS_BADGE: Record<StudioHistoryItem['status'], 'success' | 'danger' | 'warning' | 'neutral'> = {
  completed: 'success',
  failed: 'danger',
  cancelled: 'warning',
  queued: 'neutral',
  processing: 'warning',
  running: 'warning',
};

export const StudioHistoryPanel: React.FC<StudioHistoryPanelProps> = ({
  onOpenReview,
  onOpenComparison,
  onOpenGapReport,
  refreshSignal = 0,
}) => {
  const { showToast } = useToast();
  const [items, setItems] = useState<StudioHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');

  const load = useCallback(() => {
    setLoading(true);
    api
      .getStudioHistory()
      .then(setItems)
      .catch(() => setItems([]))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshSignal]);

  const handleOpen = (item: StudioHistoryItem) => {
    if (item.kind === 'review') onOpenReview(item.id);
    else if (item.kind === 'comparison') onOpenComparison(item.id);
    else onOpenGapReport(item.id);
  };

  const handleCancel = async (item: StudioHistoryItem) => {
    try {
      if (item.kind === 'review') await api.cancelReviewJob(item.id);
      else if (item.kind === 'comparison') await api.cancelComparisonJob(item.id);
      else await api.cancelGapJob(item.id);
      showToast('Job cancelled', 'info');
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not cancel job', 'error');
    }
  };

  const handleRetry = async (item: StudioHistoryItem) => {
    try {
      if (item.kind === 'review') {
        const retried = await api.retryReviewJob(item.id);
        onOpenReview(retried.id);
      } else if (item.kind === 'comparison') {
        const retried = await api.retryComparisonJob(item.id);
        onOpenComparison(retried.id);
      } else {
        const retried = await api.retryGapJob(item.id);
        onOpenGapReport(retried.id);
      }
      showToast('Retry started', 'info');
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Retry failed', 'error');
    }
  };

  const handleSaveRename = async (item: StudioHistoryItem) => {
    const clean = renameValue.trim();
    if (!clean) return;
    try {
      if (item.kind === 'review') await api.updateReviewReport(item.id, { title: clean });
      else if (item.kind === 'comparison') await api.renameComparisonJob(item.id, clean);
      else await api.editGapReport(item.id, { title: clean });
      setRenamingId(null);
      showToast('Report renamed', 'success');
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not rename report', 'error');
    }
  };

  const handleDelete = async (item: StudioHistoryItem) => {
    try {
      if (item.kind === 'review') await api.deleteReviewJob(item.id);
      else if (item.kind === 'comparison') await api.deleteComparisonJob(item.id);
      else await api.deleteGapReport(item.id);
      showToast('Report deleted from history', 'success');
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not delete report', 'error');
    }
  };

  return (
    <Card className="space-y-4">
      <div className="flex items-center justify-between gap-2 border-b border-[#E3E7ED] pb-3">
        <div>
          <h2 className="text-base font-semibold font-serif text-[#202735] flex items-center gap-2">
            <Clock className="w-4 h-4 text-[#35415A]" /> Research History
          </h2>
          <p className="text-xs text-[#737D8C]">
            Reopen, rename, retry, cancel, export, or delete generated reviews, comparisons, and research-gap reports.
          </p>
        </div>
        <Button size="sm" variant="ghost" onClick={load} leftIcon={<RefreshCw className="w-3.5 h-3.5" />}>
          Refresh
        </Button>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-8 justify-center text-xs text-[#737D8C]">
          <Loader2 className="w-4 h-4 animate-spin" /> Loading Research History…
        </div>
      ) : items.length === 0 ? (
        <p className="text-xs text-[#737D8C] py-6 text-center">
          No generated reviews, comparisons, or research-gap reports saved yet.
        </p>
      ) : (
        <div className="space-y-2.5">
          {items.map((item) => {
            const meta = KIND_META[item.kind];
            const Icon = meta.icon;
            const active = item.status === 'queued' || item.status === 'processing' || item.status === 'running';
            return (
              <div
                key={`${item.kind}-${item.id}`}
                className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 rounded-xl bg-[#F5F6F8] border border-[#E3E7ED]"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="accent" size="sm">
                      <Icon className="w-3 h-3" /> {meta.label}
                    </Badge>
                    <Badge variant={STATUS_BADGE[item.status]} size="sm">
                      {item.status === 'running' ? 'processing' : item.status}
                    </Badge>
                    <span className="text-[11px] font-mono text-[#737D8C]">
                      Created {formatDate(item.createdAt)}
                      {item.completedAt ? ` · Done ${formatDate(item.completedAt)}` : ''}
                    </span>
                  </div>

                  {renamingId === item.id ? (
                    <div className="flex items-center gap-2 pt-1">
                      <input
                        type="text"
                        value={renameValue}
                        onChange={(e) => setRenameValue(e.target.value)}
                        className="flex-1 rounded-lg border border-[#B6D894] bg-white px-2.5 py-1 text-xs text-[#202735]"
                      />
                      <Button size="sm" variant="primary" onClick={() => handleSaveRename(item)}>
                        Save
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setRenamingId(null)}>
                        Cancel
                      </Button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleOpen(item)}
                      className="text-sm font-semibold text-[#202735] hover:text-[#35415A] text-left truncate block max-w-full cursor-pointer"
                    >
                      {item.title}
                    </button>
                  )}

                  {item.paperTitles.length > 0 && (
                    <p className="text-[11px] text-[#737D8C] truncate">
                      Sources ({item.paperTitles.length}): {item.paperTitles.join(' · ')}
                    </p>
                  )}
                  {item.error && <p className="text-[11px] text-[#9B3B42]">{item.error}</p>}
                </div>

                <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                  <Button size="sm" variant="outline" onClick={() => handleOpen(item)} leftIcon={<ExternalLink className="w-3 h-3" />}>
                    Open
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setRenamingId(item.id);
                      setRenameValue(item.title);
                    }}
                    title="Rename report"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                  </Button>
                  {active && (
                    <Button size="sm" variant="outline" onClick={() => handleCancel(item)} leftIcon={<XCircle className="w-3.5 h-3.5" />}>
                      Cancel
                    </Button>
                  )}
                  {(item.status === 'failed' || item.status === 'cancelled') && (
                    <Button size="sm" variant="outline" onClick={() => handleRetry(item)} leftIcon={<RefreshCw className="w-3.5 h-3.5" />}>
                      Retry
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => handleDelete(item)}
                    title="Delete report"
                    className="text-[#737D8C] hover:text-[#B34852]"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
};

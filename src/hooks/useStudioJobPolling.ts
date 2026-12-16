import { useCallback, useEffect, useRef, useState } from 'react';

export interface StudioPollableJob {
  id: string;
  status: string;
  createdAt?: string;
}

interface UseStudioJobPollingOptions<T extends StudioPollableJob> {
  job: T | null;
  fetcher: (jobId: string) => Promise<T>;
  onUpdate: (updated: T) => void;
  onTerminal?: (updated: T) => void;
  onConnectionLost?: (message: string) => void;
  intervalMs?: number;
  maxConsecutiveErrors?: number;
}

const ACTIVE_STATUSES = new Set(['queued', 'processing', 'running']);
const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled']);

/**
 * Resilient background-job poller for PaperPilot Studio workspaces:
 * - Retries transient network/server errors instead of stopping on the first failure
 * - Polls immediately when the browser tab becomes visible or regains focus/network
 * - Tracks live elapsed seconds from job creation for responsive progress feedback
 */
export function useStudioJobPolling<T extends StudioPollableJob>({
  job,
  fetcher,
  onUpdate,
  onTerminal,
  onConnectionLost,
  intervalMs = 1500,
  maxConsecutiveErrors = 12,
}: UseStudioJobPollingOptions<T>) {
  const [pollWarning, setPollWarning] = useState<string | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  const fetcherRef = useRef(fetcher);
  const onUpdateRef = useRef(onUpdate);
  const onTerminalRef = useRef(onTerminal);
  const onLostRef = useRef(onConnectionLost);

  useEffect(() => {
    fetcherRef.current = fetcher;
    onUpdateRef.current = onUpdate;
    onTerminalRef.current = onTerminal;
    onLostRef.current = onConnectionLost;
  }, [fetcher, onUpdate, onTerminal, onConnectionLost]);

  const jobId = job?.id;
  const status = job?.status;
  const createdAt = job?.createdAt;
  const isActive = Boolean(jobId && status && ACTIVE_STATUSES.has(status));

  useEffect(() => {
    if (!isActive) {
      return;
    }
    const startMs = createdAt ? Date.parse(createdAt) : Date.now();
    const validStart = Number.isFinite(startMs) ? startMs : Date.now();
    const id = window.setInterval(() => {
      setElapsedSeconds(Math.max(0, Math.floor((Date.now() - validStart) / 1000)));
    }, 1000);
    return () => {
      window.clearInterval(id);
      setElapsedSeconds(0);
    };
  }, [isActive, jobId, createdAt]);

  const manualPollRef = useRef<() => void>(() => undefined);

  useEffect(() => {
    if (!jobId || !status || !ACTIVE_STATUSES.has(status)) {
      return;
    }

    let cancelled = false;
    let timerId: number | undefined;
    let inFlight = false;
    let consecutiveErrors = 0;

    const scheduleNext = (delay: number) => {
      if (cancelled) return;
      if (timerId !== undefined) window.clearTimeout(timerId);
      timerId = window.setTimeout(() => void runPoll(false), delay);
    };

    const runPoll = async (forceWhenHidden = false) => {
      if (cancelled || inFlight) return;
      if (!forceWhenHidden && typeof document !== 'undefined' && document.hidden) {
        scheduleNext(intervalMs);
        return;
      }
      inFlight = true;
      try {
        const updated = await fetcherRef.current(jobId);
        if (cancelled) return;
        consecutiveErrors = 0;
        setPollWarning(null);
        onUpdateRef.current(updated);
        if (TERMINAL_STATUSES.has(updated.status)) {
          onTerminalRef.current?.(updated);
          return;
        }
        scheduleNext(intervalMs);
      } catch (err) {
        if (cancelled) return;
        consecutiveErrors += 1;
        const msg = err instanceof Error ? err.message : 'Status check failed';
        if (consecutiveErrors >= maxConsecutiveErrors) {
          setPollWarning(`Lost connection while tracking job (${msg}). Click Refresh Status to check.`);
          onLostRef.current?.(`Could not reach PaperPilot to refresh job status (${msg}).`);
          return;
        }
        setPollWarning(`Connection interrupted; retrying status check (${consecutiveErrors}/${maxConsecutiveErrors})…`);
        const backoffMs = Math.min(8000, intervalMs * Math.min(4, consecutiveErrors + 1));
        scheduleNext(backoffMs);
      } finally {
        inFlight = false;
      }
    };

    manualPollRef.current = () => {
      consecutiveErrors = 0;
      void runPoll(true);
    };

    const handleWakeup = () => {
      if (typeof document !== 'undefined' && document.hidden) return;
      void runPoll(true);
    };

    scheduleNext(intervalMs);
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', handleWakeup);
    if (typeof window !== 'undefined') {
      window.addEventListener('focus', handleWakeup);
      window.addEventListener('online', handleWakeup);
    }

    return () => {
      cancelled = true;
      if (timerId !== undefined) window.clearTimeout(timerId);
      manualPollRef.current = () => undefined;
      if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', handleWakeup);
      if (typeof window !== 'undefined') {
        window.removeEventListener('focus', handleWakeup);
        window.removeEventListener('online', handleWakeup);
      }
    };
  }, [jobId, status, intervalMs, maxConsecutiveErrors]);

  const pollNow = useCallback(() => {
    manualPollRef.current();
  }, []);

  return { elapsedSeconds, pollWarning, pollNow };
}

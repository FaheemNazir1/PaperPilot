/**
 * PaperPilot API client.
 *
 * Talks to the FastAPI backend with the signed-in user's Firebase ID token.
 * Failures are thrown as ApiError so the UI can show them; this client never
 * substitutes mock or demo data for a user's own library.
 */

import { auth } from './firebase';
import {
  Paper,
  PaperSummary,
  StructuredPaperSummary,
  DocumentContentPreview,
  UploadResult,
  LibraryStats,
  AnalyzeResult,
  GenerateReviewResponse,
  ModelStatus,
  ChatReply,
  ReviewJob,
  ComparisonJob,
  GapReportJob,
  StudioHistoryItem,
  ChatSession,
  ChatSessionSummary,
  AdminDiagnostics,
  ResearchGapsAggregate,
  HealthStatus,
  GuestSessionState,
  AuthUserProfile,
} from '../types';

const isLocalhost =
  typeof window !== 'undefined' &&
  (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1');

const API_PREFIX = '/api/v1';

function withApiPrefix(url: string): string {
  const trimmed = url.trim().replace(/\/+$/, '');
  return trimmed.endsWith(API_PREFIX) ? trimmed : `${trimmed}${API_PREFIX}`;
}

const configuredUrl = import.meta.env.VITE_API_URL as string | undefined;
const API_ORIGIN = configuredUrl?.trim()
  ? configuredUrl.trim().replace(/\/api\/v1\/?$/, '').replace(/\/+$/, '')
  : isLocalhost
    ? 'http://127.0.0.1:8000'
    : '';
const API_BASE_URL = configuredUrl?.trim()
  ? withApiPrefix(configuredUrl)
  : isLocalhost
    ? `http://127.0.0.1:8000${API_PREFIX}`
    : null;

export const MAX_UPLOAD_MB = Number(import.meta.env.VITE_MAX_UPLOAD_MB) || 25;

export class ApiError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function baseUrl(): string {
  if (!API_BASE_URL) {
    throw new ApiError('PaperPilot API is not configured (VITE_API_URL is not set).');
  }
  return API_BASE_URL;
}

async function getAuthHeaders(forceRefresh = false): Promise<Record<string, string>> {
  const headers: Record<string, string> = {};
  try {
    if (typeof auth.authStateReady === 'function') {
      await auth.authStateReady();
    }
    if (auth.currentUser) {
      const token = await auth.currentUser.getIdToken(forceRefresh);
      if (token) headers['Authorization'] = `Bearer ${token}`;
    }
  } catch (err) {
    console.warn('Failed to retrieve Firebase ID token:', err);
  }
  return headers;
}

async function authFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const url = `${baseUrl()}${path}`;
  const send = async (forceRefresh: boolean) =>
    fetch(url, {
      ...options,
      headers: { ...(await getAuthHeaders(forceRefresh)), ...(options.headers || {}) },
    });

  try {
    let res = await send(false);
    if (res.status === 401 && auth.currentUser) res = await send(true);
    return res;
  } catch {
    throw new ApiError('Could not reach the PaperPilot server. Check your connection and try again.');
  }
}

const GUEST_TOKEN_KEY = 'pp_guest_token';

export function getStoredGuestToken(): string | null {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(GUEST_TOKEN_KEY) : null;
  } catch {
    return null;
  }
}

function storeGuestToken(token?: string | null): void {
  try {
    if (typeof sessionStorage === 'undefined') return;
    if (token) sessionStorage.setItem(GUEST_TOKEN_KEY, token);
  } catch {
    /* ignore storage limits */
  }
}

async function guestFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const url = `${baseUrl()}${path}`;
  const tok = getStoredGuestToken();
  const headers: Record<string, string> = {
    ...(options.headers ? (options.headers as Record<string, string>) : {}),
  };
  if (tok && !headers['X-Guest-Token']) headers['X-Guest-Token'] = tok;
  try {
    return await fetch(url, {
      ...options,
      credentials: 'include',
      headers,
    });
  } catch {
    throw new ApiError('Could not reach the PaperPilot server. Check your connection and try again.');
  }
}

async function errorFrom(res: Response, fallback: string): Promise<ApiError> {
  let detail = '';
  try {
    const body = await res.json();
    if (typeof body?.detail === 'string') detail = body.detail;
  } catch {
    /* non-JSON error body */
  }
  if (res.status === 401) return new ApiError(detail || 'Your session has expired. Please sign in again.', 401);
  return new ApiError(detail || `${fallback} (HTTP ${res.status}).`, res.status);
}

// Lightweight client-side response cache & in-flight request deduplication
const DEFAULT_CACHE_TTL_MS = 20_000;
const responseCache = new Map<string, { expiresAt: number; data: unknown }>();
const inflightRequests = new Map<string, Promise<unknown>>();

export function clearApiCache(prefix?: string): void {
  if (!prefix) {
    responseCache.clear();
    inflightRequests.clear();
    return;
  }
  for (const key of responseCache.keys()) {
    if (key.includes(prefix)) responseCache.delete(key);
  }
  for (const key of inflightRequests.keys()) {
    if (key.includes(prefix)) inflightRequests.delete(key);
  }
}

async function cachedGet<T>(key: string, fetcher: () => Promise<T>, ttlMs = DEFAULT_CACHE_TTL_MS): Promise<T> {
  const uid = auth.currentUser?.uid || 'anon';
  const cacheKey = `${uid}:${key}`;
  const now = Date.now();
  const cached = responseCache.get(cacheKey);
  if (cached && cached.expiresAt > now) {
    return cached.data as T;
  }
  const existing = inflightRequests.get(cacheKey);
  if (existing) {
    return existing as Promise<T>;
  }
  const promise = fetcher()
    .then((data) => {
      responseCache.set(cacheKey, { expiresAt: Date.now() + ttlMs, data });
      return data;
    })
    .finally(() => {
      inflightRequests.delete(cacheKey);
    });
  inflightRequests.set(cacheKey, promise);
  return promise;
}

export const api = {
  async getHealth(): Promise<HealthStatus> {
    return cachedGet('health', async () => {
      const res = await fetch(`${API_ORIGIN}/api/health`);
      if (!res.ok) throw await errorFrom(res, 'Could not fetch API health');
      return res.json();
    }, 30_000);
  },

  async getPapers(includeDemo = false, forceRefresh = false): Promise<Paper[]> {
    const key = `papers:${includeDemo ? 'all' : 'mine'}`;
    if (forceRefresh) clearApiCache('papers:');
    return cachedGet(key, async () => {
      const res = await authFetch(`/papers${includeDemo ? '?include_demo=true' : ''}`);
      if (!res.ok) throw await errorFrom(res, 'Could not load papers');
      const data = await res.json();
      if (!Array.isArray(data)) throw new ApiError('The server returned an unexpected response.');
      return data;
    });
  },

  async getDemoPapers(): Promise<Paper[]> {
    const all = await api.getPapers(true);
    return all.filter((p) => p.is_demo);
  },

  async getPaperById(id: string): Promise<Paper | undefined> {
    const res = await authFetch(`/papers/${encodeURIComponent(id)}`);
    if (res.status === 404) return undefined;
    if (!res.ok) throw await errorFrom(res, 'Could not load paper');
    return res.json();
  },

  async uploadPapers(
    files: File[],
    deduplicate = true,
  ): Promise<{ items: UploadResult[]; papers: Paper[]; existingPapers: Paper[] }> {
    const formData = new FormData();
    files.forEach((file) => formData.append('files', file));
    const res = await authFetch(`/papers/upload?deduplicate=${deduplicate ? 'true' : 'false'}`, {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) throw await errorFrom(res, 'Upload failed');
    const data = await res.json();
    if (!Array.isArray(data?.items)) throw new ApiError('The server returned an unexpected response.');

    const rawPapers: Paper[] = Array.isArray(data.papers) ? data.papers : [];
    const existingPapers: Paper[] = Array.isArray(data.existingPapers) ? data.existingPapers : [];
    const paperById = new Map<string, Paper>(
      [...rawPapers, ...existingPapers].filter((p) => p && p.id).map((p) => [p.id, p]),
    );

    const validatedItems: UploadResult[] = (data.items as UploadResult[]).map((item) => {
      if (item.status === 'uploaded') {
        const pid = item.paperId || item.paper?.id;
        const storedPaper = pid ? paperById.get(pid) || item.paper : undefined;
        if (!pid || !storedPaper?.id) {
          return {
            ...item,
            status: 'error',
            error: 'Server response was incomplete (missing stored paper ID).',
          };
        }
        return { ...item, paperId: pid, paper: storedPaper };
      }
      if (item.status === 'duplicate') {
        const pid = item.paperId || item.paper?.id;
        const existingPaper = pid ? paperById.get(pid) || item.paper : undefined;
        if (!pid) {
          return {
            ...item,
            status: 'error',
            error: 'Duplicate reported without an accessible library paper ID.',
          };
        }
        return { ...item, paperId: pid, paper: existingPaper };
      }
      return item;
    });

    const validUploadedIds = new Set(
      validatedItems.filter((i) => i.status === 'uploaded' && i.paperId).map((i) => i.paperId!),
    );
    const papers = rawPapers.filter((p) => p && validUploadedIds.has(p.id));

    clearApiCache();
    return { items: validatedItems, papers, existingPapers };
  },

  async deletePaper(paperId: string): Promise<void> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}`, { method: 'DELETE' });
    if (!res.ok) throw await errorFrom(res, 'Could not delete paper');
    clearApiCache();
  },

  async getPaperPdf(paperId: string): Promise<Blob> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/pdf`);
    if (res.status === 404) {
      throw new ApiError('The original PDF is not available. It may have been removed from the server.', 404);
    }
    if (!res.ok) throw await errorFrom(res, 'Could not load the PDF');
    return res.blob();
  },

  async downloadPaperFile(paperId: string): Promise<{ blob: Blob; filename?: string }> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/download`);
    if (res.status === 404) {
      throw new ApiError('The original document is no longer available on the server.', 404);
    }
    if (!res.ok) throw await errorFrom(res, 'Could not download document');
    const disp = res.headers.get('Content-Disposition') || '';
    const match = disp.match(/filename="?([^"]+)"?/i);
    return { blob: await res.blob(), filename: match?.[1] };
  },

  async getDocumentContent(paperId: string): Promise<DocumentContentPreview> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/content`);
    if (!res.ok) throw await errorFrom(res, 'Could not load document preview');
    return res.json();
  },

  async summarizePaper(paperId: string): Promise<PaperSummary> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/summary`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not generate a summary');
    return res.json();
  },

  async listStructuredSummaries(): Promise<StructuredPaperSummary[]> {
    const res = await authFetch('/papers/summaries');
    if (!res.ok) throw await errorFrom(res, 'Could not load summaries');
    return res.json();
  },

  async getStructuredSummary(paperId: string): Promise<StructuredPaperSummary | null> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/structured-summary`);
    if (res.status === 404) return null;
    if (!res.ok) throw await errorFrom(res, 'Could not load structured summary');
    return res.json();
  },

  async generateStructuredSummary(paperId: string): Promise<StructuredPaperSummary> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/summarize`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not generate structured summary');
    clearApiCache();
    return res.json();
  },

  async chat(
    message: string,
    paperIds: string[] | undefined,
    history: { role: 'user' | 'assistant'; content: string }[],
    sessionId?: string,
  ): Promise<ChatReply> {
    const res = await authFetch('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, paper_ids: paperIds, history, session_id: sessionId }),
    });
    if (!res.ok) throw await errorFrom(res, 'The Research Mentor could not answer');
    return res.json();
  },

  async chatStream(
    message: string,
    paperIds: string[] | undefined,
    history: { role: 'user' | 'assistant'; content: string }[],
    callbacks: {
      onStatus?: (stage: string) => void;
      onDelta: (chunk: string) => void;
      onDone: (reply: ChatReply) => void;
    },
    sessionId?: string,
    signal?: AbortSignal,
  ): Promise<void> {
    const res = await authFetch('/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, paper_ids: paperIds, history, session_id: sessionId }),
      signal,
    });
    if (!res.ok) throw await errorFrom(res, 'The Research Mentor could not answer');
    if (!res.body) {
      const reply = (await res.json()) as ChatReply;
      callbacks.onDone(reply);
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let gotDone = false;

    const handleBlock = (block: string) => {
      const lines = block.split(/\r?\n/);
      let eventType = 'message';
      const dataLines: string[] = [];
      for (const line of lines) {
        if (line.startsWith('event:')) eventType = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
      }
      if (dataLines.length === 0) return;
      const payload = JSON.parse(dataLines.join('\n'));
      if (eventType === 'status' && typeof payload?.stage === 'string') {
        callbacks.onStatus?.(payload.stage);
      } else if (eventType === 'delta' && typeof payload?.text === 'string') {
        callbacks.onDelta(payload.text);
      } else if (eventType === 'done') {
        gotDone = true;
        callbacks.onDone(payload as ChatReply);
      } else if (eventType === 'error') {
        throw new ApiError(payload?.detail || 'Research Mentor failed', payload?.statusCode);
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() ?? '';
      for (const blk of blocks) {
        if (blk.trim()) handleBlock(blk);
      }
      if (done) break;
    }
    if (buffer.trim()) handleBlock(buffer);
    if (!gotDone) {
      throw new ApiError('Stream closed before completion.');
    }
  },

  async getLibraryStats(): Promise<LibraryStats> {
    return cachedGet('stats', async () => {
      const res = await authFetch('/stats');
      if (!res.ok) throw await errorFrom(res, 'Could not load library stats');
      return res.json();
    }, 15_000);
  },

  async analyzePaper(paperId: string): Promise<AnalyzeResult> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/analyze`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not analyze paper');
    return res.json();
  },

  async updateAbstract(paperId: string, abstract: string): Promise<{ paper_id: string; abstract: string }> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/abstract`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ abstract }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not update abstract');
    return res.json();
  },

  async generateReview(
    queryPaperId: string,
    referencePaperIds: string[],
    maxNewTokens = 512,
  ): Promise<GenerateReviewResponse> {
    const res = await authFetch('/review/related-work', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query_paper_id: queryPaperId,
        reference_paper_ids: referencePaperIds,
        max_new_tokens: maxNewTokens,
      }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not generate review');
    return res.json();
  },

  async getModelStatus(): Promise<ModelStatus> {
    const res = await authFetch('/review/status');
    if (!res.ok) throw await errorFrom(res, 'Could not fetch model status');
    return res.json();
  },

  async startGeneralReview(paperIds: string[], topic: string, instructions: string): Promise<ReviewJob> {
    const res = await authFetch('/studio/reviews', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paper_ids: paperIds, topic, instructions }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not start literature review generation');
    clearApiCache();
    return res.json();
  },

  async listReviewJobs(): Promise<ReviewJob[]> {
    return cachedGet('studio:reviews', async () => {
      const res = await authFetch('/studio/reviews');
      if (!res.ok) throw await errorFrom(res, 'Could not load review history');
      return res.json();
    }, 10_000);
  },

  async getReviewJob(jobId: string): Promise<ReviewJob> {
    const res = await authFetch(`/studio/reviews/${encodeURIComponent(jobId)}`, { cache: 'no-store' });
    if (!res.ok) throw await errorFrom(res, 'Could not load review job');
    return res.json();
  },

  async startComparison(paperIds: string[], objective: string, criteria: string[]): Promise<ComparisonJob> {
    const res = await authFetch('/studio/comparisons', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paper_ids: paperIds, objective, criteria }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not start comparative analysis');
    clearApiCache();
    return res.json();
  },

  async listComparisonJobs(): Promise<ComparisonJob[]> {
    return cachedGet('studio:comparisons', async () => {
      const res = await authFetch('/studio/comparisons');
      if (!res.ok) throw await errorFrom(res, 'Could not load comparison history');
      return res.json();
    }, 10_000);
  },

  async getComparisonJob(jobId: string): Promise<ComparisonJob> {
    const res = await authFetch(`/studio/comparisons/${encodeURIComponent(jobId)}`, { cache: 'no-store' });
    if (!res.ok) throw await errorFrom(res, 'Could not load comparison job');
    return res.json();
  },

  async getResearchGaps(): Promise<ResearchGapsAggregate> {
    return cachedGet('studio:gaps', async () => {
      const res = await authFetch('/studio/research-gaps');
      if (!res.ok) throw await errorFrom(res, 'Could not load research gaps');
      return res.json();
    }, 15_000);
  },

  async synthesizeResearchGaps(refresh = false): Promise<ResearchGapsAggregate> {
    const res = await authFetch(`/studio/research-gaps/synthesize${refresh ? '?refresh=true' : ''}`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not synthesize research gaps');
    clearApiCache();
    return res.json();
  },

  async exportDocx(payload: {
    kind: string;
    title: string;
    subtitle?: string;
    topic?: string;
    selectedPapers?: string[];
    generatedAt?: string;
    sections: { title: string; content: string }[];
    table?: { headers: string[]; rows: string[][] } | null;
    references?: (string | { text: string })[];
    filename: string;
  }): Promise<Blob> {
    const res = await authFetch('/studio/export/docx', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not export DOCX document');
    return res.blob();
  },

  async exportPdf(payload: {
    kind: string;
    title: string;
    subtitle?: string;
    topic?: string;
    selectedPapers?: string[];
    generatedAt?: string;
    sections: { title: string; content: string }[];
    table?: { headers: string[]; rows: string[][] } | null;
    references?: (string | { text: string })[];
    filename: string;
  }): Promise<Blob> {
    const res = await authFetch('/studio/export/pdf', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not export PDF document');
    return res.blob();
  },

  // Studio Research History & Job Lifecycle (Cancel / Retry / Edit / Rename / Delete)
  async getStudioHistory(): Promise<StudioHistoryItem[]> {
    const res = await authFetch('/studio/history');
    if (!res.ok) throw await errorFrom(res, 'Could not load research history');
    return res.json();
  },

  async cancelReviewJob(jobId: string): Promise<ReviewJob> {
    const res = await authFetch(`/studio/reviews/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not cancel review job');
    clearApiCache();
    return res.json();
  },

  async retryReviewJob(jobId: string): Promise<ReviewJob> {
    const res = await authFetch(`/studio/reviews/${encodeURIComponent(jobId)}/retry`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not retry review job');
    clearApiCache();
    return res.json();
  },

  async updateReviewReport(
    jobId: string,
    payload: { title?: string; sections?: { id: string; title: string; content: string }[] },
  ): Promise<ReviewJob> {
    const res = await authFetch(`/studio/reviews/${encodeURIComponent(jobId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not save report changes');
    clearApiCache();
    return res.json();
  },

  async deleteReviewJob(jobId: string): Promise<void> {
    const res = await authFetch(`/studio/reviews/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
    if (!res.ok) throw await errorFrom(res, 'Could not delete literature review');
    clearApiCache();
  },

  async cancelComparisonJob(jobId: string): Promise<ComparisonJob> {
    const res = await authFetch(`/studio/comparisons/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not cancel comparison job');
    clearApiCache();
    return res.json();
  },

  async retryComparisonJob(jobId: string): Promise<ComparisonJob> {
    const res = await authFetch(`/studio/comparisons/${encodeURIComponent(jobId)}/retry`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not retry comparison job');
    clearApiCache();
    return res.json();
  },

  async renameComparisonJob(jobId: string, title: string): Promise<ComparisonJob> {
    const res = await authFetch(`/studio/comparisons/${encodeURIComponent(jobId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not rename comparison');
    clearApiCache();
    return res.json();
  },

  async deleteComparisonJob(jobId: string): Promise<void> {
    const res = await authFetch(`/studio/comparisons/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
    if (!res.ok) throw await errorFrom(res, 'Could not delete comparison');
    clearApiCache();
  },

  async startGapJob(force = false): Promise<GapReportJob> {
    const res = await authFetch('/studio/gap-jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ force }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not start research gap job');
    clearApiCache();
    return res.json();
  },

  async getGapReport(reportId: string): Promise<GapReportJob> {
    const res = await authFetch(`/studio/gap-reports/${encodeURIComponent(reportId)}`, { cache: 'no-store' });
    if (!res.ok) throw await errorFrom(res, 'Could not load gap report');
    return res.json();
  },

  async cancelGapJob(reportId: string): Promise<GapReportJob> {
    const res = await authFetch(`/studio/gap-jobs/${encodeURIComponent(reportId)}/cancel`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not cancel gap synthesis');
    clearApiCache();
    return res.json();
  },

  async retryGapJob(reportId: string): Promise<GapReportJob> {
    const res = await authFetch(`/studio/gap-jobs/${encodeURIComponent(reportId)}/retry`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not retry gap synthesis');
    clearApiCache();
    return res.json();
  },

  async editGapReport(reportId: string, payload: { title?: string; synthesis?: string }): Promise<GapReportJob> {
    const res = await authFetch(`/studio/gap-reports/${encodeURIComponent(reportId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not update gap report');
    clearApiCache();
    return res.json();
  },

  async deleteGapReport(reportId: string): Promise<void> {
    const res = await authFetch(`/studio/gap-reports/${encodeURIComponent(reportId)}`, { method: 'DELETE' });
    if (!res.ok) throw await errorFrom(res, 'Could not delete gap report');
    clearApiCache();
  },

  // Paper Pipeline Retry
  async retryPaperProcessing(paperId: string): Promise<Paper> {
    const res = await authFetch(`/papers/${encodeURIComponent(paperId)}/retry`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not retry paper processing');
    clearApiCache();
    return res.json();
  },

  // Persistent Mentor Sessions & Suggestions
  async listChatSessions(): Promise<ChatSessionSummary[]> {
    const res = await authFetch('/chat/sessions');
    if (!res.ok) throw await errorFrom(res, 'Could not load chat history');
    return res.json();
  },

  async createChatSession(paperIds: string[] = [], title = 'New Research Chat'): Promise<ChatSession> {
    const res = await authFetch('/chat/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, paper_ids: paperIds }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not create chat session');
    return res.json();
  },

  async getChatSession(sessionId: string): Promise<ChatSession> {
    const res = await authFetch(`/chat/sessions/${encodeURIComponent(sessionId)}`);
    if (!res.ok) throw await errorFrom(res, 'Could not open chat session');
    return res.json();
  },

  async clearChatSession(sessionId: string): Promise<ChatSession> {
    const res = await authFetch(`/chat/sessions/${encodeURIComponent(sessionId)}/clear`, { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not clear chat session');
    return res.json();
  },

  async deleteChatSession(sessionId: string): Promise<void> {
    const res = await authFetch(`/chat/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
    if (!res.ok) throw await errorFrom(res, 'Could not delete chat session');
  },

  async getMentorSuggestions(paperIds?: string[]): Promise<string[]> {
    const qs = paperIds && paperIds.length > 0 ? `?paper_ids=${encodeURIComponent(paperIds.join(','))}` : '';
    const res = await authFetch(`/chat/suggestions${qs}`);
    if (!res.ok) return [];
    return res.json();
  },

  // Admin Diagnostics & Backups
  async getAdminDiagnostics(): Promise<AdminDiagnostics> {
    const res = await authFetch('/admin/diagnostics');
    if (!res.ok) throw await errorFrom(res, 'Administrator access required');
    return res.json();
  },

  async triggerDatabaseBackup(): Promise<{ filename: string; sizeBytes: number; createdAt: string }> {
    const res = await authFetch('/admin/backup', { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not create database backup');
    return res.json();
  },

  // Account Profile & Username Auth Helpers
  async getAuthMe(): Promise<AuthUserProfile> {
    const res = await authFetch('/auth/me');
    if (!res.ok) throw await errorFrom(res, 'Could not verify profile');
    return res.json();
  },

  async checkUsernameAvailable(username: string): Promise<{ available: boolean; valid: boolean; message?: string }> {
    const res = await fetch(`${baseUrl()}/auth/username-available?username=${encodeURIComponent(username)}`);
    if (!res.ok) return { available: true, valid: true };
    return res.json();
  },

  async registerUserProfile(name?: string, username?: string): Promise<AuthUserProfile> {
    const res = await authFetch('/auth/register-profile', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name || null, username: username || null }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not save user profile');
    return res.json();
  },

  async verifyUsernameSignIn(username: string, password: string): Promise<{ verified: boolean; email: string }> {
    const res = await fetch(`${baseUrl()}/auth/username-signin`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });
    if (!res.ok) throw await errorFrom(res, 'Invalid username or password');
    return res.json();
  },

  // One-Time Free Guest Summarization
  async initGuestSession(): Promise<GuestSessionState> {
    const res = await guestFetch('/guest/session', { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Could not initialize guest trial');
    const data: GuestSessionState = await res.json();
    if (data.guestToken) storeGuestToken(data.guestToken);
    return data;
  },

  async getGuestSummary(): Promise<GuestSessionState> {
    const res = await guestFetch('/guest/summary');
    if (!res.ok) throw await errorFrom(res, 'Could not load guest summary');
    return res.json();
  },

  async uploadGuestPdf(file: File): Promise<GuestSessionState> {
    const form = new FormData();
    form.append('file', file);
    const res = await guestFetch('/guest/upload', { method: 'POST', body: form });
    if (!res.ok) throw await errorFrom(res, 'Could not upload PDF for guest trial');
    const data: GuestSessionState = await res.json();
    if (data.guestToken) storeGuestToken(data.guestToken);
    return data;
  },

  async summarizeGuestPdf(): Promise<GuestSessionState> {
    const res = await guestFetch('/guest/summarize', { method: 'POST' });
    if (!res.ok) throw await errorFrom(res, 'Guest summary generation failed');
    const data: GuestSessionState = await res.json();
    if (data.guestToken) storeGuestToken(data.guestToken);
    return data;
  },

  async exportGuestDocx(filename = 'paperpilot-guest-summary.docx'): Promise<Blob> {
    const res = await guestFetch('/guest/export/docx', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not export guest DOCX');
    return res.blob();
  },

  async migrateGuestToAccount(consent: boolean): Promise<{ paperId: string; alreadyExisted: boolean; paper: Paper }> {
    const tok = getStoredGuestToken();
    const res = await authFetch('/guest/migrate', {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        ...(tok ? { 'X-Guest-Token': tok } : {}),
      },
      body: JSON.stringify({ consent }),
    });
    if (!res.ok) throw await errorFrom(res, 'Could not import your guest paper');
    clearApiCache();
    return res.json();
  },
};

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { BookOpen, History, PanelLeftOpen, PanelRightOpen, Plus, Sparkles } from 'lucide-react';
import { MentorComposer } from '../components/mentor/MentorComposer';
import { MentorContextPanel } from '../components/mentor/MentorContextPanel';
import { MentorMessageList } from '../components/mentor/MentorMessageList';
import { MentorSidebar } from '../components/mentor/MentorSidebar';
import { useLibrary } from '../contexts/LibraryContext';
import { api } from '../lib/api';
import { ChatSessionSummary, MentorMessage } from '../types';

const MAX_MESSAGE_CHARS = 2000;

const SUGGESTIONS = [
  'Explain the methodology of my selected paper in simple terms',
  'What limitations does this paper acknowledge?',
  'Which datasets and evaluation metrics were used?',
  'Compare the methods used in my selected papers',
  'What research gaps do these papers suggest?',
];

export const AssistantPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const { papers, status: libraryStatus } = useLibrary();

  const [messages, setMessages] = useState<MentorMessage[]>([]);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<string[]>(SUGGESTIONS);
  const [input, setInput] = useState(() => searchParams.get('prompt') || '');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [sending, setSending] = useState(false);
  const [statusLabel, setStatusLabel] = useState<string>('');
  const [error, setError] = useState<string | null>(null);
  const [lastFailedPrompt, setLastFailedPrompt] = useState<string | null>(null);

  // Desktop collapsible panels + Mobile/Tablet overlay drawers
  const [desktopSidebarOpen, setDesktopSidebarOpen] = useState(true);
  const [desktopContextOpen, setDesktopContextOpen] = useState(true);
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [mobileContextOpen, setMobileContextOpen] = useState(false);

  const abortRef = useRef<AbortController | null>(null);

  const loadSession = async (sessionId: string) => {
    try {
      const detail = await api.getChatSession(sessionId);
      setActiveSessionId(detail.id);
      setMessages(
        detail.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          reply: m.reply ?? undefined,
        })),
      );
      if (detail.paperIds?.length) {
        setSelected(new Set(detail.paperIds));
      }
      setError(null);
      setLastFailedPrompt(null);
    } catch {
      // Ignore missing or stale session load
    }
  };

  const refreshSessions = async () => {
    try {
      const rows = await api.listChatSessions();
      setSessions(rows);
      return rows;
    } catch {
      return [];
    }
  };

  useEffect(() => {
    let active = true;
    void (async () => {
      const rows = await refreshSessions();
      if (active && rows.length > 0 && !activeSessionId) {
        await loadSession(rows[0].id);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    const ids = selected.size > 0 ? Array.from(selected) : undefined;
    api
      .getMentorSuggestions(ids)
      .then((list) => {
        if (active && list.length > 0) setSuggestions(list);
      })
      .catch(() => {
        if (active) setSuggestions(SUGGESTIONS);
      });
    return () => {
      active = false;
    };
  }, [selected, papers.length]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) || null,
    [sessions, activeSessionId],
  );

  const togglePaper = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const selectVisiblePapers = (ids: string[]) =>
    setSelected((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => next.add(id));
      return next;
    });

  const handleNewChat = async () => {
    if (sending) return;
    try {
      const created = await api.createChatSession(selected.size > 0 ? Array.from(selected) : []);
      setActiveSessionId(created.id);
      setMessages([]);
      setError(null);
      setLastFailedPrompt(null);
      await refreshSessions();
    } catch {
      setActiveSessionId(null);
      setMessages([]);
    }
  };

  const handleClearChat = async () => {
    if (sending) return;
    if (activeSessionId) {
      try {
        await api.clearChatSession(activeSessionId);
      } catch {
        // Best-effort clear
      }
    }
    setMessages([]);
    setError(null);
    setLastFailedPrompt(null);
    await refreshSessions();
  };

  const handleDeleteSession = async (id: string) => {
    if (sending) return;
    try {
      await api.deleteChatSession(id);
      const rows = await refreshSessions();
      if (activeSessionId === id) {
        setMessages([]);
        if (rows.length > 0) {
          await loadSession(rows[0].id);
        } else {
          setActiveSessionId(null);
        }
      }
    } catch {
      // Ignore deletion errors
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  const send = async (text: string) => {
    const content = text.trim();
    if (!content || sending) return;
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    const userMessage: MentorMessage = { id: `u-${Date.now()}`, role: 'user', content };
    const streamId = `a-${Date.now()}`;
    const controller = new AbortController();
    abortRef.current = controller;

    setMessages((prev) => [...prev, userMessage]);
    setInput('');
    setError(null);
    setLastFailedPrompt(null);
    setSending(true);
    setStatusLabel(
      selected.size > 0
        ? `Retrieving evidence from ${selected.size} selected paper${selected.size === 1 ? '' : 's'}…`
        : 'Searching your library with MiniLM…',
    );

    try {
      let sid = activeSessionId;
      if (!sid) {
        try {
          const created = await api.createChatSession(selected.size > 0 ? Array.from(selected) : []);
          sid = created.id;
          setActiveSessionId(sid);
        } catch {
          sid = null;
        }
      }

      let insertedStream = false;
      await api.chatStream(
        content,
        selected.size > 0 ? Array.from(selected) : undefined,
        history,
        {
          onStatus: (stage) => setStatusLabel(stage),
          onDelta: (piece) => {
            if (!insertedStream) {
              insertedStream = true;
              setMessages((prev) => [...prev, { id: streamId, role: 'assistant', content: piece }]);
            } else {
              setMessages((prev) =>
                prev.map((m) => (m.id === streamId ? { ...m, content: m.content + piece } : m)),
              );
            }
          },
          onDone: (reply) => {
            if (!insertedStream) {
              insertedStream = true;
              setMessages((prev) => [...prev, { id: streamId, role: 'assistant', content: reply.answer, reply }]);
            } else {
              setMessages((prev) =>
                prev.map((m) => (m.id === streamId ? { ...m, content: reply.answer, reply } : m)),
              );
            }
          },
        },
        sid ?? undefined,
        controller.signal,
      );
      await refreshSessions();
    } catch (err) {
      const isAborted = err instanceof DOMException && err.name === 'AbortError';
      if (isAborted) {
        setMessages((prev) => prev.filter((m) => m.id !== streamId || m.content.trim().length > 0));
      } else {
        setMessages((prev) => prev.filter((m) => m.id !== streamId || m.content.trim().length > 0));
        setLastFailedPrompt(content);
        setError(err instanceof Error ? err.message : 'The Research Mentor could not answer. Please try again.');
      }
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      setSending(false);
      setStatusLabel('');
    }
  };

  return (
    <div className="flex-1 min-h-0 flex w-full bg-[#F5F6F8] relative overflow-hidden">
      {/* Left sidebar — Desktop */}
      {desktopSidebarOpen && (
        <div className="hidden lg:block h-full shrink-0">
          <MentorSidebar
            sessions={sessions}
            activeSessionId={activeSessionId}
            sending={sending}
            hasMessages={messages.length > 0}
            onSelectSession={(id) => void loadSession(id)}
            onNewChat={() => void handleNewChat()}
            onClearChat={() => void handleClearChat()}
            onDeleteSession={(id) => void handleDeleteSession(id)}
            onCollapse={() => setDesktopSidebarOpen(false)}
          />
        </div>
      )}

      {/* Left sidebar — Mobile & Tablet overlay */}
      {mobileHistoryOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-[#202735]/40 backdrop-blur-[1px]"
            onClick={() => setMobileHistoryOpen(false)}
          />
          <div className="relative z-10 w-80 max-w-[85vw] h-full shadow-xl">
            <MentorSidebar
              sessions={sessions}
              activeSessionId={activeSessionId}
              sending={sending}
              hasMessages={messages.length > 0}
              onSelectSession={(id) => void loadSession(id)}
              onNewChat={() => void handleNewChat()}
              onClearChat={() => void handleClearChat()}
              onDeleteSession={(id) => void handleDeleteSession(id)}
              onCloseMobile={() => setMobileHistoryOpen(false)}
              isMobileOverlay
            />
          </div>
        </div>
      )}

      {/* Center Conversation Column */}
      <section className="flex-1 min-w-0 min-h-0 flex flex-col bg-[#F5F6F8]/60">
        {/* Compact slim header bar */}
        <div className="shrink-0 h-12 border-b border-[#E3E7ED] bg-white px-3 sm:px-5 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            {!desktopSidebarOpen && (
              <button
                type="button"
                onClick={() => setDesktopSidebarOpen(true)}
                title="Show conversation history"
                aria-label="Show conversation history"
                className="hidden lg:inline-flex p-1.5 rounded-lg border border-[#E3E7ED] text-[#35415A] hover:bg-[#F5F6F8] hover:text-[#202735] cursor-pointer"
              >
                <PanelLeftOpen className="w-4 h-4" />
              </button>
            )}
            <button
              type="button"
              onClick={() => setMobileHistoryOpen(true)}
              className="lg:hidden inline-flex items-center gap-1.5 rounded-lg border border-[#E3E7ED] bg-white px-2.5 py-1 text-xs font-medium text-[#202735] hover:bg-[#F5F6F8] cursor-pointer"
            >
              <History className="w-3.5 h-3.5 text-[#35415A]" />
              <span>History</span>
            </button>

            <div className="flex items-center gap-2 min-w-0 pl-1">
              <Sparkles className="w-4 h-4 text-[#35415A] shrink-0" aria-hidden="true" />
              <span className="text-sm font-semibold text-[#202735] truncate">
                {activeSession?.title || 'Research Mentor'}
              </span>
              <span className="hidden md:inline-block text-[11px] text-[#737D8C] shrink-0">
                · MiniLM + Gemini
              </span>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => void handleNewChat()}
              disabled={sending}
              className="inline-flex items-center gap-1 rounded-lg border border-[#E3E7ED] bg-white px-2.5 py-1 text-xs font-medium text-[#202735] hover:border-[#B6D894] hover:bg-[#EFFCE1]/70 disabled:opacity-40 cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">New Chat</span>
            </button>

            <button
              type="button"
              onClick={() => setMobileContextOpen(true)}
              className="lg:hidden inline-flex items-center gap-1.5 rounded-lg border border-[#B6D894] bg-[#EFFCE1]/70 px-2.5 py-1 text-xs font-medium text-[#202735] cursor-pointer"
            >
              <BookOpen className="w-3.5 h-3.5 text-[#35415A]" />
              <span>Papers ({selected.size || papers.length})</span>
            </button>

            {!desktopContextOpen && (
              <button
                type="button"
                onClick={() => setDesktopContextOpen(true)}
                title="Show research context panel"
                aria-label="Show research context panel"
                className="hidden lg:inline-flex items-center gap-1.5 rounded-lg border border-[#E3E7ED] bg-white px-2.5 py-1 text-xs font-medium text-[#202735] hover:border-[#B6D894] hover:bg-[#EFFCE1]/70 cursor-pointer"
              >
                <PanelRightOpen className="w-3.5 h-3.5 text-[#35415A]" />
                <span>Papers ({selected.size > 0 ? selected.size : papers.length})</span>
              </button>
            )}
          </div>
        </div>

        {/* Scrollable chat feed */}
        <MentorMessageList
          messages={messages}
          suggestions={suggestions}
          sending={sending}
          statusLabel={statusLabel}
          selectedCount={selected.size}
          error={error}
          lastFailedPrompt={lastFailedPrompt}
          onSelectSuggestion={(s) => void send(s)}
          onRetryLastPrompt={() => {
            if (lastFailedPrompt) void send(lastFailedPrompt);
          }}
        />

        {/* Fixed bottom composer */}
        <MentorComposer
          value={input}
          maxChars={MAX_MESSAGE_CHARS}
          sending={sending}
          selectedCount={selected.size}
          onChange={setInput}
          onSend={() => void send(input)}
          onStop={handleStop}
        />
      </section>

      {/* Right Context Panel — Desktop */}
      {desktopContextOpen && (
        <div className="hidden lg:block h-full shrink-0">
          <MentorContextPanel
            papers={papers}
            libraryLoading={libraryStatus === 'loading'}
            selected={selected}
            onTogglePaper={togglePaper}
            onClearSelection={() => setSelected(new Set())}
            onSelectVisible={selectVisiblePapers}
            onCollapse={() => setDesktopContextOpen(false)}
          />
        </div>
      )}

      {/* Right Context Panel — Mobile & Tablet drawer */}
      {mobileContextOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex justify-end">
          <div
            className="fixed inset-0 bg-[#202735]/40 backdrop-blur-[1px]"
            onClick={() => setMobileContextOpen(false)}
          />
          <div className="relative z-10 w-80 max-w-[88vw] h-full shadow-xl">
            <MentorContextPanel
              papers={papers}
              libraryLoading={libraryStatus === 'loading'}
              selected={selected}
              onTogglePaper={togglePaper}
              onClearSelection={() => setSelected(new Set())}
              onSelectVisible={selectVisiblePapers}
              onCloseMobile={() => setMobileContextOpen(false)}
              isMobileOverlay
            />
          </div>
        </div>
      )}
    </div>
  );
};

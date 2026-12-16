import React, { useMemo, useState } from 'react';
import { Eraser, MessageSquare, PanelLeftClose, Plus, Search, Trash2, X } from 'lucide-react';
import { Button } from '../common/Button';
import { cn } from '../../lib/utils';
import { ChatSessionSummary } from '../../types';

interface MentorSidebarProps {
  sessions: ChatSessionSummary[];
  activeSessionId: string | null;
  sending: boolean;
  hasMessages: boolean;
  onSelectSession: (id: string) => void;
  onNewChat: () => void;
  onClearChat: () => void;
  onDeleteSession: (id: string) => void;
  onCollapse?: () => void;
  onCloseMobile?: () => void;
  isMobileOverlay?: boolean;
}

type GroupLabel = 'Today' | 'Yesterday' | 'Previous 7 Days' | 'Older';

function getSessionGroup(iso: string): GroupLabel {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return 'Older';
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const dayMs = 24 * 60 * 60 * 1000;
  if (ts >= startOfToday) return 'Today';
  if (ts >= startOfToday - dayMs) return 'Yesterday';
  if (ts >= startOfToday - 7 * dayMs) return 'Previous 7 Days';
  return 'Older';
}

const GROUP_ORDER: GroupLabel[] = ['Today', 'Yesterday', 'Previous 7 Days', 'Older'];

export const MentorSidebar: React.FC<MentorSidebarProps> = ({
  sessions,
  activeSessionId,
  sending,
  hasMessages,
  onSelectSession,
  onNewChat,
  onClearChat,
  onDeleteSession,
  onCollapse,
  onCloseMobile,
  isMobileOverlay = false,
}) => {
  const [query, setQuery] = useState('');

  const grouped = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? sessions.filter((s) => (s.title || 'New Research Chat').toLowerCase().includes(q))
      : sessions;

    const map: Record<GroupLabel, ChatSessionSummary[]> = {
      Today: [],
      Yesterday: [],
      'Previous 7 Days': [],
      Older: [],
    };
    for (const s of filtered) {
      map[getSessionGroup(s.updatedAt || s.createdAt)].push(s);
    }
    return GROUP_ORDER.filter((g) => map[g].length > 0).map((g) => ({
      label: g,
      items: map[g],
    }));
  }, [sessions, query]);

  return (
    <aside
      aria-label="Conversation history"
      className={cn(
        'flex h-full flex-col bg-white border-r border-[#E3E7ED] select-none',
        isMobileOverlay ? 'w-full' : 'w-64 xl:w-[272px]',
      )}
    >
      {/* Top bar */}
      <div className="px-3 pt-3 pb-2.5 border-b border-[#E3E7ED] space-y-2.5 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-[#35415A]">
            Conversations
          </span>
          <div className="flex items-center gap-1">
            {hasMessages && (
              <button
                type="button"
                onClick={onClearChat}
                disabled={sending}
                title="Clear current chat"
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium text-[#737D8C] hover:bg-[#F5F6F8] hover:text-[#202735] disabled:opacity-40 cursor-pointer transition-colors"
              >
                <Eraser className="w-3.5 h-3.5" />
                <span>Clear</span>
              </button>
            )}
            {onCollapse && (
              <button
                type="button"
                onClick={onCollapse}
                title="Collapse history sidebar"
                aria-label="Collapse history sidebar"
                className="p-1.5 rounded-lg text-[#737D8C] hover:bg-[#F5F6F8] hover:text-[#202735] cursor-pointer transition-colors"
              >
                <PanelLeftClose className="w-4 h-4" />
              </button>
            )}
            {onCloseMobile && (
              <button
                type="button"
                onClick={onCloseMobile}
                aria-label="Close conversations drawer"
                className="p-1.5 rounded-lg text-[#737D8C] hover:bg-[#F5F6F8] hover:text-[#202735] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        <Button
          variant="primary"
          size="sm"
          className="w-full justify-center"
          leftIcon={<Plus className="w-4 h-4" />}
          onClick={onNewChat}
          disabled={sending}
        >
          New Chat
        </Button>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-[#737D8C] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search conversations…"
            aria-label="Search previous conversations"
            className="w-full rounded-lg border border-[#E3E7ED] bg-[#F5F6F8] pl-8 pr-2.5 py-1.5 text-xs text-[#202735] placeholder:text-[#737D8C] focus:bg-white focus:border-[#35415A] focus:outline-none"
          />
        </div>
      </div>

      {/* Scrollable grouped list */}
      <div className="flex-1 min-h-0 overflow-y-auto px-2 py-2.5 space-y-4">
        {sessions.length === 0 ? (
          <div className="px-3 py-8 text-center">
            <MessageSquare className="w-5 h-5 text-[#737D8C]/60 mx-auto mb-2" />
            <p className="text-xs text-[#737D8C] leading-relaxed">
              No saved chats yet. Start asking about your papers to build history.
            </p>
          </div>
        ) : grouped.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-[#737D8C]">
            No conversations match &ldquo;{query}&rdquo;.
          </p>
        ) : (
          grouped.map((group) => (
            <div key={group.label} className="space-y-1">
              <div className="px-2.5 text-[10px] font-semibold uppercase tracking-wider text-[#737D8C]">
                {group.label}
              </div>
              {group.items.map((s) => {
                const isActive = activeSessionId === s.id;
                return (
                  <div
                    key={s.id}
                    className={cn(
                      'group flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs transition-colors border',
                      isActive
                        ? 'bg-[#E0F8C7]/75 border-[#B6D894] text-[#202735] font-medium'
                        : 'border-transparent text-[#35415A] hover:bg-[#F5F6F8] hover:text-[#202735]',
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        onSelectSession(s.id);
                        onCloseMobile?.();
                      }}
                      className="flex-1 min-w-0 text-left flex items-center gap-2 cursor-pointer"
                      title={s.title || 'New Research Chat'}
                    >
                      <MessageSquare
                        className={cn(
                          'w-3.5 h-3.5 shrink-0',
                          isActive ? 'text-[#202735]' : 'text-[#737D8C]',
                        )}
                      />
                      <span className="truncate">{s.title || 'New Research Chat'}</span>
                    </button>
                    {s.messageCount > 0 && (
                      <span className="text-[10px] font-mono text-[#737D8C] shrink-0 group-hover:hidden">
                        {s.messageCount}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteSession(s.id);
                      }}
                      disabled={sending}
                      aria-label={`Delete ${s.title || 'chat'}`}
                      title="Delete conversation"
                      className="hidden group-hover:inline-flex p-1 rounded text-[#737D8C] hover:text-[#B86D72] hover:bg-white/80 disabled:opacity-40 cursor-pointer shrink-0"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>
    </aside>
  );
};

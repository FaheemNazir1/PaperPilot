import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  ArrowDown,
  Bot,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  Loader2,
  RotateCcw,
  Sparkles,
  User,
} from 'lucide-react';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';
import { formatChatCitationLocation } from '../../lib/documents';
import { ChatCitation, MentorMessage } from '../../types';

interface MentorMessageListProps {
  messages: MentorMessage[];
  suggestions: string[];
  sending: boolean;
  statusLabel: string;
  selectedCount: number;
  error: string | null;
  lastFailedPrompt: string | null;
  onSelectSuggestion: (prompt: string) => void;
  onRetryLastPrompt: () => void;
}

const SourcesSection: React.FC<{ citations: ChatCitation[] }> = ({ citations }) => {
  if (!citations || citations.length === 0) return null;
  return (
    <div className="mt-4 pt-3 border-t border-[#E3E7ED]">
      <div className="text-[11px] font-mono uppercase tracking-wider text-[#737D8C] mb-2">
        Grounded Evidence ({citations.length})
      </div>
      <div className="space-y-1.5">
        {citations.map((c) => {
          const loc = formatChatCitationLocation(c);
          return (
            <details
              key={c.chunkId}
              className="group rounded-lg border border-[#E3E7ED] bg-[#F5F6F8]/70 text-xs transition-colors open:bg-white"
            >
              <summary className="cursor-pointer list-none px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[#202735]">
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  <span className="inline-flex items-center justify-center rounded bg-[#202735] px-1.5 py-0.5 text-[10px] font-mono font-semibold text-[#B6D894] shrink-0">
                    [{c.ref}]
                  </span>
                  <span className="font-medium truncate">{c.paperTitle}</span>
                  <span className="text-[#737D8C] shrink-0">
                    · <span className="capitalize">{c.section}</span> · {loc}
                  </span>
                  <ChevronDown className="w-3.5 h-3.5 text-[#737D8C] transition-transform group-open:rotate-180 shrink-0" />
                </div>
                <Link
                  to={`/papers?paper=${encodeURIComponent(c.paperId)}&page=${c.pageStart}`}
                  onClick={(e) => e.stopPropagation()}
                  className="inline-flex items-center gap-1 rounded-md border border-[#E3E7ED] bg-white px-2 py-0.5 text-[11px] font-medium text-[#35415A] hover:border-[#B6D894] hover:bg-[#EFFCE1] shrink-0"
                >
                  Open {loc}
                  <ExternalLink className="w-2.5 h-2.5" />
                </Link>
              </summary>
              <div className="px-3 pb-2.5 pt-1 text-xs text-[#35415A] leading-relaxed border-t border-[#E3E7ED]/70">
                {c.excerpt}
              </div>
            </details>
          );
        })}
      </div>
    </div>
  );
};

const MessageItem: React.FC<{ message: MentorMessage; isStreamingHere: boolean }> = ({
  message,
  isStreamingHere,
}) => {
  const [copied, setCopied] = useState(false);
  const isUser = message.role === 'user';
  const reply = message.reply;
  const statusNote =
    reply && reply.status !== 'answered' && reply.status !== 'refused' && reply.status !== 'clarify'
      ? reply.status === 'no_papers'
        ? 'No papers available'
        : 'Not enough evidence in your papers'
      : null;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable
    }
  };

  if (isUser) {
    return (
      <div className="flex justify-end items-start gap-3">
        <div className="max-w-[82%] sm:max-w-[74%] rounded-2xl rounded-tr-sm bg-[#E0F8C7] border border-[#B6D894] px-4 py-2.5 text-sm text-[#202735] leading-relaxed shadow-soft">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        </div>
        <div
          className="w-8 h-8 rounded-full bg-[#202735] text-[#B6D894] flex items-center justify-center shrink-0 mt-0.5"
          aria-hidden="true"
        >
          <User className="w-4 h-4" />
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-start gap-3 sm:gap-3.5">
      <div
        className="w-8 h-8 rounded-full bg-[#F5F6F8] border border-[#E3E7ED] text-[#202735] flex items-center justify-center shrink-0 mt-0.5"
        aria-hidden="true"
      >
        <Bot className="w-4 h-4 text-[#35415A]" />
      </div>
      <div className="min-w-0 flex-1 rounded-2xl rounded-tl-sm bg-white border border-[#E3E7ED] px-4 sm:px-5 py-3.5 text-[#202735] shadow-soft">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#35415A]">
              Research Mentor
            </span>
            {statusNote && <Badge variant="warning" size="sm">{statusNote}</Badge>}
            {isStreamingHere && (
              <span className="inline-flex items-center gap-1 text-[11px] text-[#737D8C]">
                <Loader2 className="w-3 h-3 animate-spin" />
                Streaming…
              </span>
            )}
          </div>
          {!isStreamingHere && message.content && (
            <button
              type="button"
              onClick={() => void handleCopy()}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] text-[#737D8C] hover:bg-[#F5F6F8] hover:text-[#202735] transition-colors cursor-pointer"
              title="Copy response"
            >
              {copied ? <Check className="w-3 h-3 text-[#668B68]" /> : <Copy className="w-3 h-3" />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
          )}
        </div>

        {/* Full unconstrained Markdown reading surface — never clipped */}
        <div className="mentor-md text-[14.5px] leading-[1.68] break-words [&_p]:my-2.5 [&_p:first-child]:mt-0 [&_p:last-child]:mb-0 [&_ul]:my-2.5 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:my-2.5 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:my-1 [&_h1]:text-base [&_h1]:font-semibold [&_h1]:mt-4 [&_h1]:mb-2 [&_h2]:text-[15px] [&_h2]:font-semibold [&_h2]:mt-3.5 [&_h2]:mb-1.5 [&_h3]:text-sm [&_h3]:font-semibold [&_h3]:mt-3 [&_h3]:mb-1 [&_blockquote]:border-l-2 [&_blockquote]:border-[#B6D894] [&_blockquote]:pl-3 [&_blockquote]:text-[#35415A] [&_blockquote]:my-2.5 [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-[#202735] [&_pre]:text-white [&_pre]:p-3 [&_pre]:text-xs [&_pre]:my-3 [&_code]:rounded [&_code]:bg-[#F5F6F8] [&_code]:px-1.5 [&_code]:py-0.5 [&_code]:text-[12.5px] [&_pre_code]:bg-transparent [&_pre_code]:p-0 [&_th]:border-b [&_th]:border-[#E3E7ED] [&_th]:bg-[#F5F6F8] [&_th]:px-2.5 [&_th]:py-1.5 [&_th]:text-left [&_td]:border-t [&_td]:border-[#E3E7ED] [&_td]:px-2.5 [&_td]:py-1.5">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              table: ({ children }) => (
                <div className="my-3 overflow-x-auto rounded-lg border border-[#E3E7ED]">
                  <table className="w-full text-xs border-collapse">{children}</table>
                </div>
              ),
            }}
          >
            {message.content}
          </ReactMarkdown>
        </div>

        {reply && <SourcesSection citations={reply.citations} />}

        {reply && reply.evidence.papersUnavailable.length > 0 && (
          <p className="mt-2.5 text-xs text-[#9C7228]">
            Unreadable or unindexed: {reply.evidence.papersUnavailable.map((p) => `"${p.title}"`).join(', ')}.
          </p>
        )}

        {reply?.status === 'answered' && reply.evidence.papersSearched.length > 0 && (
          <p className="mt-2.5 text-[11px] text-[#737D8C]">
            Grounded across {reply.evidence.papersSearched.length} document
            {reply.evidence.papersSearched.length === 1 ? '' : 's'}
            {reply.model ? ` · ${reply.model}` : ''}. Verify critical findings against cited locations.
          </p>
        )}
      </div>
    </div>
  );
};

export const MentorMessageList: React.FC<MentorMessageListProps> = ({
  messages,
  suggestions,
  sending,
  statusLabel,
  selectedCount,
  error,
  lastFailedPrompt,
  onSelectSuggestion,
  onRetryLastPrompt,
}) => {
  const scrollRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const isNearBottomRef = useRef(true);
  const [showScrollButton, setShowScrollButton] = useState(false);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distanceFromBottom < 120;
    isNearBottomRef.current = nearBottom;
    setShowScrollButton(!nearBottom && messages.length > 0);
  };

  useEffect(() => {
    if (isNearBottomRef.current) {
      bottomRef.current?.scrollIntoView?.({ behavior: sending ? 'auto' : 'smooth', block: 'end' });
    }
  }, [messages, sending, statusLabel]);

  const jumpToBottom = () => {
    isNearBottomRef.current = true;
    setShowScrollButton(false);
    bottomRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' });
  };

  const lastMessageId = messages[messages.length - 1]?.id;

  return (
    <div className="relative flex-1 min-h-0 flex flex-col">
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        aria-live="polite"
        className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 lg:px-8 py-6"
      >
        <div className="max-w-3xl mx-auto space-y-6">
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center text-center py-10 sm:py-16 space-y-5">
              <div className="w-12 h-12 rounded-2xl bg-[#202735] text-[#B6D894] flex items-center justify-center shadow-soft">
                <Sparkles className="w-5 h-5" />
              </div>
              <div className="space-y-1.5 max-w-lg">
                <h2 className="text-xl font-semibold font-serif text-[#202735]">
                  Ask Research Mentor
                </h2>
                <p className="text-sm text-[#737D8C] leading-relaxed">
                  {selectedCount > 0
                    ? `Ready with ${selectedCount} selected paper${selectedCount === 1 ? '' : 's'} in context. Answers cite exact sections and pages via MiniLM + Gemini.`
                    : 'Filter papers in the Research Context panel or ask directly across your library with page-level citations.'}
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full max-w-2xl pt-2 text-left">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => onSelectSuggestion(s)}
                    disabled={sending}
                    className="rounded-xl border border-[#E3E7ED] bg-white px-4 py-3 text-xs text-[#202735] leading-relaxed hover:border-[#B6D894] hover:bg-[#EFFCE1]/60 disabled:opacity-50 transition-all cursor-pointer shadow-soft"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m) => (
              <MessageItem
                key={m.id}
                message={m}
                isStreamingHere={sending && m.role === 'assistant' && m.id === lastMessageId}
              />
            ))
          )}

          {sending && (messages.length === 0 || messages[messages.length - 1]?.role === 'user') && (
            <div className="flex items-start gap-3">
              <div className="w-8 h-8 rounded-full bg-[#F5F6F8] border border-[#E3E7ED] flex items-center justify-center shrink-0">
                <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" />
              </div>
              <div className="rounded-2xl rounded-tl-sm bg-white border border-[#E3E7ED] px-4 py-3 text-xs text-[#737D8C]" role="status">
                {statusLabel || 'Searching your papers with MiniLM…'}
              </div>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] px-4 py-3 text-xs text-[#9B3B42] flex flex-wrap items-center justify-between gap-3"
            >
              <div className="flex items-start gap-2 min-w-0 flex-1">
                <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                <p className="leading-relaxed">{error}</p>
              </div>
              {lastFailedPrompt && !sending && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={onRetryLastPrompt}
                  leftIcon={<RotateCcw className="w-3 h-3" />}
                >
                  Retry
                </Button>
              )}
            </div>
          )}

          <div ref={bottomRef} className="h-2" />
        </div>
      </div>

      {showScrollButton && (
        <button
          type="button"
          onClick={jumpToBottom}
          aria-label="Scroll to latest message"
          className="absolute bottom-4 left-1/2 -translate-x-1/2 inline-flex items-center gap-1.5 rounded-full border border-[#E3E7ED] bg-white px-3.5 py-1.5 text-xs font-medium text-[#202735] shadow-md hover:border-[#B6D894] hover:bg-[#EFFCE1] cursor-pointer z-10"
        >
          <ArrowDown className="w-3.5 h-3.5" />
          Latest messages
        </button>
      )}
    </div>
  );
};

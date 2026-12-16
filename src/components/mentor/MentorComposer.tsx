import React, { useEffect, useRef } from 'react';
import { Send, Square } from 'lucide-react';
import { Button } from '../common/Button';
import { cn } from '../../lib/utils';

interface MentorComposerProps {
  value: string;
  maxChars: number;
  sending: boolean;
  selectedCount: number;
  onChange: (val: string) => void;
  onSend: () => void;
  onStop: () => void;
}

export const MentorComposer: React.FC<MentorComposerProps> = ({
  value,
  maxChars,
  sending,
  selectedCount,
  onChange,
  onSend,
  onStop,
}) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Auto-grow multiline textarea smoothly between 1 and ~6 lines without inner jumps
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 168)}px`;
  }, [value]);

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!sending && value.trim()) {
        onSend();
      }
    }
  };

  const canSend = !sending && value.trim().length > 0;

  return (
    <div className="shrink-0 border-t border-[#E3E7ED] bg-white px-4 sm:px-6 lg:px-8 py-3">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (canSend) onSend();
        }}
        className="max-w-3xl mx-auto"
      >
        <div
          className={cn(
            'rounded-2xl border bg-[#F5F6F8]/70 p-2.5 pl-4 transition-colors focus-within:bg-white focus-within:border-[#35415A] focus-within:ring-2 focus-within:ring-[#B6D894]/70',
            'border-[#E3E7ED] flex flex-col gap-2 shadow-soft',
          )}
        >
          <textarea
            ref={textareaRef}
            value={value}
            onChange={(e) => onChange(e.target.value.slice(0, maxChars))}
            onKeyDown={onKeyDown}
            rows={1}
            placeholder="Ask a research question about your papers (Enter to send, Shift+Enter for newline)…"
            aria-label="Message the Research Mentor"
            className="w-full max-h-42 resize-none bg-transparent text-sm text-[#202735] placeholder:text-[#737D8C] focus:outline-none leading-relaxed"
          />

          <div className="flex items-center justify-between gap-2 pt-1 border-t border-[#E3E7ED]/60">
            <div className="flex items-center gap-2 text-[11px] text-[#737D8C]">
              <span>
                {selectedCount > 0
                  ? `Context: ${selectedCount} selected paper${selectedCount === 1 ? '' : 's'}`
                  : 'Context: auto-searching library'}
              </span>
              {value.length > maxChars * 0.75 && (
                <span className="font-mono">
                  · {value.length}/{maxChars}
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              {sending ? (
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={onStop}
                  leftIcon={<Square className="w-3.5 h-3.5 fill-current" />}
                >
                  Stop
                </Button>
              ) : (
                <Button
                  type="submit"
                  size="sm"
                  variant="primary"
                  disabled={!canSend}
                  leftIcon={<Send className="w-3.5 h-3.5" />}
                >
                  Send
                </Button>
              )}
            </div>
          </div>
        </div>
      </form>
    </div>
  );
};

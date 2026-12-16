import React from 'react';
import { ChatMessage, CitationItem } from '../../types';
import { Bot, User, BookOpen, Copy, Check, Sparkles } from 'lucide-react';
import { Badge } from '../common/Badge';

interface ChatMessageItemProps {
  message: ChatMessage;
  onCitationClick: (citation: CitationItem) => void;
  onFollowUpClick?: (prompt: string) => void;
}

export const ChatMessageItem: React.FC<ChatMessageItemProps> = ({
  message,
  onCitationClick,
  onFollowUpClick
}) => {
  const isAssistant = message.sender === 'assistant';
  const [copied, setCopied] = React.useState(false);

  const handleCopy = () => {
    navigator.clipboard.writeText(message.text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div
      className={`flex gap-3 sm:gap-4 p-4 rounded-xl transition-colors ${
        isAssistant
          ? 'bg-white border border-[#E3E7ED] shadow-soft'
          : 'bg-[#EFFCE1] border border-[#B6D894]'
      }`}
    >
      {/* Sender Avatar */}
      <div
        className={`w-8 h-8 rounded-lg shrink-0 flex items-center justify-center text-xs font-semibold ${
          isAssistant
            ? 'bg-[#E0F8C7] text-[#202735] border border-[#B6D894]'
            : 'bg-[#202735] text-[#B6D894]'
        }`}
      >
        {isAssistant ? <Sparkles className="w-4 h-4" /> : <User className="w-4 h-4" />}
      </div>

      {/* Message Body */}
      <div className="flex-1 min-w-0 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold text-[#202735]">
              {isAssistant ? 'PaperPilot AI' : 'You'}
            </span>
            <span className="text-[11px] font-mono text-[#737D8C]">
              {message.timestamp}
            </span>
          </div>

          {isAssistant && (
            <button
              onClick={handleCopy}
              className="text-[#737D8C] hover:text-[#202735] p-1 rounded transition-colors cursor-pointer"
              title="Copy answer"
            >
              {copied ? (
                <Check className="w-3.5 h-3.5 text-[#3E6B47]" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
            </button>
          )}
        </div>

        {/* Message Text with markdown formatting */}
        <div className="text-xs sm:text-sm text-[#202735] leading-relaxed whitespace-pre-line space-y-2">
          {message.text}
        </div>

        {/* Grounded Citation Sources */}
        {message.citations && message.citations.length > 0 && (
          <div className="pt-2 border-t border-[#E3E7ED]">
            <span className="text-[10px] font-mono uppercase tracking-wider text-[#737D8C] block mb-1.5 font-semibold">
              Grounded Evidence &amp; Sources (Click to inspect excerpt):
            </span>
            <div className="flex flex-wrap gap-2">
              {message.citations.map((cit) => (
                <button
                  key={cit.id}
                  onClick={() => onCitationClick(cit)}
                  className="text-xs px-2.5 py-1 rounded-md bg-[#F5F6F8] border border-[#E3E7ED] hover:border-[#B6D894] hover:bg-[#EFFCE1] transition-all flex items-center gap-1.5 text-[#202735] group cursor-pointer"
                >
                  <BookOpen className="w-3 h-3 text-[#35415A] group-hover:scale-110 transition-transform" />
                  <span className="font-mono text-[#35415A] font-medium">
                    {cit.citationLabel}
                  </span>
                  <span className="text-[#737D8C] truncate max-w-[160px] text-[11px]">
                    {cit.paperTitle}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Suggested Follow-up chips */}
        {message.suggestedFollowUps && message.suggestedFollowUps.length > 0 && (
          <div className="pt-2 flex flex-wrap gap-1.5">
            {message.suggestedFollowUps.map((prompt, idx) => (
              <button
                key={idx}
                onClick={() => onFollowUpClick?.(prompt)}
                className="text-xs px-2.5 py-1 rounded-md bg-[#F5F6F8] hover:bg-[#E0F8C7] text-[#35415A] hover:text-[#202735] border border-[#E3E7ED] transition-colors cursor-pointer"
              >
                + {prompt}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

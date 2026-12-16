import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Search,
  Upload,
  BookOpen,
  GitCompare,
  Lightbulb,
  Bot,
  Settings,
  Sparkles,
  FileText,
  LayoutDashboard,
  X,
} from 'lucide-react';
import { cn } from '../../lib/utils';

interface CommandPaletteProps {
  isOpen: boolean;
  onClose: () => void;
}

interface CommandItem {
  id: string;
  label: string;
  category: 'Navigation' | 'Analysis' | 'Actions';
  path: string;
  icon: React.ElementType;
  shortcut?: string;
  description: string;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({ isOpen, onClose }) => {
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const commands: CommandItem[] = [
    {
      id: 'nav-dashboard',
      label: 'Dashboard',
      category: 'Navigation',
      path: '/dashboard',
      icon: LayoutDashboard,
      description: 'Overview, recent activity, and quick research actions',
    },
    {
      id: 'my-papers',
      label: 'My Research Papers',
      category: 'Navigation',
      path: '/papers',
      icon: FileText,
      description: 'Browse, filter, open PDFs, and manage your library',
    },
    {
      id: 'upload-papers',
      label: 'Upload Papers',
      category: 'Actions',
      path: '/upload',
      icon: Upload,
      shortcut: 'U',
      description: 'Upload multiple PDF documents with deduplication',
    },
    {
      id: 'paper-summarizer',
      label: 'Paper Summarizer',
      category: 'Analysis',
      path: '/summarizer',
      icon: Sparkles,
      shortcut: 'S',
      description: 'Generate 12-section structured paper summaries',
    },
    {
      id: 'generate-review',
      label: 'Literature Review Studio',
      category: 'Analysis',
      path: '/literature-review',
      icon: BookOpen,
      shortcut: 'R',
      description: 'Synthesize General Literature Reviews or Comparative Analyses',
    },
    {
      id: 'compare-papers',
      label: 'Compare Papers (Studio)',
      category: 'Analysis',
      path: '/literature-review?mode=comparative',
      icon: GitCompare,
      shortcut: 'C',
      description: 'Compare papers across 14 dimensions inside Literature Review Studio',
    },
    {
      id: 'view-gaps',
      label: 'Research Gaps (Studio)',
      category: 'Analysis',
      path: '/literature-review?mode=gaps',
      icon: Lightbulb,
      description: 'Review documented limitations and cross-paper research gaps in Studio',
    },
    {
      id: 'ask-assistant',
      label: 'Research Mentor',
      category: 'Analysis',
      path: '/assistant',
      icon: Bot,
      shortcut: 'A',
      description: 'Ask grounded questions with page-level citations',
    },
    {
      id: 'settings',
      label: 'Settings',
      category: 'Navigation',
      path: '/settings',
      icon: Settings,
      description: 'Account, upload limits, and workspace details',
    },
  ];

  const filteredCommands = commands.filter(
    (c) =>
      c.label.toLowerCase().includes(query.toLowerCase()) ||
      c.description.toLowerCase().includes(query.toLowerCase()) ||
      c.category.toLowerCase().includes(query.toLowerCase()),
  );

  useEffect(() => {
    if (isOpen) {
      setQuery('');
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 40);
    }
  }, [isOpen]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!isOpen) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setSelectedIndex((prev) => (prev + 1) % Math.max(1, filteredCommands.length));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setSelectedIndex((prev) => (prev - 1 + filteredCommands.length) % Math.max(1, filteredCommands.length));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (filteredCommands[selectedIndex]) {
          navigate(filteredCommands[selectedIndex].path);
          onClose();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, filteredCommands, selectedIndex, navigate, onClose]);

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-16 sm:pt-24 p-4">
      <div className="fixed inset-0 bg-[#202735]/45 backdrop-blur-xs pp-fade-in" onClick={onClose} />

      <div className="relative w-full max-w-xl bg-white border border-[#E3E7ED] rounded-xl shadow-elevated overflow-hidden z-10 pp-modal-in flex flex-col">
        <div className="flex items-center px-4 py-3 border-b border-[#E3E7ED] bg-[#F5F6F8]/70">
          <Search className="w-4 h-4 text-[#737D8C] mr-3 shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            placeholder="Jump to a page or research tool…"
            className="w-full bg-transparent text-sm text-[#202735] placeholder-[#737D8C] focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              className="text-[#737D8C] hover:text-[#202735] p-1"
              aria-label="Clear search"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
          <kbd className="hidden sm:inline-block ml-2 px-1.5 py-0.5 text-[10px] font-mono text-[#737D8C] bg-white border border-[#E3E7ED] rounded">
            ESC
          </kbd>
        </div>

        <div className="max-h-80 overflow-y-auto p-2">
          {filteredCommands.length === 0 ? (
            <div className="p-6 text-center text-xs text-[#737D8C]">No matching pages.</div>
          ) : (
            <div className="space-y-1">
              {filteredCommands.map((command, idx) => {
                const Icon = command.icon;
                const isSelected = idx === selectedIndex;
                return (
                  <button
                    key={command.id}
                    type="button"
                    onClick={() => {
                      navigate(command.path);
                      onClose();
                    }}
                    onMouseEnter={() => setSelectedIndex(idx)}
                    className={cn(
                      'w-full text-left flex items-center justify-between px-3 py-2.5 rounded-lg cursor-pointer transition-colors text-xs',
                      isSelected ? 'bg-[#F5F6F8] text-[#202735]' : 'text-[#35415A] hover:bg-[#F5F6F8]/70',
                    )}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div
                        className={cn(
                          'w-7 h-7 rounded-md flex items-center justify-center shrink-0 border',
                          isSelected
                            ? 'bg-[#E0F8C7] border-[#B6D894] text-[#202735]'
                            : 'bg-white border-[#E3E7ED] text-[#737D8C]',
                        )}
                      >
                        <Icon className="w-4 h-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="font-medium text-[#202735] truncate">{command.label}</div>
                        <div className="text-[11px] text-[#737D8C] truncate">{command.description}</div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0 ml-2">
                      <span className="text-[10px] text-[#737D8C] uppercase font-mono">{command.category}</span>
                      {command.shortcut && (
                        <kbd className="px-1.5 py-0.5 text-[10px] font-mono text-[#35415A] bg-white rounded border border-[#E3E7ED]">
                          {command.shortcut}
                        </kbd>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="px-4 py-2 bg-[#F5F6F8] border-t border-[#E3E7ED] flex items-center justify-between text-[11px] text-[#737D8C] font-mono">
          <div className="flex items-center gap-3">
            <span>↑↓ Navigate</span>
            <span>↵ Open</span>
            <span>ESC Close</span>
          </div>
          <span>PaperPilot Workspace</span>
        </div>
      </div>
    </div>
  );
};

import React from 'react';
import { Upload, BookOpen, Search, GitCompare, Lightbulb, FileText, ChevronRight } from 'lucide-react';
import { useNavigate } from 'react-router-dom';

export const WorkflowBanner: React.FC = () => {
  const navigate = useNavigate();

  const steps = [
    { label: 'Upload Papers', path: '/upload', icon: Upload, desc: 'Ingest PDFs' },
    { label: 'Understand', path: '/papers', icon: FileText, desc: 'Deep Summaries' },
    { label: 'Search & Query', path: '/assistant', icon: Search, desc: 'Semantic RAG' },
    { label: 'Compare Papers', path: '/literature-review?mode=comparative', icon: GitCompare, desc: 'Methods & Data' },
    { label: 'Research Gaps', path: '/literature-review?mode=gaps', icon: Lightbulb, desc: 'Open Challenges' },
    { label: 'Literature Review', path: '/literature-review', icon: BookOpen, desc: 'Synthesis & Citations' },
  ];

  return (
    <div className="p-4 bg-white border border-[#E3E7ED] rounded-xl overflow-hidden shadow-soft">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3 pb-2.5 border-b border-[#E3E7ED]">
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-mono uppercase tracking-widest text-[#35415A] font-semibold">
            PaperPilot Research Pipeline
          </span>
        </div>
        <span className="text-[11px] text-[#737D8C] font-mono">
          Integrated scientific literature workflow
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
        {steps.map((step, idx) => {
          const Icon = step.icon;
          return (
            <button
              key={step.label}
              onClick={() => navigate(step.path)}
              className="p-2.5 rounded-lg bg-[#F5F6F8] hover:bg-[#EFFCE1] border border-[#E3E7ED] hover:border-[#B6D894] transition-all text-left group flex flex-col justify-between cursor-pointer"
            >
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-mono text-[#737D8C] group-hover:text-[#202735] transition-colors">
                  0{idx + 1}
                </span>
                <Icon className="w-3.5 h-3.5 text-[#35415A] group-hover:text-[#202735] transition-colors" />
              </div>
              <div>
                <div className="text-xs font-semibold text-[#202735] truncate">
                  {step.label}
                </div>
                <div className="text-[10px] text-[#737D8C] truncate mt-0.5 font-mono">
                  {step.desc}
                </div>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
};

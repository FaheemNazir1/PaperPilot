import React from 'react';
import { ResearchGap } from '../../types';
import { Card } from '../common/Card';
import { Badge } from '../common/Badge';
import { FileText, ChevronRight, Sparkles } from 'lucide-react';

interface GapCardProps {
  gap: ResearchGap;
  isSelected?: boolean;
  onSelect?: (gap: ResearchGap) => void;
}

export const GapCard: React.FC<GapCardProps> = ({ gap, isSelected, onSelect }) => {
  const getFrequencyVariant = (freq: ResearchGap['frequency']) => {
    switch (freq) {
      case 'High-frequency observation':
        return 'warning';
      case 'Medium-frequency observation':
        return 'accent';
      case 'Emerging research gap':
        return 'success';
      default:
        return 'neutral';
    }
  };

  const getCleanFrequency = (freq: ResearchGap['frequency']) => {
    if (freq.includes('High')) return 'High';
    if (freq.includes('Medium')) return 'Medium';
    return 'Emerging';
  };

  const getFeasibilityLabel = (score: number) => {
    if (score >= 85) return 'High';
    if (score >= 70) return 'Medium';
    return 'Complex';
  };

  return (
    <Card
      variant="interactive"
      onClick={() => onSelect?.(gap)}
      className={`p-5 transition-all flex flex-col justify-between group ${
        isSelected
          ? 'border-[#B6D894] bg-[#EFFCE1]/40 ring-1 ring-[#B6D894] shadow-elevated'
          : 'border-[#E3E7ED] bg-white hover:border-[#B6D894]'
      }`}
    >
      <div>
        {/* Top Badges */}
        <div className="flex items-center justify-between gap-2 mb-2.5">
          <Badge variant={getFrequencyVariant(gap.frequency)} size="sm">
            Frequency: {getCleanFrequency(gap.frequency)}
          </Badge>
          <span className="text-[11px] font-mono text-[#737D8C]">
            {gap.frequencyCount} Papers
          </span>
        </div>

        {/* Gap Title */}
        <h4 className="text-sm font-semibold text-[#202735] group-hover:text-[#35415A] transition-colors mb-2 leading-snug">
          {gap.title}
        </h4>

        {/* Gap Description */}
        <p className="text-xs text-[#737D8C] leading-relaxed line-clamp-2 mb-3 font-sans">
          {gap.description}
        </p>

        {/* Evidence preview */}
        {gap.evidence && (
          <div className="p-2.5 rounded-lg bg-[#F5F6F8] border border-[#E3E7ED] mb-3 text-[11px] text-[#737D8C] italic">
            <span className="text-[#35415A] not-italic font-mono uppercase text-[10px] block mb-0.5">Evidence:</span>
            <span className="line-clamp-2 font-sans">&ldquo;{gap.evidence}&rdquo;</span>
          </div>
        )}

        {/* Affected Papers Pill List */}
        <div className="space-y-1 mb-3">
          <span className="text-[10px] font-mono uppercase tracking-wider text-[#737D8C] block">
            Observed In ({gap.affectedPapers.length} papers):
          </span>
          <div className="space-y-1">
            {gap.affectedPapers.slice(0, 2).map((paperTitle, idx) => (
              <div
                key={idx}
                className="text-[11px] text-[#202735] truncate bg-[#F5F6F8] px-2 py-1 rounded border border-[#E3E7ED] flex items-center gap-1.5"
              >
                <FileText className="w-3 h-3 text-[#35415A] shrink-0" />
                <span className="truncate">{paperTitle}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Metric footer: Impact, Feasibility, Opportunity */}
      <div className="pt-3 border-t border-[#E3E7ED] flex items-center justify-between text-xs">
        <div className="flex items-center gap-3 font-mono">
          <div>
            <span className="text-[10px] text-[#737D8C] block">IMPACT</span>
            <span className="font-semibold text-[#35415A] text-xs">{gap.potentialImpact}</span>
          </div>
          <div className="w-px h-5 bg-[#E3E7ED]" />
          <div>
            <span className="text-[10px] text-[#737D8C] block">FEASIBILITY</span>
            <span className="font-semibold text-[#202735] text-xs">{getFeasibilityLabel(gap.feasibilityScore)}</span>
          </div>
        </div>

        <span className="text-xs text-[#35415A] group-hover:text-[#202735] flex items-center gap-0.5 font-medium">
          View Thesis Brief <ChevronRight className="w-3.5 h-3.5" />
        </span>
      </div>
    </Card>
  );
};

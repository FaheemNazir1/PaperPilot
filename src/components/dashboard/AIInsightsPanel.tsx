import React from 'react';
import { Card } from '../common/Card';
import { Sparkles, ArrowUpRight, CheckCircle2, TrendingUp, AlertTriangle, HelpCircle, FileText } from 'lucide-react';
import { AIInsightItem } from '../../data/mockStats';
import { Badge } from '../common/Badge';
import { useNavigate } from 'react-router-dom';

interface AIInsightsPanelProps {
  insights: AIInsightItem[];
}

export const AIInsightsPanel: React.FC<AIInsightsPanelProps> = ({ insights }) => {
  const navigate = useNavigate();

  const getCategoryIcon = (category: AIInsightItem['category']) => {
    switch (category) {
      case 'Consensus':
        return <CheckCircle2 className="w-3.5 h-3.5 text-[#3E6B47]" />;
      case 'Trend':
        return <TrendingUp className="w-3.5 h-3.5 text-[#35415A]" />;
      case 'Open Challenge':
        return <AlertTriangle className="w-3.5 h-3.5 text-[#9C7228]" />;
      default:
        return <HelpCircle className="w-3.5 h-3.5 text-[#737D8C]" />;
    }
  };

  return (
    <Card className="p-5 bg-white border border-[#E3E7ED] shadow-soft">
      <div className="flex items-center justify-between pb-3.5 border-b border-[#E3E7ED]">
        <div className="flex items-center gap-2">
          <div className="p-1.5 rounded-md bg-[#E0F8C7] text-[#202735] border border-[#B6D894]">
            <Sparkles className="w-4 h-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-[#202735]">
              Cross-Paper Research Intelligence
            </h3>
            <p className="text-[11px] text-[#737D8C]">
              Synthesized from your indexed scientific papers
            </p>
          </div>
        </div>

        <button
          onClick={() => navigate('/literature-review?mode=gaps')}
          className="text-xs text-[#35415A] hover:text-[#202735] flex items-center gap-1 font-medium group transition-colors cursor-pointer"
        >
          <span>Research Gaps</span>
          <ArrowUpRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-transform" />
        </button>
      </div>

      <div className="mt-4 space-y-3">
        {insights.map((item) => (
          <div
            key={item.id}
            className="p-3.5 rounded-lg bg-[#F5F6F8] border border-[#E3E7ED] hover:border-[#B6D894] transition-colors"
          >
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2">
                {getCategoryIcon(item.category)}
                <span className="text-xs font-semibold text-[#202735]">
                  {item.category}
                </span>
                <span className="text-[10px] font-mono text-[#737D8C]">
                  ({item.supportingPaperCount} papers)
                </span>
              </div>
              <Badge variant="outline" size="sm" className="text-[10px] font-mono">
                {item.impactTag}
              </Badge>
            </div>

            <p className="text-xs text-[#202735] leading-relaxed font-sans mb-3">
              &ldquo;{item.text}&rdquo;
            </p>

            {/* Contributing papers indication */}
            {item.contributingPapers && item.contributingPapers.length > 0 && (
              <div className="pt-2 border-t border-[#E3E7ED]">
                <span className="text-[10px] font-mono uppercase tracking-wider text-[#737D8C] block mb-1">
                  Contributing Papers:
                </span>
                <div className="space-y-1">
                  {item.contributingPapers.map((title, idx) => (
                    <div
                      key={idx}
                      className="text-[11px] text-[#737D8C] truncate flex items-center gap-1.5 hover:text-[#202735] cursor-pointer"
                      onClick={() => navigate('/papers')}
                    >
                      <FileText className="w-3 h-3 text-[#35415A] shrink-0" />
                      <span className="truncate">{title}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
};

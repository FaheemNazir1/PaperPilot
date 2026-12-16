import React, { useState } from 'react';
import { PaperComparisonRow } from '../../types';
import { Card } from '../common/Card';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';
import { EmptyState } from '../common/EmptyState';
import { Download, Filter, Check, Eye, AlertCircle, Sparkles, GitCompare } from 'lucide-react';
import { useToast } from '../../context/ToastContext';

interface CompareTableProps {
  data: PaperComparisonRow[];
  allPapers: { id: string; title: string; year: number }[];
  selectedPaperIds: string[];
  onTogglePaper: (id: string) => void;
  onSelectAll: () => void;
  onClearAll: () => void;
}

export const CompareTable: React.FC<CompareTableProps> = ({
  data,
  allPapers,
  selectedPaperIds,
  onTogglePaper,
  onSelectAll,
  onClearAll
}) => {
  const { showToast } = useToast();
  const [highlightDiff, setHighlightDiff] = useState(false);

  const handleExportCSV = () => {
    const headers = ['Paper', 'Authors', 'Year', 'Method', 'Dataset', 'Model', 'Main Finding', 'Limitations', 'Metric'];
    const rows = data.map(r => [
      `"${r.paperTitle.replace(/"/g, '""')}"`,
      `"${r.authors}"`,
      r.year,
      `"${r.method.replace(/"/g, '""')}"`,
      `"${r.dataset.replace(/"/g, '""')}"`,
      `"${r.model.replace(/"/g, '""')}"`,
      `"${r.mainFinding.replace(/"/g, '""')}"`,
      `"${r.limitations.replace(/"/g, '""')}"`,
      `"${r.performanceMetric}"`
    ]);
    const csvContent = 'data:text/csv;charset=utf-8,' + [headers.join(','), ...rows.map(e => e.join(','))].join('\n');
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement('a');
    link.setAttribute('href', encodedUri);
    link.setAttribute('download', 'paperpilot_comparison_matrix.csv');
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    showToast('Comparison matrix exported as CSV', 'success');
  };

  return (
    <div className="space-y-4">
      {/* Paper Multiselector Bar */}
      <Card className="p-4 bg-white border border-[#E3E7ED] shadow-soft">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
          <div className="flex items-center gap-2">
            <Filter className="w-4 h-4 text-[#35415A]" />
            <span className="text-xs font-semibold text-[#202735]">
              Active Papers in Comparison Matrix ({selectedPaperIds.length} of {allPapers.length})
            </span>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <button
              onClick={onSelectAll}
              className="text-[#35415A] hover:text-[#202735] font-medium transition-colors cursor-pointer"
            >
              Select All
            </button>
            <span className="text-[#CBD2DC]">•</span>
            <button
              onClick={onClearAll}
              className="text-[#737D8C] hover:text-[#202735] transition-colors cursor-pointer"
            >
              Reset
            </button>
          </div>
        </div>

        {/* Paper Toggle Chips */}
        <div className="flex flex-wrap gap-1.5">
          {allPapers.map((paper) => {
            const isSelected = selectedPaperIds.includes(paper.id);
            return (
              <button
                key={paper.id}
                onClick={() => onTogglePaper(paper.id)}
                className={`text-xs px-2.5 py-1 rounded-md transition-all flex items-center gap-1.5 cursor-pointer ${
                  isSelected
                    ? 'bg-[#E0F8C7] text-[#202735] border border-[#B6D894] font-medium'
                    : 'bg-[#F5F6F8] text-[#737D8C] border border-[#E3E7ED] hover:border-[#35415A]/40 hover:text-[#202735]'
                }`}
              >
                <div
                  className={`w-2 h-2 rounded-full ${
                    isSelected ? 'bg-[#202735]' : 'bg-[#CBD2DC]'
                  }`}
                />
                <span className="truncate max-w-[200px] sm:max-w-[240px] text-left">
                  {paper.title} ({paper.year})
                </span>
              </button>
            );
          })}
        </div>
      </Card>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-1">
        <div className="flex items-center gap-2">
          <button
            onClick={() => setHighlightDiff(!highlightDiff)}
            className={`text-xs px-3 py-1.5 rounded-lg border transition-colors flex items-center gap-1.5 cursor-pointer ${
              highlightDiff
                ? 'bg-[#E0F8C7] text-[#202735] border-[#B6D894] font-medium'
                : 'bg-white text-[#737D8C] border-[#E3E7ED] hover:text-[#202735]'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>Highlight Method Differences</span>
          </button>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            leftIcon={<Download className="w-3.5 h-3.5" />}
            onClick={handleExportCSV}
          >
            Export CSV
          </Button>
        </div>
      </div>

      {/* Comparison Table Container */}
      {data.length === 0 ? (
        <EmptyState
          icon={GitCompare}
          title="No papers selected for comparison"
          description="Choose one or more papers from the selector above to populate the cross-paper comparison matrix."
          actionLabel="Select All Papers"
          onAction={onSelectAll}
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-[#E3E7ED] bg-white shadow-soft">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-[#202735] border-b border-[#35415A] text-white uppercase font-mono text-[11px] tracking-wider">
                <th className="p-3.5 font-semibold min-w-[240px] sticky left-0 bg-[#202735] z-10 border-r border-[#35415A]">
                  Paper &amp; Citation
                </th>
                <th className="p-3.5 font-semibold min-w-[200px]">Method</th>
                <th className="p-3.5 font-semibold min-w-[180px]">Dataset</th>
                <th className="p-3.5 font-semibold min-w-[180px]">Model Architecture</th>
                <th className="p-3.5 font-semibold min-w-[240px]">Main Finding</th>
                <th className="p-3.5 font-semibold min-w-[220px]">Reported Limitations</th>
                <th className="p-3.5 font-semibold min-w-[140px]">Reported Metric</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E3E7ED] text-[#202735]">
              {data.map((row) => (
                <tr
                  key={row.paperId}
                  className="hover:bg-[#F5F6F8]/80 transition-colors group"
                >
                  {/* Paper Title & Authors */}
                  <td className="p-3.5 sticky left-0 bg-white group-hover:bg-[#F5F6F8] z-10 border-r border-[#E3E7ED]">
                    <div className="font-semibold text-[#202735] leading-snug line-clamp-2">
                      {row.paperTitle}
                    </div>
                    <div className="text-[11px] text-[#737D8C] mt-1">
                      {row.authors} • <span className="font-mono">{row.year}</span>
                    </div>
                  </td>

                  {/* Method */}
                  <td className={`p-3.5 leading-relaxed ${highlightDiff ? 'bg-[#EFFCE1] text-[#202735]' : ''}`}>
                    <span className="font-medium text-[#202735] block">{row.method}</span>
                  </td>

                  {/* Dataset */}
                  <td className="p-3.5">
                    <Badge variant="outline" size="sm" className="font-mono text-[10px]">
                      {row.dataset}
                    </Badge>
                  </td>

                  {/* Model */}
                  <td className="p-3.5 font-mono text-[11px] text-[#35415A]">
                    {row.model}
                  </td>

                  {/* Main Finding */}
                  <td className="p-3.5 leading-relaxed text-[#202735]">
                    {row.mainFinding}
                  </td>

                  {/* Limitations */}
                  <td className="p-3.5 leading-relaxed text-[#737D8C]">
                    <div className="flex items-start gap-1.5">
                      <AlertCircle className="w-3.5 h-3.5 text-[#9C7228] shrink-0 mt-0.5" />
                      <span>{row.limitations}</span>
                    </div>
                  </td>

                  {/* Performance Metric */}
                  <td className="p-3.5">
                    <Badge variant="success" size="sm" className="font-mono text-[11px]">
                      {row.performanceMetric}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

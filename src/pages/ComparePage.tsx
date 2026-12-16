import React from 'react';
import { ComparativeAnalysisWorkspace } from '../components/studio/ComparativeAnalysisWorkspace';

export const ComparePage: React.FC = () => (
  <div className="space-y-6">
    <div className="border-b border-[#E3E7ED] pb-5">
      <p className="text-xs font-mono uppercase tracking-wider text-[#35415A] font-medium mb-1">
        Evidence-Based Matrix &amp; Ranking
      </p>
      <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
        Compare Research Papers
      </h1>
      <p className="text-sm text-[#737D8C] mt-1">
        Upload or select multiple papers to compare methodology, datasets, algorithms, metrics, strengths, limitations, and objective-based rankings.
      </p>
    </div>

    <ComparativeAnalysisWorkspace />
  </div>
);

import React from 'react';
import { ResearchGapsWorkspace } from '../components/studio/ResearchGapsWorkspace';

export const ResearchGapsPage: React.FC = () => (
  <div className="space-y-6">
    <div className="border-b border-[#E3E7ED] pb-5">
      <p className="text-xs font-mono uppercase tracking-wider text-[#35415A] font-medium mb-1">
        Library-Wide Gap Synthesis
      </p>
      <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
        Research Gaps &amp; Limitations
      </h1>
      <p className="text-sm text-[#737D8C] mt-1">
        Distinguishes limitations explicitly documented by paper authors from inferred cross-paper research gaps.
      </p>
    </div>

    <ResearchGapsWorkspace />
  </div>
);

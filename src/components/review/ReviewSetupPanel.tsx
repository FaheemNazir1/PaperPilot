import React, { useState } from 'react';
import { Card } from '../common/Card';
import { Button } from '../common/Button';
import { Badge } from '../common/Badge';
import { BookOpen, Sparkles, Sliders, Check } from 'lucide-react';

interface ReviewSetupPanelProps {
  onGenerate: (config: {
    topic: string;
    style: string;
    length: string;
    focusAreas: string[];
  }) => void;
  isGenerating: boolean;
}

export const ReviewSetupPanel: React.FC<ReviewSetupPanelProps> = ({
  onGenerate,
  isGenerating
}) => {
  const [topic, setTopic] = useState('Multimodal Physiological Stress Detection & Affective Computing');
  const [selectedStyle, setSelectedStyle] = useState('IEEE');
  const [selectedLength, setSelectedLength] = useState('Medium');
  const [focusAreas, setFocusAreas] = useState<string[]>([
    'Methods',
    'Results',
    'Limitations',
    'Research Gaps'
  ]);

  const styleOptions = ['IEEE', 'APA 7th', 'Nature', 'ACM', 'Harvard'];
  const lengthOptions = [
    { label: 'Brief', desc: 'Executive Summary (~800w)' },
    { label: 'Medium', desc: 'Systematic Synthesis (~1,800w)' },
    { label: 'Comprehensive', desc: 'Full Survey (~3,500w)' }
  ];
  const availableFocusAreas = [
    'Methods',
    'Results',
    'Limitations',
    'Research Gaps',
    'Dataset Benchmarks',
    'Theoretical Foundations'
  ];

  const toggleFocusArea = (area: string) => {
    if (focusAreas.includes(area)) {
      if (focusAreas.length > 1) {
        setFocusAreas(focusAreas.filter(a => a !== area));
      }
    } else {
      setFocusAreas([...focusAreas, area]);
    }
  };

  const handleGenerateClick = () => {
    onGenerate({
      topic,
      style: selectedStyle,
      length: selectedLength,
      focusAreas
    });
  };

  return (
    <Card className="p-6">
      <div className="flex items-center justify-between pb-4 border-b border-[#E3E7ED] mb-5">
        <div className="flex items-center gap-2.5">
          <div className="p-1.5 rounded-lg bg-[#E0F8C7] text-[#202735] border border-[#B6D894]">
            <Sliders className="w-4 h-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-[#202735]">
              Review Configuration &amp; Scope
            </h3>
            <p className="text-xs text-[#737D8C]">
              Configure parameters for automated multi-paper synthesis
            </p>
          </div>
        </div>

        <Badge variant="accent" size="sm" className="font-mono">
          10 Papers Selected
        </Badge>
      </div>

      {/* Synthesis Step Pipeline */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-1.5 pb-4 mb-4 border-b border-[#E3E7ED] text-center font-mono text-[10px]">
        <div className="p-1.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] text-[#35415A] font-semibold">
          1. Select Papers
        </div>
        <div className="p-1.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] text-[#35415A] font-semibold">
          2. Choose Topic
        </div>
        <div className="p-1.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] text-[#35415A] font-semibold">
          3. Review Style
        </div>
        <div className="p-1.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] text-[#35415A] font-semibold">
          4. Select Focus
        </div>
        <div className="p-1.5 rounded bg-[#E0F8C7] border border-[#B6D894] text-[#202735] font-semibold col-span-2 sm:col-span-1">
          5. Generate Review
        </div>
      </div>

      <div className="space-y-4">
        {/* Research Topic Input */}
        <div>
          <label className="block text-xs font-semibold text-[#202735] uppercase tracking-wider mb-1.5">
            Research Topic or Question
          </label>
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            className="w-full bg-[#F5F6F8] border border-[#E3E7ED] rounded-lg px-3.5 py-2 text-xs text-[#202735] placeholder-[#737D8C] focus:outline-none focus:ring-2 focus:ring-[#B6D894] font-sans"
            placeholder="e.g. Multimodal Deep Learning for Climate & Environmental Modeling"
          />
        </div>

        {/* Style & Length Selectors */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* Citation / Review Style */}
          <div>
            <label className="block text-xs font-semibold text-[#202735] uppercase tracking-wider mb-1.5">
              Citation &amp; Publishing Style
            </label>
            <div className="flex flex-wrap gap-1.5">
              {styleOptions.map((style) => (
                <button
                  key={style}
                  type="button"
                  onClick={() => setSelectedStyle(style)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer ${
                    selectedStyle === style
                      ? 'bg-[#202735] text-white font-semibold shadow-soft'
                      : 'bg-[#F5F6F8] text-[#737D8C] hover:text-[#202735] border border-[#E3E7ED]'
                  }`}
                >
                  {style}
                </button>
              ))}
            </div>
          </div>

          {/* Review Length */}
          <div>
            <label className="block text-xs font-semibold text-[#202735] uppercase tracking-wider mb-1.5">
              Synthesis Depth &amp; Length
            </label>
            <div className="flex flex-wrap gap-1.5">
              {lengthOptions.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => setSelectedLength(item.label)}
                  title={item.desc}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer ${
                    selectedLength === item.label
                      ? 'bg-[#202735] text-white font-semibold shadow-soft'
                      : 'bg-[#F5F6F8] text-[#737D8C] hover:text-[#202735] border border-[#E3E7ED]'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Focus Areas Multi-select Chips */}
        <div>
          <label className="block text-xs font-semibold text-[#202735] uppercase tracking-wider mb-1.5">
            Key Focus Areas
          </label>
          <div className="flex flex-wrap gap-2">
            {availableFocusAreas.map((area) => {
              const selected = focusAreas.includes(area);
              return (
                <button
                  key={area}
                  type="button"
                  onClick={() => toggleFocusArea(area)}
                  className={`px-2.5 py-1 rounded-md text-xs transition-colors flex items-center gap-1.5 cursor-pointer ${
                    selected
                      ? 'bg-[#E0F8C7] text-[#202735] border border-[#B6D894] font-medium'
                      : 'bg-white text-[#737D8C] border border-[#E3E7ED] hover:border-[#35415A]/40 hover:text-[#202735]'
                  }`}
                >
                  {selected && <Check className="w-3 h-3 text-[#202735]" />}
                  <span>{area}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Primary CTA Button */}
        <div className="pt-3 border-t border-[#E3E7ED] flex items-center justify-between">
          <span className="text-[11px] text-[#737D8C] font-mono">
            Grounding across indexed full-text papers
          </span>
          <Button
            variant="primary"
            size="md"
            isLoading={isGenerating}
            leftIcon={<Sparkles className="w-4 h-4" />}
            onClick={handleGenerateClick}
          >
            {isGenerating ? 'Synthesizing Literature Review...' : 'Generate Literature Review'}
          </Button>
        </div>
      </div>
    </Card>
  );
};

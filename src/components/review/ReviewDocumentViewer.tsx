import React, { useState } from 'react';
import { LiteratureReview, ReviewReference } from '../../types';
import { Card } from '../common/Card';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';
import { Modal } from '../common/Modal';
import { Download, Copy, Check, FileText, BookMarked, Bookmark, Printer } from 'lucide-react';
import { useToast } from '../../context/ToastContext';
import { useNavigate } from 'react-router-dom';
import { downloadDocx, downloadMarkdown, downloadPlainText } from '../../lib/export';

interface ReviewDocumentViewerProps {
  review: LiteratureReview;
}

export const ReviewDocumentViewer: React.FC<ReviewDocumentViewerProps> = ({ review }) => {
  const { showToast } = useToast();
  const navigate = useNavigate();
  const [copied, setCopied] = useState(false);
  const [exportingDocx, setExportingDocx] = useState(false);
  const [activeReference, setActiveReference] = useState<ReviewReference | null>(null);

  const refsList = review.references.map((r) => `${r.citationId} ${r.text}`);

  const handleCopy = async () => {
    const fullText =
      `${review.title}\n\n` +
      (review.abstract ? `Abstract:\n${review.abstract}\n\n` : '') +
      review.sections.map((s) => `${s.title}\n${s.content}`).join('\n\n') +
      `\n\nReferences\n` +
      refsList.join('\n');

    await navigator.clipboard.writeText(fullText);
    setCopied(true);
    showToast('Literature review copied to clipboard', 'success');
    setTimeout(() => setCopied(false), 2000);
  };

  const handleExport = async (format: 'PDF' | 'DOCX' | 'Markdown' | 'TXT') => {
    if (format === 'Markdown') {
      downloadMarkdown(review.title, review.generatedAt, review.sections, refsList, 'paperpilot-review.md');
      showToast('Exported Markdown file', 'success');
      return;
    }
    if (format === 'TXT') {
      downloadPlainText(review.title, review.generatedAt, review.sections, refsList, 'paperpilot-review.txt');
      showToast('Exported plain text file', 'success');
      return;
    }
    if (format === 'PDF') {
      window.print();
      return;
    }
    setExportingDocx(true);
    try {
      await downloadDocx({
        kind: 'general_review',
        title: review.title,
        subtitle: `Generated ${review.generatedAt}`,
        sections: review.sections,
        references: refsList,
        filename: 'paperpilot-review.docx',
      });
      showToast('Exported valid DOCX document', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'DOCX export failed', 'error');
    } finally {
      setExportingDocx(false);
    }
  };

  const renderInteractiveText = (text: string) => {
    const parts = text.split(/(\[\d+(?:,\s*\d+)*\])/g);
    return parts.map((part, idx) => {
      const match = part.match(/^\[(\d+)\]$/);
      if (match) {
        const citationId = part;
        const refItem = review.references.find((r) => r.citationId === citationId);
        return (
          <button
            key={idx}
            type="button"
            onClick={() => setActiveReference(refItem || { citationId, text: 'Reference source from supplied library.' })}
            className="inline-flex items-center mx-0.5 px-1.5 py-0.2 rounded bg-[#E0F8C7] hover:bg-[#B6D894] text-[#202735] border border-[#B6D894] text-[11px] font-mono font-medium transition-colors align-baseline cursor-pointer"
            title={`View reference ${citationId}`}
          >
            {part}
          </button>
        );
      }
      return <React.Fragment key={idx}>{part}</React.Fragment>;
    });
  };

  return (
    <div className="space-y-4">
      <div className="no-print flex flex-wrap items-center justify-between gap-3 p-3 bg-white border border-[#E3E7ED] rounded-xl shadow-soft">
        <div className="flex items-center gap-2">
          <Badge variant="accent">{review.reviewStyle} Format</Badge>
          <span className="text-[11px] font-mono text-[#737D8C]">Generated {review.generatedAt}</span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            leftIcon={copied ? <Check className="w-3.5 h-3.5 text-[#3E6B47]" /> : <Copy className="w-3.5 h-3.5" />}
            onClick={handleCopy}
          >
            {copied ? 'Copied' : 'Copy'}
          </Button>
          <Button variant="outline" size="sm" leftIcon={<FileText className="w-3.5 h-3.5" />} onClick={() => handleExport('Markdown')}>
            Markdown
          </Button>
          <Button variant="outline" size="sm" onClick={() => handleExport('TXT')}>
            TXT
          </Button>
          <Button variant="outline" size="sm" isLoading={exportingDocx} leftIcon={<Download className="w-3.5 h-3.5" />} onClick={() => handleExport('DOCX')}>
            DOCX
          </Button>
          <Button variant="secondary" size="sm" leftIcon={<Printer className="w-3.5 h-3.5" />} onClick={() => handleExport('PDF')}>
            Print / PDF
          </Button>
        </div>
      </div>

      <Card className="p-8 sm:p-10 max-w-4xl mx-auto">
        <div className="border-b border-[#E3E7ED] pb-5 mb-6">
          <span className="text-xs font-mono uppercase tracking-widest text-[#35415A] font-semibold block mb-1.5">
            Structured Literature Review Synthesis
          </span>
          <h1 className="text-xl sm:text-2xl font-semibold font-serif text-[#202735] leading-tight mb-2">
            {review.title}
          </h1>
          <div className="flex flex-wrap items-center gap-3 text-xs text-[#737D8C] font-mono">
            <span>{review.paperCount} Referenced Studies</span>
            <span>·</span>
            <span>Style: {review.reviewStyle}</span>
          </div>
        </div>

        {review.abstract && (
          <div className="mb-6 p-4 bg-[#F5F6F8] rounded-xl border border-[#E3E7ED]">
            <h3 className="text-xs font-semibold text-[#202735] uppercase font-mono tracking-wider mb-1.5 flex items-center gap-1.5">
              <Bookmark className="w-3.5 h-3.5 text-[#35415A]" />
              Abstract
            </h3>
            <p className="text-sm text-[#202735] leading-relaxed italic">{review.abstract}</p>
          </div>
        )}

        <div className="space-y-6 text-sm text-[#202735] leading-relaxed">
          {review.sections.map((section) => (
            <div key={section.id} id={section.id}>
              <h2 className="text-base sm:text-lg font-semibold font-serif text-[#202735] mb-2 border-b border-[#E3E7ED] pb-1">
                {section.title}
              </h2>
              <div className="whitespace-pre-line leading-relaxed">{renderInteractiveText(section.content)}</div>
            </div>
          ))}

          <div id="references" className="pt-5 border-t border-[#E3E7ED]">
            <h2 className="text-base sm:text-lg font-semibold font-serif text-[#202735] mb-3 flex items-center gap-2">
              <BookMarked className="w-4 h-4 text-[#35415A]" />
              <span>References</span>
            </h2>
            <ol className="space-y-2 text-xs font-mono">
              {review.references.map((ref) => (
                <li
                  key={ref.citationId}
                  className="flex items-start gap-2.5 bg-[#F5F6F8] p-2.5 rounded-lg border border-[#E3E7ED] hover:border-[#B6D894] transition-colors cursor-pointer"
                  onClick={() => setActiveReference(ref)}
                >
                  <span className="text-[#35415A] font-bold shrink-0">{ref.citationId}</span>
                  <span className="text-[#202735] flex-1">{ref.text}</span>
                </li>
              ))}
            </ol>
          </div>
        </div>
      </Card>

      <Modal
        isOpen={!!activeReference}
        onClose={() => setActiveReference(null)}
        title={`Reference Source ${activeReference?.citationId}`}
        subtitle="Bibliographic metadata and library linkage"
        maxWidth="md"
      >
        {activeReference && (
          <div className="space-y-4 text-xs text-[#202735]">
            <div className="p-3.5 bg-[#F5F6F8] rounded-xl border border-[#E3E7ED] leading-relaxed">
              {activeReference.text}
            </div>
            <div className="flex items-center justify-between pt-2 border-t border-[#E3E7ED]">
              <span className="text-[11px] font-mono text-[#737D8C]">
                {activeReference.paperId ? 'In your library' : 'External citation'}
              </span>
              <div className="flex items-center gap-2">
                {activeReference.paperId && (
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => {
                      const pid = activeReference.paperId!;
                      setActiveReference(null);
                      navigate(`/papers?paper=${encodeURIComponent(pid)}`);
                    }}
                  >
                    Open in Library
                  </Button>
                )}
                <Button variant="outline" size="sm" onClick={() => setActiveReference(null)}>
                  Close
                </Button>
              </div>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};

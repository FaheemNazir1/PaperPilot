import React, { useEffect, useState } from 'react';
import { AlertCircle, Download, FileSpreadsheet, FileText, Loader2, Presentation, Table } from 'lucide-react';
import { api } from '../../lib/api';
import { triggerDownload } from '../../lib/export';
import { DocumentContentPreview as DocumentContentData } from '../../types';
import { Badge } from '../common/Badge';
import { Button } from '../common/Button';

interface Props {
  paperId: string;
  filename: string;
  fileType: string;
  initialUnit?: number;
}

export const DocumentContentPreview: React.FC<Props> = ({ paperId, filename, fileType, initialUnit = 1 }) => {
  const [data, setData] = useState<DocumentContentData | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'units' | 'tables' | 'raw'>('units');

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .getDocumentContent(paperId)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          if (res.tables.length > 0 && (res.fileType === 'xlsx' || res.fileType === 'csv')) {
            setActiveTab('tables');
          } else {
            setActiveTab('units');
          }
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Could not load document preview.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [paperId]);

  const handleDownload = async () => {
    setDownloading(true);
    try {
      const { blob, filename: dlName } = await api.downloadPaperFile(paperId);
      triggerDownload(blob, dlName || filename);
    } finally {
      setDownloading(false);
    }
  };

  if (loading) {
    return (
      <div className="py-14 text-center space-y-2.5 text-sm text-[#737D8C]">
        <Loader2 className="w-5 h-5 animate-spin text-[#35415A] mx-auto" />
        <p>Loading extracted {fileType.toUpperCase()} content…</p>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div role="alert" className="rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-4 text-xs text-[#9B3B42] flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error || 'Preview is unavailable for this document.'}</span>
        </div>
        <Button size="sm" variant="outline" isLoading={downloading} leftIcon={<Download className="w-3.5 h-3.5" />} onClick={handleDownload}>
          Download Original
        </Button>
      </div>
    );
  }

  const isTabular = data.fileType === 'xlsx' || data.fileType === 'csv';
  const Icon = isTabular ? FileSpreadsheet : data.fileType === 'pptx' ? Presentation : FileText;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 bg-[#F5F6F8] border border-[#E3E7ED] rounded-xl px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#202735]">
          <Icon className="w-4 h-4 text-[#35415A]" />
          <span className="font-semibold">{data.originalFilename || filename}</span>
          <Badge variant="accent" size="sm">
            {data.fileType.toUpperCase()}
          </Badge>
          <span className="text-[#737D8C]">
            {data.pageCount} {data.unitLabel}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {data.tables.length > 0 && (
            <Button
              size="sm"
              variant={activeTab === 'tables' ? 'primary' : 'outline'}
              leftIcon={<Table className="w-3.5 h-3.5" />}
              onClick={() => setActiveTab('tables')}
            >
              Tables ({data.tables.length})
            </Button>
          )}
          <Button size="sm" variant={activeTab === 'units' ? 'primary' : 'outline'} onClick={() => setActiveTab('units')}>
            Structured ({data.units.length})
          </Button>
          <Button size="sm" variant={activeTab === 'raw' ? 'primary' : 'outline'} onClick={() => setActiveTab('raw')}>
            Full Text
          </Button>
          <Button
            size="sm"
            variant="secondary"
            isLoading={downloading}
            leftIcon={<Download className="w-3.5 h-3.5" />}
            onClick={handleDownload}
          >
            Download
          </Button>
        </div>
      </div>

      {activeTab === 'tables' && data.tables.length > 0 && (
        <div className="space-y-4 max-h-[58vh] overflow-y-auto pr-1">
          {data.tables.map((t, idx) => (
            <div key={idx} className="rounded-xl border border-[#E3E7ED] bg-white overflow-hidden">
              <div className="flex items-center justify-between gap-2 px-3.5 py-2 bg-[#F5F6F8] border-b border-[#E3E7ED] text-xs">
                <span className="font-semibold text-[#202735]">
                  {t.sheetName || t.section || `Table ${t.tableIndex || idx + 1}`}
                </span>
                <span className="font-mono text-[#737D8C]">{t.locationLabel}</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left border-collapse">
                  <thead className="bg-[#F5F6F8]/70 text-[#35415A]">
                    <tr>
                      {t.headers.map((h, hi) => (
                        <th key={hi} className="px-3 py-2 border-b border-[#E3E7ED] font-semibold whitespace-nowrap">
                          {h || `Col ${hi + 1}`}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E3E7ED]">
                    {t.rows.map((row, ri) => (
                      <tr key={ri} className="hover:bg-[#F5F6F8]/60">
                        {t.headers.map((_, ci) => (
                          <td key={ci} className="px-3 py-1.5 text-[#202735] whitespace-nowrap max-w-[16rem] truncate" title={row[ci] ?? ''}>
                            {row[ci] ?? ''}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </div>
      )}

      {activeTab === 'units' && (
        <div className="space-y-3 max-h-[58vh] overflow-y-auto pr-1">
          {data.units.length === 0 ? (
            <pre className="whitespace-pre-wrap text-xs text-[#202735] bg-[#F5F6F8] p-4 rounded-xl border border-[#E3E7ED] font-sans leading-relaxed">
              {data.cleanedText || data.originalText || 'No extracted units available.'}
            </pre>
          ) : (
            data.units.map((u) => {
              const highlighted = initialUnit > 0 && u.unitIndex === initialUnit;
              return (
                <div
                  key={u.unitIndex}
                  className={`rounded-xl border p-4 space-y-1.5 ${
                    highlighted ? 'border-[#B6D894] bg-[#EFFCE1]/60' : 'border-[#E3E7ED] bg-white'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="text-xs font-semibold text-[#202735]">{u.heading}</h4>
                    <Badge variant={highlighted ? 'lime' : 'neutral'} size="sm" className="font-mono">
                      {u.locationLabel}
                    </Badge>
                  </div>
                  <p className="text-xs text-[#202735] whitespace-pre-wrap leading-relaxed">{u.text}</p>
                </div>
              );
            })
          )}
        </div>
      )}

      {activeTab === 'raw' && (
        <pre className="max-h-[58vh] overflow-y-auto whitespace-pre-wrap text-xs text-[#202735] bg-[#F5F6F8] p-4 rounded-xl border border-[#E3E7ED] font-mono leading-relaxed">
          {data.originalText || data.cleanedText}
        </pre>
      )}
    </div>
  );
};

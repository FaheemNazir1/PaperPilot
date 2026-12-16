import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, CheckCircle2, FileText, Sparkles, Upload, X } from 'lucide-react';
import { DropZone } from '../components/upload/DropZone';
import { Button } from '../components/common/Button';
import { Badge } from '../components/common/Badge';
import { api, MAX_UPLOAD_MB } from '../lib/api';
import { useLibrary } from '../contexts/LibraryContext';
import { useToast } from '../context/ToastContext';
import { formatBytes, formatDate, formatFileSize } from '../lib/utils';
import { FORMAT_META, getExtension, isSupportedUploadFile } from '../lib/documents';
import { Paper, UploadResult } from '../types';

interface SelectedFile {
  key: string;
  file: File;
  error?: string;
}

interface RejectedFile {
  name: string;
  reason: string;
}

const MAX_BYTES = MAX_UPLOAD_MB * 1024 * 1024;
const fileKey = (f: File) => `${f.name}:${f.size}:${f.lastModified}`;

export const UploadPage: React.FC = () => {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const { refresh } = useLibrary();

  const [selected, setSelected] = useState<SelectedFile[]>([]);
  const [rejected, setRejected] = useState<RejectedFile[]>([]);
  const [duplicates, setDuplicates] = useState<UploadResult[]>([]);
  const [uploaded, setUploaded] = useState<Paper[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const [progressPct, setProgressPct] = useState(0);
  const [requestError, setRequestError] = useState<string | null>(null);

  const handleFilesSelected = (files: File[]) => {
    const accepted: SelectedFile[] = [];
    const problems: RejectedFile[] = [];
    const known = new Set(selected.map((s) => s.key));

    for (const file of files) {
      const key = fileKey(file);
      if (!isSupportedUploadFile(file)) {
        problems.push({
          name: file.name,
          reason: 'Unsupported format. Allowed: PDF, DOCX, DOC, TXT, MD, PPTX, XLSX, CSV.',
        });
      } else if (file.size === 0) problems.push({ name: file.name, reason: 'The file is empty.' });
      else if (file.size > MAX_BYTES)
        problems.push({ name: file.name, reason: `Larger than the ${MAX_UPLOAD_MB} MB limit (${formatFileSize(file.size)}).` });
      else if (!known.has(key)) {
        known.add(key);
        accepted.push({ key, file });
      }
    }

    setRejected(problems);
    setRequestError(null);
    if (accepted.length > 0) setSelected((prev) => [...prev, ...accepted]);
  };

  const handleRemove = (key: string) => {
    setSelected((prev) => prev.filter((s) => s.key !== key));
  };

  const handleUpload = async () => {
    if (selected.length === 0 || isUploading) return;
    setIsUploading(true);
    setProgressPct(25);
    setRequestError(null);
    setRejected([]);
    setDuplicates([]);

    const batch = selected;
    try {
      setProgressPct(55);
      const { items, papers } = await api.uploadPapers(batch.map((s) => s.file), true);
      setProgressPct(90);

      const failed: SelectedFile[] = [];
      const dupItems: UploadResult[] = [];
      batch.forEach((entry, i) => {
        const item = items[i];
        if (!item) {
          failed.push({ ...entry, error: 'This file was not uploaded.' });
        } else if (item.status === 'duplicate') {
          if (!item.paperId) {
            failed.push({ ...entry, error: item.error || 'Duplicate record could not be accessed.' });
          } else {
            dupItems.push(item);
          }
        } else if (item.status !== 'uploaded' || !item.paperId) {
          failed.push({ ...entry, error: item.error || 'This file was not uploaded.' });
        }
      });

      const okCount = papers.length;
      if (okCount > 0 || dupItems.length > 0) await refresh();
      setSelected(failed);
      setDuplicates(dupItems);
      if (okCount > 0) {
        setUploaded((prev) => [...papers, ...prev]);
      }
      setProgressPct(100);

      if (okCount > 0) {
        showToast(okCount === 1 ? 'Document uploaded' : `${okCount} documents uploaded`, 'success');
      }
      if (dupItems.length > 0) {
        showToast(
          dupItems.some((d) => d.recovered)
            ? 'Restored missing file for existing document in your library'
            : `${dupItems.length} duplicate document(s) already in your library`,
          'info',
        );
      }
      if (failed.length > 0) {
        showToast(`${failed.length} file${failed.length === 1 ? '' : 's'} could not be uploaded`, 'error');
      }
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : 'Upload failed. Please try again.');
    } finally {
      setIsUploading(false);
      setTimeout(() => setProgressPct(0), 500);
    }
  };

  const hasFailures = selected.some((s) => s.error);

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
          Upload Documents
        </h1>
        <p className="text-sm text-[#737D8C] mt-1">
          Upload PDF, Word (.docx/.doc), TXT, Markdown (.md), PowerPoint (.pptx), Excel (.xlsx), or CSV datasets. Duplicate files are detected automatically by SHA-256 content hash.
        </p>
      </div>

      <DropZone onFilesSelected={handleFilesSelected} maxSizeMb={MAX_UPLOAD_MB} disabled={isUploading} />

      {isUploading && (
        <div className="rounded-xl border border-[#E3E7ED] bg-white p-4 shadow-soft space-y-2">
          <div className="flex items-center justify-between text-xs text-[#202735] font-medium">
            <span>Uploading, validating format signatures &amp; extracting structure…</span>
            <span className="font-mono">{progressPct}%</span>
          </div>
          <div className="h-2 w-full rounded-full bg-[#F5F6F8] overflow-hidden">
            <div
              className="h-full bg-[#B6D894] transition-all duration-300"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      )}

      {rejected.length > 0 && (
        <div role="alert" className="rounded-xl border border-[#E7D4A6] bg-[#FBF4E4] p-4 text-sm text-[#7D5817] space-y-1">
          <div className="font-semibold">Some files were not added</div>
          <ul className="text-xs space-y-0.5">
            {rejected.map((r, i) => (
              <li key={`${r.name}-${i}`}>
                <span className="font-medium">{r.name}</span> — {r.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {duplicates.length > 0 && (
        <div role="status" className="rounded-xl border border-[#B6D894] bg-[#EFFCE1] p-4 text-sm text-[#202735] space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-semibold">Already in My Research Papers</div>
            <Button variant="ghost" size="sm" onClick={() => navigate('/papers')}>
              Go to My Research Papers
            </Button>
          </div>
          <ul className="text-xs text-[#35415A] space-y-2">
            {duplicates.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white/80 border border-[#B6D894]/70 px-3 py-2">
                <span className="min-w-0">
                  <strong className="text-[#202735]">{d.paper?.title || d.title || d.name}</strong> — {d.error}
                </span>
                {d.paperId && (
                  <div className="flex items-center gap-1.5 shrink-0">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => navigate(`/papers?paper=${encodeURIComponent(d.paperId!)}`)}
                    >
                      Open Document
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                      onClick={() => navigate(`/summarizer?paper=${encodeURIComponent(d.paperId!)}`)}
                    >
                      Summarize
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {selected.length > 0 && (
        <section aria-label="Selected files" className="space-y-3">
          <h2 className="text-sm font-semibold text-[#202735]">
            {selected.length} file{selected.length === 1 ? '' : 's'} ready to upload
          </h2>
          <ul className="divide-y divide-[#E3E7ED] rounded-xl border border-[#E3E7ED] bg-white shadow-soft">
            {selected.map((s) => (
              <li key={s.key} className="flex items-start gap-3 px-4 py-3">
                <FileText className="w-4 h-4 mt-0.5 text-[#35415A] shrink-0" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-[#202735] truncate" title={s.file.name}>
                      {s.file.name}
                    </span>
                    <span className="text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-[#F5F6F8] border border-[#E3E7ED] text-[#35415A]">
                      {FORMAT_META[getExtension(s.file.name).slice(1)]?.label || 'DOC'}
                    </span>
                  </div>
                  <div className="text-xs text-[#737D8C]">{formatBytes(s.file.size)}</div>
                  {s.error && (
                    <div className="mt-1 flex items-center gap-1.5 text-xs text-[#9B3B42]">
                      <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                      <span>{s.error}</span>
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => handleRemove(s.key)}
                  disabled={isUploading}
                  aria-label={`Remove ${s.file.name}`}
                  className="p-1 rounded text-[#737D8C] hover:text-[#202735] hover:bg-[#F5F6F8] disabled:opacity-40"
                >
                  <X className="w-4 h-4" />
                </button>
              </li>
            ))}
          </ul>

          {requestError && (
            <div role="alert" className="flex items-start gap-2 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-3 text-sm text-[#9B3B42]">
              <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
              <div>
                <div className="font-semibold">Upload failed</div>
                <div className="text-xs">{requestError}</div>
              </div>
            </div>
          )}

          <div className="flex items-center justify-end gap-3">
            <Button
              variant="primary"
              size="md"
              isLoading={isUploading}
              leftIcon={<Upload className="w-4 h-4" />}
              onClick={handleUpload}
            >
              {isUploading
                ? 'Uploading…'
                : requestError || hasFailures
                  ? 'Retry upload'
                  : `Upload ${selected.length === 1 ? 'paper' : `${selected.length} papers`}`}
            </Button>
          </div>
        </section>
      )}

      {uploaded.length > 0 && (
        <section aria-label="Upload results" className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[#202735]">Uploaded Papers</h2>
            <Button variant="ghost" size="sm" onClick={() => navigate('/papers')}>
              Go to My Research Papers
            </Button>
          </div>
          {uploaded.map((paper) => (
            <div key={paper.id} className="rounded-xl border border-[#B6D894] bg-white p-4 shadow-soft">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-sm font-semibold text-[#265231]">
                  <CheckCircle2 className="w-4 h-4 text-[#3E6B47]" />
                  <span>{paper.originalFilename || paper.title}</span>
                </div>
                <Badge variant="success">Stored · {paper.pageCount ?? '—'} pages</Badge>
              </div>
              <div className="mt-2 text-xs text-[#737D8C] flex flex-wrap gap-x-4 gap-y-1">
                <span>Size: {formatBytes(paper.sizeBytes)}</span>
                <span>Uploaded: {paper.uploadedAt ? formatDate(paper.uploadedAt) : '—'}</span>
              </div>
              <div className="mt-4 flex flex-wrap justify-end gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => navigate(`/papers?paper=${encodeURIComponent(paper.id)}`)}
                >
                  Open PDF &amp; Details
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                  onClick={() => navigate(`/summarizer?paper=${encodeURIComponent(paper.id)}`)}
                >
                  Generate Structured Summary
                </Button>
              </div>
            </div>
          ))}
        </section>
      )}
    </div>
  );
};

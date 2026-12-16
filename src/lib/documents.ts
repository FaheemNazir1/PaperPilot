import { ChatCitation, Paper, StructuredPaperSummary, SummaryPageCitation } from '../types';

export const SUPPORTED_EXTENSIONS = ['.pdf', '.docx', '.doc', '.txt', '.md', '.pptx', '.xlsx', '.csv'] as const;

export const SUPPORTED_ACCEPT =
  '.pdf,.docx,.doc,.txt,.md,.pptx,.xlsx,.csv,' +
  'application/pdf,' +
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document,' +
  'application/msword,' +
  'text/plain,' +
  'text/markdown,' +
  'application/vnd.openxmlformats-officedocument.presentationml.presentation,' +
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,' +
  'text/csv';

export const FORMAT_META: Record<string, { label: string; badgeVariant: 'navy' | 'accent' | 'lime' | 'success' | 'warning' | 'neutral'; unitLabel: string }> = {
  pdf: { label: 'PDF', badgeVariant: 'navy', unitLabel: 'pages' },
  docx: { label: 'DOCX', badgeVariant: 'accent', unitLabel: 'sections' },
  doc: { label: 'DOC', badgeVariant: 'accent', unitLabel: 'sections' },
  txt: { label: 'TXT', badgeVariant: 'neutral', unitLabel: 'sections' },
  md: { label: 'MD', badgeVariant: 'neutral', unitLabel: 'sections' },
  pptx: { label: 'PPTX', badgeVariant: 'warning', unitLabel: 'slides' },
  xlsx: { label: 'XLSX', badgeVariant: 'success', unitLabel: 'sheets' },
  csv: { label: 'CSV', badgeVariant: 'lime', unitLabel: 'row blocks' },
};

export function getExtension(filename?: string | null): string {
  const name = (filename || '').trim().toLowerCase();
  const dot = name.lastIndexOf('.');
  return dot >= 0 ? name.slice(dot) : '';
}

export function getDocumentType(paper?: Pick<Paper, 'fileType' | 'originalFilename'> | null): string {
  if (paper?.fileType) return paper.fileType.toLowerCase();
  const ext = getExtension(paper?.originalFilename);
  return ext ? ext.slice(1) : 'pdf';
}

export function isSupportedUploadFile(file: File): boolean {
  const ext = getExtension(file.name);
  return (SUPPORTED_EXTENSIONS as readonly string[]).includes(ext);
}

export function formatUnitCount(count?: number | null, fileType?: string | null, unitLabel?: string | null): string {
  if (!count) return '';
  const ft = (fileType || 'pdf').toLowerCase();
  const rawLabel = unitLabel || FORMAT_META[ft]?.unitLabel || 'pages';
  if (count === 1) {
    return `1 ${rawLabel.replace(/s$/, '')}`;
  }
  return `${count} ${rawLabel}`;
}

export function formatSummaryCitationLocation(c: SummaryPageCitation, fileType?: string | null): string {
  if (c.locationLabel) return c.locationLabel;
  const ft = (fileType || c.locationType?.split('_')[0] || 'pdf').toLowerCase();
  if (ft === 'pptx') return `Slide ${c.page}`;
  if (ft === 'xlsx') return `Sheet ${c.page}`;
  if (ft === 'csv') return `Block ${c.page}`;
  if (ft === 'pdf') return `p. ${c.page}`;
  return `Section ${c.page}`;
}

export function formatChatCitationLocation(c: ChatCitation): string {
  if (c.locationLabel) return c.locationLabel;
  if (c.locationType && c.locationType !== 'pdf_page') {
    return c.section || `Section ${c.pageStart}`;
  }
  return c.pageStart === c.pageEnd ? `p. ${c.pageStart}` : `pp. ${c.pageStart}–${c.pageEnd}`;
}

export function getSummaryFieldLabel(
  key: keyof StructuredPaperSummary['structured'],
  defaultLabel: string,
  fieldLabels?: Record<string, string>,
): string {
  return fieldLabels?.[key] || defaultLabel;
}

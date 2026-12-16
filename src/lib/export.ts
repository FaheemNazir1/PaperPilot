import { api } from './api';

export interface ExportSection {
  title: string;
  content: string;
}

export interface ExportTable {
  headers: string[];
  rows: string[][];
}

export function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function buildMarkdownReport(
  title: string,
  subtitle: string,
  sections: ExportSection[],
  references: string[],
  table?: ExportTable | null,
): string {
  const lines: string[] = [`# ${title}`];
  if (subtitle) lines.push(`_${subtitle}_`);
  lines.push('');

  for (const sec of sections) {
    lines.push(`## ${sec.title}`, '', sec.content, '');
  }

  if (table && table.headers.length > 0 && table.rows.length > 0) {
    lines.push('## Comparison Matrix', '');
    lines.push(`| ${table.headers.join(' | ')} |`);
    lines.push(`| ${table.headers.map(() => '---').join(' | ')} |`);
    for (const row of table.rows) {
      lines.push(`| ${row.map((c) => String(c ?? '').replace(/\|/g, '\\|').replace(/\n+/g, ' ')).join(' | ')} |`);
    }
    lines.push('');
  }

  if (references.length > 0) {
    lines.push('## References', '');
    for (const ref of references) {
      lines.push(`- ${ref}`);
    }
    lines.push('');
  }

  return lines.join('\n');
}

export function buildPlainTextReport(
  title: string,
  subtitle: string,
  sections: ExportSection[],
  references: string[],
  table?: ExportTable | null,
): string {
  const lines: string[] = [title, '='.repeat(Math.min(72, Math.max(12, title.length)))];
  if (subtitle) lines.push(subtitle);
  lines.push('');

  for (const sec of sections) {
    lines.push(sec.title.toUpperCase(), '-'.repeat(Math.min(50, sec.title.length)), sec.content, '');
  }

  if (table && table.headers.length > 0 && table.rows.length > 0) {
    lines.push('COMPARISON MATRIX', '-----------------');
    for (const row of table.rows) {
      lines.push(`${row[0]}:`);
      table.headers.slice(1).forEach((h, idx) => {
        lines.push(`  - ${h}: ${row[idx + 1] ?? ''}`);
      });
      lines.push('');
    }
  }

  if (references.length > 0) {
    lines.push('REFERENCES', '----------', ...references, '');
  }

  return lines.join('\n');
}

export function downloadMarkdown(
  title: string,
  subtitle: string,
  sections: ExportSection[],
  references: string[],
  filename: string,
  table?: ExportTable | null,
): void {
  const md = buildMarkdownReport(title, subtitle, sections, references, table);
  triggerDownload(new Blob([md], { type: 'text/markdown;charset=utf-8' }), filename);
}

export function downloadPlainText(
  title: string,
  subtitle: string,
  sections: ExportSection[],
  references: string[],
  filename: string,
  table?: ExportTable | null,
): void {
  const txt = buildPlainTextReport(title, subtitle, sections, references, table);
  triggerDownload(new Blob([txt], { type: 'text/plain;charset=utf-8' }), filename);
}

export interface RichExportPayload {
  kind: string;
  title: string;
  subtitle?: string;
  topic?: string;
  selectedPapers?: string[];
  generatedAt?: string;
  sections: ExportSection[];
  table?: ExportTable | null;
  references?: string[];
  filename: string;
}

export async function downloadDocx(payload: RichExportPayload): Promise<void> {
  const blob = await api.exportDocx(payload);
  triggerDownload(blob, payload.filename);
}

export async function downloadPdf(payload: RichExportPayload): Promise<void> {
  const blob = await api.exportPdf(payload);
  triggerDownload(blob, payload.filename);
}

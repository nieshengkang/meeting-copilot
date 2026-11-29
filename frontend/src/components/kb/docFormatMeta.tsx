import { FileSpreadsheet, FileText } from 'lucide-react';

export interface DocumentFormatMeta {
  label: string;
  badgeClass: string;
  iconBoxClass: string;
  isSpreadsheet: boolean;
}

export function getDocumentFormatMeta(
  fileExt?: string | null,
  filename?: string | null,
): DocumentFormatMeta {
  const rawExt = (fileExt || '').trim().toLowerCase();
  const fallbackExt = filename?.includes('.')
    ? `.${filename.split('.').pop()?.toLowerCase() ?? ''}`
    : '';
  const ext = rawExt || fallbackExt;

  switch (ext) {
    case '.pdf':
      return {
        label: 'PDF',
        badgeClass:
          'border-rose-500/25 bg-rose-500/10 text-rose-700 dark:text-rose-300',
        iconBoxClass: 'bg-rose-500/10 text-rose-600 dark:text-rose-300',
        isSpreadsheet: false,
      };
    case '.xlsx':
    case '.xls':
      return {
        label: ext === '.xls' ? 'XLS' : 'Excel',
        badgeClass:
          'border-emerald-500/25 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
        iconBoxClass: 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-300',
        isSpreadsheet: true,
      };
    case '.csv':
      return {
        label: 'CSV',
        badgeClass:
          'border-teal-500/25 bg-teal-500/10 text-teal-700 dark:text-teal-300',
        iconBoxClass: 'bg-teal-500/10 text-teal-600 dark:text-teal-300',
        isSpreadsheet: true,
      };
    case '.md':
      return {
        label: 'Markdown',
        badgeClass:
          'border-indigo-500/25 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300',
        iconBoxClass: 'bg-indigo-500/10 text-indigo-600 dark:text-indigo-300',
        isSpreadsheet: false,
      };
    case '.txt':
      return {
        label: 'TXT',
        badgeClass: 'border-hairline bg-subtle text-ink-secondary',
        iconBoxClass: 'bg-subtle text-ink-secondary',
        isSpreadsheet: false,
      };
    case '.docx':
    default:
      return {
        label: ext === '.docx' ? 'Word' : ext ? ext.slice(1).toUpperCase() : '文档',
        badgeClass: 'border-brand/25 bg-brand-soft text-brand dark:text-brand-hover',
        iconBoxClass: 'bg-brand-soft text-brand dark:text-brand-hover',
        isSpreadsheet: false,
      };
  }
}

export function renderDocumentFormatIcon(
  fileExt?: string | null,
  filename?: string | null,
  className = 'h-3.5 w-3.5',
) {
  const meta = getDocumentFormatMeta(fileExt, filename);
  return meta.isSpreadsheet ? (
    <FileSpreadsheet className={className} />
  ) : (
    <FileText className={className} />
  );
}

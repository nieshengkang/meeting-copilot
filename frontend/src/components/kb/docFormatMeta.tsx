import { File, FileSpreadsheet, FileText } from 'lucide-react';

export interface DocumentFormatMeta {
  kind: 'pdf' | 'xlsx' | 'csv' | 'md' | 'txt' | 'docx';
  letter: string;
  label: string;
  badgeClass: string;
  iconBoxClass: string;
  gradFrom: string;
  gradTo: string;
  foldColor: string;
  accentColor: string;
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
        kind: 'pdf',
        letter: 'P',
        label: 'PDF',
        badgeClass:
          'border-transparent bg-[#FFF1F2] text-[#E11D48] dark:bg-[#E11D48]/20 dark:text-[#FB7185]',
        iconBoxClass: 'bg-[#FFF1F2] text-[#E11D48] dark:bg-[#E11D48]/20 dark:text-[#FB7185]',
        gradFrom: '#FFE4E6',
        gradTo: '#FECDD3',
        foldColor: '#FDA4AF',
        accentColor: '#E11D48',
        isSpreadsheet: false,
      };
    case '.xlsx':
    case '.xls':
      return {
        kind: 'xlsx',
        letter: 'X',
        label: ext === '.xls' ? 'XLS' : 'Excel',
        badgeClass:
          'border-transparent bg-[#E8F8F0] text-[#00B365] dark:bg-[#00B365]/20 dark:text-[#34D399]',
        iconBoxClass: 'bg-[#E8F8F0] text-[#00B365] dark:bg-[#00B365]/20 dark:text-[#34D399]',
        gradFrom: '#DCFCE7',
        gradTo: '#BBF7D0',
        foldColor: '#86EFAC',
        accentColor: '#059669',
        isSpreadsheet: true,
      };
    case '.csv':
      return {
        kind: 'csv',
        letter: 'C',
        label: 'CSV',
        badgeClass:
          'border-transparent bg-[#F0FDFA] text-[#0D9488] dark:bg-[#0D9488]/20 dark:text-[#2DD4BF]',
        iconBoxClass: 'bg-[#F0FDFA] text-[#0D9488] dark:bg-[#0D9488]/20 dark:text-[#2DD4BF]',
        gradFrom: '#CCFBF1',
        gradTo: '#99F6E4',
        foldColor: '#5EEAD4',
        accentColor: '#0D9488',
        isSpreadsheet: true,
      };
    case '.md':
      return {
        kind: 'md',
        letter: 'M',
        label: 'Markdown',
        badgeClass:
          'border-transparent bg-[#EEF2FF] text-[#4F46E5] dark:bg-[#4F46E5]/20 dark:text-[#A5B4FC]',
        iconBoxClass: 'bg-[#EEF2FF] text-[#4F46E5] dark:bg-[#4F46E5]/20 dark:text-[#A5B4FC]',
        gradFrom: '#E0E7FF',
        gradTo: '#C7D2FE',
        foldColor: '#A5B4FC',
        accentColor: '#4F46E5',
        isSpreadsheet: false,
      };
    case '.txt':
      return {
        kind: 'txt',
        letter: 'T',
        label: 'TXT',
        badgeClass: 'border-transparent bg-subtle text-ink-secondary',
        iconBoxClass: 'bg-subtle text-ink-secondary',
        gradFrom: '#F1F5F9',
        gradTo: '#E2E8F0',
        foldColor: '#CBD5E1',
        accentColor: '#475569',
        isSpreadsheet: false,
      };
    case '.docx':
    default:
      return {
        kind: 'docx',
        letter: 'W',
        label: ext === '.docx' ? 'Word' : ext ? ext.slice(1).toUpperCase() : '文档',
        badgeClass:
          'border-transparent bg-[#EDF3FF] text-[#3370FF] dark:bg-[#3370FF]/20 dark:text-[#6B9CFF]',
        iconBoxClass:
          'bg-[#EDF3FF] text-[#3370FF] dark:bg-[#3370FF]/20 dark:text-[#6B9CFF]',
        gradFrom: '#DBEAFE',
        gradTo: '#BFDBFE',
        foldColor: '#93C5FD',
        accentColor: '#2563EB',
        isSpreadsheet: false,
      };
  }
}

export function DocumentFormatIcon({ fileExt, filename }: { fileExt?: string; filename?: string }) {
  const { kind, letter } = getDocumentFormatMeta(fileExt, filename);
  return (
    <span className={`ling-kb-file ling-kb-file-${kind}`} aria-hidden="true">
      <File size={29} strokeWidth={1.35} />
      <span>{['pdf', 'csv', 'txt'].includes(kind) ? kind.toUpperCase() : letter}</span>
    </span>
  );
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

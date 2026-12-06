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
          'border-transparent bg-[#FFF1F2] text-[#E11D48] dark:bg-[#E11D48]/20 dark:text-[#FB7185]',
        iconBoxClass: 'bg-[#FFF1F2] text-[#E11D48] dark:bg-[#E11D48]/20 dark:text-[#FB7185]',
        isSpreadsheet: false,
      };
    case '.xlsx':
    case '.xls':
      return {
        label: ext === '.xls' ? 'XLS' : 'Excel',
        badgeClass:
          'border-transparent bg-[#E8F8F0] text-[#00B365] dark:bg-[#00B365]/20 dark:text-[#34D399]',
        iconBoxClass: 'bg-[#E8F8F0] text-[#00B365] dark:bg-[#00B365]/20 dark:text-[#34D399]',
        isSpreadsheet: true,
      };
    case '.csv':
      return {
        label: 'CSV',
        badgeClass:
          'border-transparent bg-[#F0FDFA] text-[#0D9488] dark:bg-[#0D9488]/20 dark:text-[#2DD4BF]',
        iconBoxClass: 'bg-[#F0FDFA] text-[#0D9488] dark:bg-[#0D9488]/20 dark:text-[#2DD4BF]',
        isSpreadsheet: true,
      };
    case '.md':
      return {
        label: 'Markdown',
        badgeClass:
          'border-transparent bg-[#EEF2FF] text-[#4F46E5] dark:bg-[#4F46E5]/20 dark:text-[#A5B4FC]',
        iconBoxClass: 'bg-[#EEF2FF] text-[#4F46E5] dark:bg-[#4F46E5]/20 dark:text-[#A5B4FC]',
        isSpreadsheet: false,
      };
    case '.txt':
      return {
        label: 'TXT',
        badgeClass: 'border-transparent bg-subtle text-ink-secondary',
        iconBoxClass: 'bg-subtle text-ink-secondary',
        isSpreadsheet: false,
      };
    case '.docx':
    default:
      return {
        label: ext === '.docx' ? 'Word' : ext ? ext.slice(1).toUpperCase() : '文档',
        badgeClass:
          'border-transparent bg-[#EDF3FF] text-[#3370FF] dark:bg-[#3370FF]/20 dark:text-[#6B9CFF]',
        iconBoxClass:
          'bg-[#EDF3FF] text-[#3370FF] dark:bg-[#3370FF]/20 dark:text-[#6B9CFF]',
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

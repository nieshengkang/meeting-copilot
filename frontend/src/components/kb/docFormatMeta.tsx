import { useId } from 'react';
import { FileSpreadsheet, FileText } from 'lucide-react';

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

export function DocumentFormat3DIcon({
  fileExt,
  filename,
  className = 'h-[32px] w-[28px] shrink-0',
}: {
  fileExt?: string | null;
  filename?: string | null;
  className?: string;
}) {
  const meta = getDocumentFormatMeta(fileExt, filename);
  const rawUid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const gradId = `xiaoqi-doc3d-${meta.kind}-${rawUid}`;
  const glossId = `xiaoqi-doc3d-gloss-${meta.kind}-${rawUid}`;

  return (
    <svg
      viewBox="0 0 32 36"
      width={28}
      height={32}
      className={className}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor={meta.gradFrom} />
          <stop offset="100%" stopColor={meta.gradTo} />
        </linearGradient>
        <linearGradient id={glossId} x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.65" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0" />
        </linearGradient>
      </defs>
      {/* Back bevel stack layer for 3D extrusion */}
      <rect x="6" y="4.5" width="22.5" height="28.5" rx="5" fill={meta.foldColor} opacity="0.42" />
      {/* Front frosted document body with dog-ear corner */}
      <path
        d="M3 7C3 4.79 4.79 3 7 3H19.6L26 9.4V28C26 30.21 24.21 32 22 32H7C4.79 32 3 30.21 3 28V7Z"
        fill={`url(#${gradId})`}
        stroke="#FFFFFF"
        strokeWidth="1.35"
      />
      {/* Top glossy sheen */}
      <path
        d="M4.5 7C4.5 5.62 5.62 4.5 7 4.5H19V11C19 11.55 19.45 12 20 12H24.5V16H4.5V7Z"
        fill={`url(#${glossId})`}
      />
      {/* Dog-ear folded corner */}
      <path d="M19.5 3L26 9.5H21.6C20.44 9.5 19.5 8.56 19.5 7.4V3Z" fill={meta.foldColor} />
      {/* Subtle internal content lines */}
      <rect x="7" y="12" width="10" height="2" rx="1" fill="#FFFFFF" opacity="0.9" />
      <rect x="7" y="15.8" width="14" height="2" rx="1" fill="#FFFFFF" opacity="0.72" />
      {/* Floating bottom format pill */}
      <rect x="5.8" y="20" width="17.4" height="9.4" rx="3.2" fill={meta.accentColor} />
      <text
        x="14.5"
        y="26.7"
        textAnchor="middle"
        fill="#FFFFFF"
        fontSize="7.2"
        fontWeight="800"
        fontFamily="system-ui, -apple-system, sans-serif"
      >
        {meta.letter}
      </text>
    </svg>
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

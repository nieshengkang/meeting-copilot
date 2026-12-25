import type {
  ActionItemRecord,
  MeetingSummaryDocument,
  MeetingUtterance,
  SummaryTemplateId,
} from '../../types/contract';

export interface SummaryTemplateOption {
  id: SummaryTemplateId;
  label: string;
  description: string;
  sectionCount: number;
  actionItemsPosition: number;
  headings: readonly string[];
}

export const SUMMARY_TEMPLATE_OPTIONS: readonly SummaryTemplateOption[] = [
  {
    id: 'prd_review',
    label: '需求评审',
    description: '7 节标准结构，含需求变更点与风险依赖',
    sectionCount: 7,
    actionItemsPosition: 6,
    headings: [
      '会议信息',
      '议题列表',
      '核心结论',
      '需求变更点',
      '待确认问题',
      'Action Items',
      '风险与依赖',
    ],
  },
  {
    id: 'weekly_sync',
    label: '周会同步',
    description: '5 节紧凑结构，聚焦进展与阻塞',
    sectionCount: 5,
    actionItemsPosition: 5,
    headings: ['会议信息', '进展同步', '关键结论', '阻塞与风险', 'Action Items'],
  },
  {
    id: 'tech_design',
    label: '技术方案',
    description: '6 节结构，聚焦架构接口结论与折中',
    sectionCount: 6,
    actionItemsPosition: 6,
    headings: [
      '会议信息',
      '方案议题',
      '架构与接口结论',
      '风险与折中',
      '待确认问题',
      'Action Items',
    ],
  },
  {
    id: 'brief_followup',
    label: '短报跟进',
    description: '4 节精炼短报，适合快速对齐跟进',
    sectionCount: 4,
    actionItemsPosition: 3,
    headings: ['一句话结论', '关键决定', 'Action Items', '待确认问题'],
  },
];

export function getSummaryTemplateOption(
  templateId: string | null | undefined,
): SummaryTemplateOption | undefined {
  return SUMMARY_TEMPLATE_OPTIONS.find((opt) => opt.id === templateId);
}

export function getSummaryTemplateLabel(templateId: string | null | undefined): string {
  return getSummaryTemplateOption(templateId)?.label ?? (templateId || '未知模板');
}

export const ACTION_ITEMS_WINDOW_CHAR_BUDGET = 6000;
export const ACTION_ITEMS_MAX_WINDOWS = 20;

/** Approximate window count using the backend's 6,000-char budget (single-utterance slicing + overlap). */
export function estimateActionExtractWindowCount(
  utterances: readonly Pick<MeetingUtterance, 'text'>[],
): number {
  if (utterances.length === 0) {
    return 0;
  }
  const perSliceBudget = Math.max(1000, ACTION_ITEMS_WINDOW_CHAR_BUDGET - 1200);
  let totalChars = 0;
  for (const u of utterances) {
    totalChars += (u.text ?? '').length + 64;
  }
  return Math.max(1, Math.ceil(totalChars / perSliceBudget));
}

export function generateRequestId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  // Deterministic-shape RFC4122 v4 fallback for older test environments.
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function formatActionItemSourceLabel(
  sourceMode: string,
  item: Pick<ActionItemRecord, 'origin' | 'is_mock'>,
): string {
  const parts: string[] = [];
  if (sourceMode === 'mock') {
    parts.push('模拟会议');
  } else if (sourceMode === 'replay') {
    parts.push('回放会议');
  } else {
    parts.push('实时会议');
  }
  parts.push(item.origin === 'manual' ? '人工录入' : 'AI 提取');
  if (item.is_mock) {
    parts.push('模拟模型');
  }
  return parts.join(' / ');
}

export function evidenceStatusLabel(status: ActionItemRecord['evidence_status']): string {
  return status === 'verified' ? '原文已定位' : '待核对';
}

export type BriefReportResult =
  | { ok: true; text: string }
  | { ok: false; reason: 'unsaved_draft' | 'unsafe_split'; message: string };

/**
 * Strip the Action Items H2 section from saved summary markdown (across all 4 built-in templates)
 * without ever duplicating old Action Items text.
 * Handles fenced blocks, 4-space/tab indents, HTML comments, numbering, bold wrappers, colons,
 * ATX closing hashes, and parenthetical suffixes.
 */
function stripActionItemsSection(contentMd: string): { ok: true; body: string } | { ok: false } {
  const lines = contentMd.replace(/\r\n/g, '\n').split('\n');
  const h2Indices: Array<{ idx: number; isActionItems: boolean }> = [];
  let inFence = false;
  let fenceChar = '';
  let fenceLen = 0;
  let inComment = false;

  const stripCommentsOnLine = (raw: string): string => {
    let out = '';
    let pos = 0;
    while (pos < raw.length) {
      if (inComment) {
        const endIdx = raw.indexOf('-->', pos);
        if (endIdx === -1) {
          return out;
        }
        pos = endIdx + 3;
        inComment = false;
      } else {
        const startIdx = raw.indexOf('<!--', pos);
        if (startIdx === -1) {
          out += raw.slice(pos);
          break;
        }
        out += raw.slice(pos, startIdx);
        pos = startIdx + 4;
        inComment = true;
      }
    }
    return out;
  };

  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i];
    if (inFence) {
      const closeRe = new RegExp(`^[ ]{0,3}${fenceChar}{${fenceLen},}\\s*$`);
      if (closeRe.test(rawLine)) {
        inFence = false;
      }
      continue;
    }
    const line = stripCommentsOnLine(rawLine);
    if (!line.trim() && line !== rawLine) {
      continue;
    }
    const openMatch = line.match(/^[ ]{0,3}(`{3,}|~{3,})/);
    if (openMatch) {
      inFence = true;
      fenceChar = openMatch[1][0];
      fenceLen = openMatch[1].length;
      continue;
    }
    if (line.startsWith('    ') || line.startsWith('\t')) {
      continue;
    }
    const h2Match = line.match(/^[ ]{0,3}##\s+(.+?)\s*$/);
    if (h2Match) {
      let title = h2Match[1].trim();
      // Strip optional ATX closing hashes (e.g. "## 6. Action Items ##")
      title = title.replace(/\s+#+\s*$/, '').trim();
      // Strip trailing colons outside bold, outer bold wrappers, leading numbering, inner colons, paren suffix
      title = title.replace(/[:：]\s*$/, '').trim();
      if (title.length >= 4 && title.startsWith('**') && title.endsWith('**')) {
        title = title.slice(2, -2).trim();
      }
      title = title.replace(/^\d+\s*[.、]\s*/, '').trim();
      if (title.length >= 4 && title.startsWith('**') && title.endsWith('**')) {
        title = title.slice(2, -2).trim();
      }
      title = title
        .replace(/[:：]\s*$/, '')
        .replace(/\s*(?:[（(][^）)]*[）)])\s*$/, '')
        .trim();
      const isAction = title.toLowerCase() === 'action items' || title === '行动待办';
      h2Indices.push({ idx: i, isActionItems: isAction });
    }
  }

  // If summary contains no H2 headings at all, we cannot safely verify whether old action items exist.
  if (h2Indices.length === 0) {
    return { ok: false };
  }

  const actionMatches = h2Indices.filter((h) => h.isActionItems);
  if (actionMatches.length > 1) {
    return { ok: false };
  }

  const kept: string[] = [];
  const skipStart = actionMatches.length === 1 ? actionMatches[0].idx : -1;
  let skipEnd = lines.length;
  if (skipStart >= 0) {
    const nextH2 = h2Indices.find((h) => h.idx > skipStart);
    skipEnd = nextH2 ? nextH2.idx : lines.length;
  }

  for (let i = 0; i < lines.length; i++) {
    if (skipStart >= 0 && i >= skipStart && i < skipEnd) {
      continue;
    }
    kept.push(lines[i]);
  }
  return { ok: true, body: kept.join('\n').trim() };
}

/**
 * Assemble a local clipboard brief combining the saved summary's non-action sections
 * with current open structured Action Items (excluding done/cancelled).
 */
export function buildBriefReportMarkdown(params: {
  meetingTitle: string;
  sourceMode: string;
  summary: MeetingSummaryDocument | null;
  actionItems: readonly ActionItemRecord[];
  hasUnsavedDraft: boolean;
}): BriefReportResult {
  if (params.hasUnsavedDraft) {
    return {
      ok: false,
      reason: 'unsaved_draft',
      message: '当前纪要有未保存草稿，请先保存或放弃修改后再复制短报。',
    };
  }

  const parts: string[] = [];
  const sourceHeader =
    params.sourceMode === 'mock'
      ? '（来源：模拟会议数据）'
      : params.sourceMode === 'replay'
        ? '（来源：回放会议数据）'
        : '';

  if (params.summary && params.summary.content_md.trim()) {
    const stripped = stripActionItemsSection(params.summary.content_md);
    if (!stripped.ok) {
      return {
        ok: false,
        reason: 'unsafe_split',
        message: '已保存纪要缺少可安全拆分的二级标题结构或包含重复行动项章节，请手动复制以避免重复。',
      };
    }
    if (sourceHeader) {
      parts.push(`> 数据来源：${sourceHeader.replace(/^[（(]|[）)]$/g, '')}`);
      parts.push('');
    }
    if (stripped.body) {
      parts.push(stripped.body);
    }
  } else {
    parts.push(`# ${params.meetingTitle || '未命名会议'}${sourceHeader ? ` ${sourceHeader}` : ''}`);
  }

  const openItems = params.actionItems.filter((it) => it.status === 'open');
  const verifiedOpen = openItems.filter((it) => it.evidence_status === 'verified');
  const unverifiedOpen = openItems.filter((it) => it.evidence_status !== 'verified');

  const formatLine = (it: ActionItemRecord): string => {
    const meta: string[] = [];
    if (it.owner_name) meta.push(`负责人：${it.owner_name}`);
    if (it.due_text) meta.push(`截止：${it.due_text}`);
    if (it.is_mock) meta.push('模拟模型');
    if (params.sourceMode === 'mock') meta.push('模拟会议');
    else if (params.sourceMode === 'replay') meta.push('回放会议');
    const suffix = meta.length > 0 ? `（${meta.join('，')}）` : '';
    return `- [ ] ${it.title}${suffix}`;
  };

  parts.push('');
  parts.push('## 当前未完成行动项');
  if (openItems.length === 0) {
    parts.push('- 当前暂无未完成的结构化行动项。');
  } else {
    if (verifiedOpen.length > 0) {
      parts.push('### 原文已定位');
      for (const it of verifiedOpen) {
        parts.push(formatLine(it));
      }
    }
    if (unverifiedOpen.length > 0) {
      parts.push('### 待核对');
      for (const it of unverifiedOpen) {
        parts.push(formatLine(it));
      }
    }
  }

  return { ok: true, text: parts.join('\n').trim() + '\n' };
}

export function formatConflictReasonMessage(reason: unknown, fallback: string): string {
  switch (reason) {
    case 'stale_revision':
      return '版本已过期，已有新修改保存；已保留当前输入，请刷新后重试。';
    case 'stale_input':
      return '会议转写或说话人姓名在提取期间发生变化，结果已拦截，请刷新后重新提取。';
    case 'already_processed':
      return '该请求已处理完成，已为你刷新最新列表。';
    case 'inflight_conflict':
      return '当前会议已有其他提取或生成任务正在运行，请稍后重试。';
    case 'policy_conflict':
      return '会议仍在进行中或当前策略不允许修改，请确认会议已结束。';
    case 'evidence_conflict':
      return '候选任务存在改派或取消冲突，已整次拒绝以保护原有数据。';
    case 'replace_not_eligible':
      return '本轮提取存在待核对项或空结果，不允许执行全部替换。';
    default:
      return fallback;
  }
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

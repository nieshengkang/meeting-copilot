import type {
  DailyUsageRange,
  PricingBasis,
  ProviderUsageRange,
  UsageKind,
} from '../../types/contract';

export function getLocalTzOffsetMinutes(): number {
  const raw = -new Date().getTimezoneOffset();
  if (!Number.isFinite(raw)) {
    return 0;
  }
  return Math.max(-720, Math.min(840, Math.trunc(raw)));
}

export function formatTzOffsetLabel(minutes: number): string {
  const clamped = Math.max(-720, Math.min(840, Math.trunc(minutes)));
  const sign = clamped >= 0 ? '+' : '-';
  const abs = Math.abs(clamped);
  const hours = Math.floor(abs / 60);
  const mins = abs % 60;
  if (mins === 0) {
    return `UTC${sign}${hours}`;
  }
  return `UTC${sign}${hours}:${String(mins).padStart(2, '0')}`;
}

export function formatCostLabel(costCny: number, hasMock: boolean): string {
  if (hasMock && costCny === 0) {
    return '¥0.00（演示模式）';
  }
  const formatted =
    costCny === 0
      ? '¥0.00'
      : Math.abs(costCny) >= 1
        ? `¥${costCny.toFixed(2)}`
        : `¥${costCny.toFixed(4)}`;
  return hasMock ? `${formatted}（含演示用量）` : formatted;
}

export function formatCostDisplay(costCny: number): string {
  if (!Number.isFinite(costCny) || costCny <= 0) {
    return '¥ 0.00';
  }
  if (costCny >= 0.01) {
    return `¥ ${costCny.toFixed(2)}`;
  }
  return `¥ ${costCny.toFixed(4)}`;
}

export function formatCompactBarCost(costCny: number): string {
  if (!Number.isFinite(costCny) || costCny <= 0) {
    return '¥0';
  }
  if (costCny >= 0.01) {
    return `¥${costCny.toFixed(2)}`;
  }
  return `¥${costCny.toFixed(3)}`;
}

export function formatTokenCompact(n: number): string {
  if (n >= 1_000_000) {
    return `${(n / 1_000_000).toFixed(1)}M`;
  }
  if (n >= 1000) {
    return `${(n / 1000).toFixed(1)}K`;
  }
  return n.toLocaleString();
}

export function formatAsrDurationShort(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return '0s';
  }
  const totalMin = Math.floor(seconds / 60);
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  if (h > 0) {
    return `${h}h ${m}m`;
  }
  if (m > 0) {
    return `${m}m ${Math.round(seconds % 60)}s`;
  }
  return `${Math.round(seconds)}s`;
}

export function formatKindLabel(kind: UsageKind): string {
  if (kind === 'asr') {
    return '实时双路语音转写';
  }
  if (kind === 'llm') {
    return '人话解释 / 追问 / 纪要';
  }
  return '知识库文档向量化';
}

export function formatProviderDisplayName(
  provider: string,
  model: string,
  kind: UsageKind,
  isMock: boolean,
): string {
  const prov = provider.trim().toLowerCase();
  const mod = model.trim();
  if (isMock || prov === 'mock') {
    return `mock · ${mod || (kind === 'asr' ? 'mock-asr' : 'mock')}`;
  }
  if (prov === 'volcengine' || prov === 'doubao' || prov === 'bytedance') {
    if (kind === 'asr') {
      return mod ? `火山引擎 · 豆包 Seed-ASR (${mod})` : '火山引擎 · 豆包 Seed-ASR';
    }
    return mod ? `火山引擎 · ${mod}` : '火山引擎';
  }
  if (prov === 'dashscope' || prov === 'aliyun' || prov === 'alibaba' || prov === 'qwen') {
    return mod ? `阿里云百炼 · ${mod}` : '阿里云百炼';
  }
  if (prov === 'deepseek') {
    return mod ? `DeepSeek · ${mod}` : 'DeepSeek';
  }
  if (prov === 'tencent') {
    return mod ? `腾讯云 · ${mod}` : '腾讯云';
  }
  if (prov === 'openai_compat' || prov === 'openai') {
    return mod ? `自定义 OpenAI · ${mod}` : '自定义 OpenAI';
  }
  if (prov === 'ollama') {
    return mod ? `Ollama 本地 · ${mod}` : 'Ollama 本地';
  }
  return mod ? `${provider} · ${mod}` : provider;
}

export function formatPricingBasisLabel(basis: PricingBasis): string {
  if (basis === 'provider_table') {
    return '服务商参考价';
  }
  if (basis === 'mock') {
    return '演示 Mock';
  }
  return '通用回退';
}

export function formatProviderRangeLabel(range: ProviderUsageRange): string {
  if (range === 'month') {
    return '本月';
  }
  if (range === 'all') {
    return '全部';
  }
  return '近 30 日';
}

export function formatDailyRangeLabel(range: DailyUsageRange): string {
  if (range === '30d') {
    return '近 30 日';
  }
  if (range === 'month') {
    return '本月';
  }
  return '近 7 日';
}

export function formatShortDate(isoDate: string): string {
  const parts = isoDate.split('-');
  if (parts.length === 3) {
    return `${parts[1]}-${parts[2]}`;
  }
  return isoDate;
}


// Usage windows are UTC [start, end). Render the inclusive local calendar days.
export function formatUsageWindow(from: string, to: string, offsetMinutes: number): string | null {
  const start = Date.parse(from);
  const end = Date.parse(to);
  if (!Number.isFinite(start) || !Number.isFinite(end) || !Number.isFinite(offsetMinutes) || end <= start) return null;
  const day = (time: number) => {
    const date = new Date(time + offsetMinutes * 60000);
    return (date.getUTCMonth() + 1) + '/' + date.getUTCDate();
  };
  return day(start) + ' – ' + day(end - 1);
}

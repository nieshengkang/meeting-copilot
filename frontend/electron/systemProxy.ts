import type { Session } from 'electron';

export type SystemProxyState = 'unavailable' | 'direct' | 'proxy';

export interface SystemProxyInfo {
  state: SystemProxyState;
  proxyUrl: string | null;
  raw: string;
  source: 'windows' | 'none';
  message: string;
}

const LOOPBACK_DIRECT: SystemProxyInfo = {
  state: 'direct',
  proxyUrl: null,
  raw: 'DIRECT',
  source: 'windows',
  message: 'Windows 系统代理指向直连（DIRECT）',
};

function normalizeProxyUrl(kind: string, hostPort: string): string | null {
  const target = hostPort.trim();
  if (!target) {
    return null;
  }
  const scheme =
    kind === 'SOCKS' || kind === 'SOCKS5'
      ? 'socks5'
      : kind === 'HTTPS'
        ? 'https'
        : 'http';
  try {
    const parsed = new URL(`${scheme}://${target}`);
    if (!parsed.hostname || parsed.username || parsed.password) {
      return null;
    }
    return `${parsed.protocol}//${parsed.host}`;
  } catch {
    return null;
  }
}

/**
 * Parses Chromium/Electron `session.resolveProxy` rules, including PAC-resolved output.
 * The first concrete proxy wins; a trailing `DIRECT` remains a fallback hint only.
 */
export function parseSystemProxyRules(raw: string): SystemProxyInfo {
  const text = String(raw || '').trim();
  if (!text) {
    return {
      state: 'unavailable',
      proxyUrl: null,
      raw: '',
      source: 'none',
      message: 'Electron 未返回 Windows 系统代理解析结果',
    };
  }

  let sawDirect = false;
  for (const part of text.split(';')) {
    const token = part.trim();
    if (!token) {
      continue;
    }
    const [kindRaw, ...rest] = token.split(/\s+/);
    const kind = kindRaw.toUpperCase();
    if (kind === 'DIRECT') {
      sawDirect = true;
      continue;
    }
    if (kind === 'PROXY' || kind === 'HTTPS' || kind === 'SOCKS' || kind === 'SOCKS5') {
      const proxyUrl = normalizeProxyUrl(kind, rest.join(' '));
      if (proxyUrl) {
        return {
          state: 'proxy',
          proxyUrl,
          raw: text,
          source: 'windows',
          message: `已解析 Windows 系统代理：${proxyUrl}`,
        };
      }
    }
  }

  if (sawDirect) {
    return { ...LOOPBACK_DIRECT, raw: text };
  }
  return {
    state: 'unavailable',
    proxyUrl: null,
    raw: text,
    source: 'none',
    message: `无法识别 Windows 系统代理规则：${text}`,
  };
}

/**
 * Resolves the Windows WinINET/PAC proxy through Chromium. Failures are explicit and
 * must never be collapsed into provider "unreachable" errors.
 */
export async function resolveSystemProxy(
  electronSession: Session,
  probeUrl = 'https://dashscope.aliyuncs.com',
): Promise<SystemProxyInfo> {
  if (process.platform !== 'win32') {
    return {
      state: 'unavailable',
      proxyUrl: null,
      raw: '',
      source: 'none',
      message: '系统代理模式仅支持 Windows WinINET/PAC',
    };
  }
  try {
    const raw = await electronSession.resolveProxy(probeUrl);
    return parseSystemProxyRules(raw);
  } catch (err) {
    return {
      state: 'unavailable',
      proxyUrl: null,
      raw: '',
      source: 'none',
      message: `Windows 系统代理解析失败：${
        err instanceof Error ? err.message : String(err)
      }`,
    };
  }
}

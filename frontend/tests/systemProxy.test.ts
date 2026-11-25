// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { parseSystemProxyRules, resolveSystemProxy } from '../electron/systemProxy';

describe('Windows system proxy parsing', () => {
  it('parses static HTTP proxy rules and PAC output with DIRECT fallback', () => {
    expect(parseSystemProxyRules('PROXY 127.0.0.1:7890; DIRECT')).toMatchObject({
      state: 'proxy',
      proxyUrl: 'http://127.0.0.1:7890',
      source: 'windows',
    });
    expect(parseSystemProxyRules('HTTPS proxy.corp.test:8443')).toMatchObject({
      state: 'proxy',
      proxyUrl: 'https://proxy.corp.test:8443',
    });
    expect(parseSystemProxyRules('SOCKS5 127.0.0.1:1080')).toMatchObject({
      state: 'proxy',
      proxyUrl: 'socks5://127.0.0.1:1080',
    });
  });

  it('distinguishes DIRECT, unavailable, and unparseable rules', () => {
    expect(parseSystemProxyRules('DIRECT')).toMatchObject({
      state: 'direct',
      proxyUrl: null,
    });
    expect(parseSystemProxyRules('')).toMatchObject({
      state: 'unavailable',
      proxyUrl: null,
    });
    expect(parseSystemProxyRules('PAC-SCRIPT 1')).toMatchObject({
      state: 'unavailable',
      proxyUrl: null,
    });
  });

  it('rejects proxy rules containing embedded credentials', () => {
    expect(parseSystemProxyRules('PROXY user:pass@127.0.0.1:7890')).toMatchObject({
      state: 'unavailable',
    });
  });

  it('uses Electron session.resolveProxy and reports resolution failures explicitly', async () => {
    const session = {
      resolveProxy: vi.fn(async () => 'PROXY 127.0.0.1:7890'),
    } as unknown as Parameters<typeof resolveSystemProxy>[0];
    const resolved = await resolveSystemProxy(session);
    if (process.platform === 'win32') {
      expect(resolved.state).toBe('proxy');
      expect(resolved.proxyUrl).toBe('http://127.0.0.1:7890');
    } else {
      expect(resolved.state).toBe('unavailable');
    }

    const failingSession = {
      resolveProxy: vi.fn(async () => {
        throw new Error('PAC script failed');
      }),
    } as unknown as Parameters<typeof resolveSystemProxy>[0];
    const failed = await resolveSystemProxy(failingSession);
    if (process.platform === 'win32') {
      expect(failed.state).toBe('unavailable');
      expect(failed.message).toContain('PAC script failed');
    }
  });
});

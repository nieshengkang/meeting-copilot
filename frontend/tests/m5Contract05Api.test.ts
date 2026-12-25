import { describe, expect, it, vi } from 'vitest';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('LocalCoreApiClient — Contract 05 (M5 Summary, History, Glossary & Usage)', () => {
  const token = 'a'.repeat(64);
  const baseUrl = 'http://127.0.0.1:54321';

  it('calls summary generate, get, update, and markdown export endpoints with X-MC-Token', async () => {
    const calls: Array<{ url: string; method: string; headers: Headers; body: unknown }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const headers = new Headers(init?.headers);
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, method, headers, body });

      if (url.endsWith('/summary/export')) {
        return new Response('# 会议纪要：积分V3\n\n## 1. 会议信息\n...', {
          status: 200,
          headers: {
            'Content-Type': 'text/markdown; charset=utf-8',
            'Content-Disposition':
              "attachment; filename=\"fallback.md\"; filename*=UTF-8''%E4%BC%9A%E8%AE%AE%E7%BA%AA%E8%A6%81.md",
          },
        });
      }

      return jsonRes({
        meeting_id: 'mtg_1',
        content_md: '# 会议纪要：积分V3',
        model: 'mock-gpt',
        provider: 'mock',
        is_mock: true,
        used_map_reduce: false,
        template_id: 'prd_review',
        revision: 1,
        created_at: '2026-11-21T10:00:00Z',
        updated_at: '2026-11-21T10:01:00Z',
      });
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const generated = await client.generateMeetingSummary('mtg_1', {
      force_regenerate: true,
      template_id: 'weekly_sync',
      expected_revision: 1,
      confirm_overwrite: true,
    });
    expect(generated.meeting_id).toBe('mtg_1');
    expect(generated.is_mock).toBe(true);
    expect(generated.template_id).toBe('prd_review');
    expect(generated.revision).toBe(1);
    expect(calls[0].method).toBe('POST');
    expect(calls[0].url).toBe(`${baseUrl}/api/v1/meetings/mtg_1/summary`);
    expect(calls[0].headers.get('X-MC-Token')).toBe(token);
    expect(calls[0].body).toEqual({
      force_regenerate: true,
      template_id: 'weekly_sync',
      expected_revision: 1,
      confirm_overwrite: true,
    });

    const fetched = await client.getMeetingSummary('mtg_1');
    expect(fetched.content_md).toBe('# 会议纪要：积分V3');
    expect(calls[1].method).toBe('GET');

    const updated = await client.updateMeetingSummary('mtg_1', {
      content_md: '# 修改后的纪要',
      expected_revision: 1,
    });
    expect(updated.meeting_id).toBe('mtg_1');
    expect(calls[2].method).toBe('PUT');
    expect(calls[2].body).toEqual({ content_md: '# 修改后的纪要', expected_revision: 1 });

    const exported = await client.exportMeetingSummaryMarkdown('mtg_1');
    expect(exported.filename).toBe('会议纪要.md');
    expect(exported.content).toContain('## 1. 会议信息');
    expect(calls[3].headers.get('X-MC-Token')).toBe(token);
  });

  it('calls listMeetings, searchMeetings, and deleteMeeting (including 409 MEETING_ALREADY_ACTIVE)', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';

      if (url.includes('/api/v1/meetings/search')) {
        return jsonRes({
          query: '滚动12个月',
          items: [
            {
              meeting_id: 'mtg_1',
              meeting_title: '积分V3评审',
              started_at: '2026-11-21T10:00:00Z',
              hit_type: 'utterance',
              utterance_id: 'utt_1',
              segment_id: null,
              speaker_name: '他人',
              start_ms: 1200,
              snippet: '...滚动12个月过期...',
            },
          ],
        });
      }

      if (method === 'DELETE' && url.endsWith('/meetings/mtg_active')) {
        return jsonRes(
          {
            error: {
              code: 'MEETING_ALREADY_ACTIVE',
              message: '进行中的会议不可删除',
            },
          },
          409,
        );
      }

      if (method === 'DELETE') {
        return jsonRes({ deleted: true, meeting_id: 'mtg_1' });
      }

      return jsonRes({
        items: [
          {
            id: 'mtg_1',
            title: '积分V3评审',
            status: 'ended',
            source_mode: 'replay',
            started_at: '2026-11-21T10:00:00Z',
            ended_at: '2026-11-21T10:05:00Z',
            duration_s: 300,
            speaker_count: 2,
            utterance_count: 10,
            segment_count: 3,
            has_summary: true,
          },
        ],
        total: 1,
      });
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const list = await client.listMeetings({ limit: 20, offset: 5 });
    expect(list.total).toBe(1);
    expect(list.items[0].has_summary).toBe(true);
    expect(String(fetchMock.mock.calls[0][0])).toBe(
      `${baseUrl}/api/v1/meetings?limit=20&offset=5`,
    );

    const searchRes = await client.searchMeetings('滚动12个月', 15);
    expect(searchRes.items).toHaveLength(1);
    expect(searchRes.items[0].hit_type).toBe('utterance');

    const delOk = await client.deleteMeeting('mtg_1');
    expect(delOk).toEqual({ deleted: true, meeting_id: 'mtg_1' });

    await expect(client.deleteMeeting('mtg_active')).rejects.toMatchObject({
      name: 'ApiClientError',
      status: 409,
      code: 'MEETING_ALREADY_ACTIVE',
    } satisfies Partial<ApiClientError>);
  });

  it('calls glossary CRUD, extract, active terms, and usage summary endpoints', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';

      if (url.endsWith('/kbs/default/terms') && method === 'GET') {
        return jsonRes({ kb_id: 'default', items: [] });
      }
      if (url.endsWith('/kbs/default/terms') && method === 'POST') {
        return jsonRes(
          {
            id: 'term_1',
            kb_id: 'default',
            term: '滚动12个月',
            definition: '每笔积分自获得起满12个月过期',
            source_chunk_id: null,
            source_doc_id: null,
            source_doc_name: null,
            source_heading_path: null,
            created_at: '2026-11-21T10:00:00Z',
            updated_at: '2026-11-21T10:00:00Z',
          },
          201,
        );
      }
      if (url.endsWith('/terms/term_1') && method === 'PATCH') {
        return jsonRes({
          id: 'term_1',
          kb_id: 'default',
          term: '滚动12个月',
          definition: '更新后的释义',
          source_chunk_id: null,
          source_doc_id: null,
          source_doc_name: null,
          source_heading_path: null,
          created_at: '2026-11-21T10:00:00Z',
          updated_at: '2026-11-21T10:02:00Z',
        });
      }
      if (url.endsWith('/terms/term_1') && method === 'DELETE') {
        return jsonRes({ deleted: true, term_id: 'term_1' });
      }
      if (url.endsWith('/kbs/default/terms/extract') && method === 'POST') {
        return jsonRes({
          kb_id: 'default',
          extracted_count: 3,
          skipped_count: 1,
          is_mock: true,
          items: [],
        });
      }
      if (url.includes('/api/v1/terms/active')) {
        return jsonRes({
          items: [],
          hotwords: ['滚动12个月'],
        });
      }
      if (url.includes('/api/v1/usage/summary')) {
        return jsonRes({
          meeting: {
            meeting_id: 'mtg_1',
            asr_duration_s: 120,
            llm_input_tokens: 1800,
            llm_output_tokens: 650,
            embedding_tokens: 300,
            estimated_cost_cny: 0.0,
            has_mock_usage: true,
          },
          total: {
            meeting_count: 3,
            asr_duration_s: 360,
            llm_input_tokens: 5200,
            llm_output_tokens: 1900,
            embedding_tokens: 2400,
            estimated_cost_cny: 0.0,
            has_mock_usage: true,
          },
        });
      }
      return jsonRes({});
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const list = await client.listKbTerms('default');
    expect(list.kb_id).toBe('default');

    const created = await client.createKbTerm('default', {
      term: ' 滚动12个月 ',
      definition: ' 每笔积分自获得起满12个月过期 ',
    });
    expect(created.id).toBe('term_1');

    const patched = await client.updateTerm('term_1', { definition: '更新后的释义' });
    expect(patched.definition).toBe('更新后的释义');

    const deleted = await client.deleteTerm('term_1');
    expect(deleted.deleted).toBe(true);

    const extracted = await client.extractKbTerms('default');
    expect(extracted.extracted_count).toBe(3);
    expect(extracted.is_mock).toBe(true);

    const active = await client.getActiveTerms(['default', 'kb_2']);
    expect(active.hotwords).toEqual(['滚动12个月']);
    expect(String(fetchMock.mock.calls[5][0])).toContain(
      '/api/v1/terms/active?kb_ids=default%2Ckb_2',
    );

    const usage = await client.getUsageSummary('mtg_1');
    expect(usage.meeting?.asr_duration_s).toBe(120);
    expect(usage.total.meeting_count).toBe(3);
    expect(String(fetchMock.mock.calls[6][0])).toContain(
      '/api/v1/usage/summary?meeting_id=mtg_1',
    );
  });
});

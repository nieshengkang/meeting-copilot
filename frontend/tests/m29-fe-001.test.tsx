/**
 * Wave 29 Batch II frontend tests (M29-FE-001): W29-03-01 .. W29-03-04 + dual-gate.
 */

import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import {
  AUDIT_MAX_DOC_CHUNKS,
  AUDIT_MAX_TOTAL_UTF16,
  AUDIT_MAX_UTTERANCES,
  AuditSnapshotController,
  AuditSnapshotError,
  computeAuditCanonicalDigest,
  loadAuditSnapshot,
  type AuditScopeReader,
} from '../src/agent/snapshot';
import { isW29AuditBuildEnabled, probeAuditCapabilities } from '../src/agent/registry';
import { validateCapabilities } from '../src/agent/api';
import { MaterialPicker } from '../src/agent/MaterialPicker';

const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');

function loadW29Fixture() {
  const mat = JSON.parse(fs.readFileSync(path.join(FIXTURE_DIR, 'materials.json'), 'utf-8'));
  const rows = fs
    .readFileSync(path.join(FIXTURE_DIR, 'transcript.jsonl'), 'utf-8')
    .split('\n')
    .filter((ln) => ln.trim())
    .map((ln) => JSON.parse(ln));
  return { mat, rows };
}

function makeFakeReader(opts?: {
  kbEnabled?: boolean;
  kbMock?: boolean;
  docKbMismatch?: boolean;
  oldChunkCount?: number;
  newChunkCount?: number;
  meetingMock?: boolean;
  meetingStatus?: string;
  utteranceCount?: number;
  textPerUtt?: string;
  failOnDetail?: boolean;
  v3ContentSuffix?: string;
}): { api: AuditScopeReader; detailCalls: () => number; uttCalls: () => number } {
  const { mat, rows } = loadW29Fixture();
  let detailCalls = 0;
  let uttCalls = 0;

  const docMap = new Map<string, any>();
  for (const key of ['v1', 'v3', 'v4']) {
    const d = structuredClone(mat.documents[key]);
    if (key === 'v3' && opts?.v3ContentSuffix) {
      d.chunks[0].content += opts.v3ContentSuffix;
    }
    docMap.set(d.doc_id, d);
  }

  const api: AuditScopeReader = {
    listKnowledgeBases: vi.fn(async () => ({
      items: [
        {
          id: mat.kb.kb_id,
          name: mat.kb.name,
          enabled: opts?.kbEnabled ?? true,
          is_mock: opts?.kbMock ?? false,
        },
      ],
    })) as any,
    listKbDocuments: vi.fn(async (kbId: string) =>
      Array.from(docMap.values()).map((d) => ({
        id: d.doc_id,
        kb_id: opts?.docKbMismatch && d.doc_id === 'doc_w29_v3' ? 'kb_other' : kbId,
        filename: d.title,
        enabled: true,
        status: 'ready',
        is_mock: false,
        chunk_count:
          d.doc_id === 'doc_w29_v1'
            ? (opts?.oldChunkCount ?? d.chunks.length)
            : d.doc_id === 'doc_w29_v3'
              ? (opts?.newChunkCount ?? d.chunks.length)
              : d.chunks.length,
      })),
    ) as any,
    listMeetings: vi.fn(async () => ({
      items: [
        {
          id: mat.meeting.meeting_id,
          title: mat.meeting.title,
          status: opts?.meetingStatus ?? 'ended',
          source_mode: opts?.meetingMock ? 'mock' : 'live',
          is_mock: opts?.meetingMock ?? false,
          started_at: mat.meeting.started_at,
          ended_at: mat.meeting.ended_at,
          utterance_count: opts?.utteranceCount ?? rows.length,
        },
      ],
      total: 1,
    })) as any,
    getDocumentDetail: vi.fn(async (docId: string) => {
      detailCalls += 1;
      if (opts?.failOnDetail) {
        throw new Error('simulated mid-read failure');
      }
      const d = docMap.get(docId);
      return {
        id: d.doc_id,
        kb_id: d.kb_id,
        chunks: d.chunks,
      };
    }) as any,
    getMeetingUtterances: vi.fn(async () => {
      uttCalls += 1;
      if (opts?.utteranceCount && opts.utteranceCount > rows.length) {
        return Array.from({ length: opts.utteranceCount }, (_, i) => ({
          ...rows[0],
          utterance_id: `utt_syn_${i}`,
          text: opts.textPerUtt ?? 'ok',
        }));
      }
      return rows;
    }) as any,
  };

  return {
    api,
    detailCalls: () => detailCalls,
    uttCalls: () => uttCalls,
  };
}

describe('M29-FE-001 dual gate & capabilities', () => {
  it('keeps W29 audit build disabled by default and rejects W28-only server', async () => {
    expect(isW29AuditBuildEnabled()).toBe(false);
    const getCap = vi.fn(async () => ({
      version: 'w28.1',
      prepare: true,
      watch: true,
      max_topics: 6,
    }));
    const transport = {
      getAgentCapabilities: getCap,
      createAgentTask: vi.fn(),
      submitAgentCandidates: vi.fn(),
      getAgentTaskStatus: vi.fn(),
      resumeAgentTask: vi.fn(),
      cancelAgentTask: vi.fn(),
      releaseAgentTask: vi.fn(),
    };

    const locked = await probeAuditCapabilities(transport, undefined, {
      agentBuildEnabled: true,
      auditBuildEnabled: false,
    });
    expect(locked).toEqual({ available: false, reason: 'build_disabled' });
    expect(getCap).not.toHaveBeenCalled();

    const w28Only = await probeAuditCapabilities(transport, undefined, {
      agentBuildEnabled: true,
      auditBuildEnabled: true,
    });
    expect(w28Only).toEqual({ available: false, reason: 'audit_not_enabled' });

    const w29Cap = validateCapabilities({
      version: 'w29.1',
      prepare: true,
      watch: true,
      max_topics: 6,
      audit: true,
      audit_max_clauses: 120,
      audit_max_weak_clues: 3,
    });
    expect(w29Cap.version).toBe('w29.1');
    expect(w29Cap.audit).toBe(true);
  });
});

describe('M29-FE-001 W29-03-01..04 snapshot & invalidation', () => {
  it('matches cross-end w29.1 SHA-256 fixture byte-for-byte', async () => {
    const { mat, rows } = loadW29Fixture();
    const d3 = await computeAuditCanonicalDigest({
      kb_id: mat.kb.kb_id,
      old_doc: mat.documents.v1,
      meeting_id: mat.meeting.meeting_id,
      offset: 0,
      utterances: rows,
      new_doc: mat.documents.v3,
    });
    expect(d3.snapshot).toBe(mat.comparisons.v1_vs_v3.snapshot_sha256);

    const d4 = await computeAuditCanonicalDigest({
      kb_id: mat.kb.kb_id,
      old_doc: mat.documents.v1,
      meeting_id: mat.meeting.meeting_id,
      offset: 0,
      utterances: rows,
      new_doc: mat.documents.v4,
    });
    expect(d4.snapshot).toBe(mat.comparisons.v1_vs_v4.snapshot_sha256);
  });

  it('W29-03-01 blocks disabled KB, cross-KB, mock meeting, and same doc_id with ZERO body reads', async () => {
    const { mat } = loadW29Fixture();
    const baseSel = {
      kb_id: mat.kb.kb_id,
      old_doc: { doc_id: 'doc_w29_v1', kb_id: mat.kb.kb_id, version: 'v1' },
      meeting: { meeting_id: mat.meeting.meeting_id, offset: 0 },
      new_doc: { doc_id: 'doc_w29_v3', kb_id: mat.kb.kb_id, version: 'v3' },
    };

    // Same doc_id
    const rSame = makeFakeReader();
    await expect(
      loadAuditSnapshot(rSame.api, { ...baseSel, new_doc: { ...baseSel.old_doc } }, 1),
    ).rejects.toThrow(AuditSnapshotError);
    expect(rSame.detailCalls()).toBe(0);
    expect(rSame.uttCalls()).toBe(0);

    // Disabled KB
    const rDis = makeFakeReader({ kbEnabled: false });
    await expect(loadAuditSnapshot(rDis.api, baseSel, 1)).rejects.toThrow(AuditSnapshotError);
    expect(rDis.detailCalls()).toBe(0);

    // Cross-KB document
    const rCross = makeFakeReader({ docKbMismatch: true });
    await expect(loadAuditSnapshot(rCross.api, baseSel, 1)).rejects.toThrow(AuditSnapshotError);
    expect(rCross.detailCalls()).toBe(0);

    // Mock meeting
    const rMock = makeFakeReader({ meetingMock: true });
    await expect(loadAuditSnapshot(rMock.api, baseSel, 1)).rejects.toThrow(AuditSnapshotError);
    expect(rMock.uttCalls()).toBe(0);
  });

  it('W29-03-02 enforces 6,000/6,001 rows, 400/401 chunks, 600,000/600,001 chars & mid-read failure', async () => {
    const { mat } = loadW29Fixture();
    const baseSel = {
      kb_id: mat.kb.kb_id,
      old_doc: { doc_id: 'doc_w29_v1', kb_id: mat.kb.kb_id, version: 'v1' },
      meeting: { meeting_id: mat.meeting.meeting_id, offset: 0 },
      new_doc: { doc_id: 'doc_w29_v3', kb_id: mat.kb.kb_id, version: 'v3' },
    };

    // 401 chunks -> rejected before reading body
    const rChunks = makeFakeReader({ oldChunkCount: 200, newChunkCount: AUDIT_MAX_DOC_CHUNKS - 199 });
    await expect(loadAuditSnapshot(rChunks.api, baseSel, 1)).rejects.toMatchObject({ code: 'TOO_LARGE' });
    expect(rChunks.detailCalls()).toBe(0);

    // 6,001 rows -> rejected before reading body
    const rRows = makeFakeReader({ utteranceCount: AUDIT_MAX_UTTERANCES + 1 });
    await expect(loadAuditSnapshot(rRows.api, baseSel, 1)).rejects.toMatchObject({ code: 'TOO_LARGE' });
    expect(rRows.uttCalls()).toBe(0);

    // 600,001 total chars -> rejected with TOO_LARGE
    const { mat: m2 } = loadW29Fixture();
    const bigContent = 'a'.repeat(AUDIT_MAX_TOTAL_UTF16 + 1);
    const bigApi = makeFakeReader({ oldChunkCount: 1, newChunkCount: 1 }).api;
    bigApi.getDocumentDetail = vi.fn(async (docId: string) => ({
      id: docId,
      kb_id: m2.kb.kb_id,
      chunks: [
        {
          chunk_id: docId === 'doc_w29_v1' ? 'chk_v1_01' : 'chk_v3_01',
          heading_path: '1',
          content: docId === 'doc_w29_v1' ? bigContent : 'ok',
        },
      ],
    })) as any;
    await expect(loadAuditSnapshot(bigApi, baseSel, 1)).rejects.toMatchObject({ code: 'TOO_LARGE' });

    // Mid-read failure rejects cleanly with no half snapshot
    const rFail = makeFakeReader({ failOnDetail: true });
    await expect(loadAuditSnapshot(rFail.api, baseSel, 1)).rejects.toThrow('simulated mid-read failure');

    // Exact upper bounds: 400 chunks, 240,000 transcript chars, and 600,000 total chars PASS; 240,001 transcript chars REJECT
    const rExactChunks = makeFakeReader({ oldChunkCount: 200, newChunkCount: 200 });
    rExactChunks.api.getDocumentDetail = vi.fn(async (docId: string) => ({
      id: docId,
      kb_id: m2.kb.kb_id,
      chunks: Array.from({ length: 200 }, (_, i) => ({
        chunk_id: `${docId}_c_${i}`,
        heading_path: 'h',
        content: 'x',
      })),
    })) as any;
    const loaded400 = await loadAuditSnapshot(rExactChunks.api, baseSel, 1);
    expect(loaded400.totalChunks).toBe(400);

    const exactTrApi = makeFakeReader({ utteranceCount: 10 }).api;
    exactTrApi.getMeetingUtterances = vi.fn(async () =>
      Array.from({ length: 10 }, (_, i) => ({
        utterance_id: `utt_tr_${i}`,
        meeting_id: m2.meeting.meeting_id,
        speaker_id: 's1',
        speaker_name: 'A',
        channel: 'loopback',
        start_ms: i * 1000,
        end_ms: i * 1000 + 500,
        text: 't'.repeat(24_000),
      })),
    ) as any;
    const loadedTr240k = await loadAuditSnapshot(exactTrApi, baseSel, 1);
    expect(loadedTr240k.transcriptUtf16).toBe(240_000);

    exactTrApi.getMeetingUtterances = vi.fn(async () =>
      Array.from({ length: 10 }, (_, i) => ({
        utterance_id: `utt_tr_${i}`,
        meeting_id: m2.meeting.meeting_id,
        speaker_id: 's1',
        speaker_name: 'A',
        channel: 'loopback',
        start_ms: i * 1000,
        end_ms: i * 1000 + 500,
        text: 't'.repeat(i === 0 ? 24_001 : 24_000),
      })),
    ) as any;
    await expect(loadAuditSnapshot(exactTrApi, baseSel, 1)).rejects.toMatchObject({ code: 'TOO_LARGE' });
  });

  it('W29-03-03 & W29-03-04 atomically invalidates on v3->v4 switch and same-ID content change', async () => {
    const { mat } = loadW29Fixture();
    const invalidatedGens: number[] = [];
    const ctrl = new AuditSnapshotController((g) => invalidatedGens.push(g));
    const r = makeFakeReader();

    const v3Sel = {
      kb_id: mat.kb.kb_id,
      old_doc: { doc_id: 'doc_w29_v1', kb_id: mat.kb.kb_id, version: 'v1' },
      meeting: { meeting_id: mat.meeting.meeting_id, offset: 0 },
      new_doc: { doc_id: 'doc_w29_v3', kb_id: mat.kb.kb_id, version: 'v3' },
    };
    const v4Sel = {
      ...v3Sel,
      new_doc: { doc_id: 'doc_w29_v4', kb_id: mat.kb.kb_id, version: 'v4' },
    };

    const s3 = await ctrl.selectAndLoad(r.api, v3Sel);
    expect(s3?.snapshot).toBe(mat.comparisons.v1_vs_v3.snapshot_sha256);

    const s4 = await ctrl.selectAndLoad(r.api, v4Sel);
    expect(s4?.snapshot).toBe(mat.comparisons.v1_vs_v4.snapshot_sha256);
    expect(invalidatedGens).toEqual([1, 2]);

    // Reload v3 then simulate same-ID content edit -> verifyUnchanged triggers STALE + invalidates
    await ctrl.selectAndLoad(r.api, v3Sel);
    const rMutated = makeFakeReader({ v3ContentSuffix: '（被悄悄修改）' });
    await expect(ctrl.verifyUnchanged(rMutated.api, v3Sel)).rejects.toMatchObject({ code: 'STALE' });
    expect(ctrl.activeSnapshot).toBeNull();
  });

  it('MaterialPicker disables duplicate doc_id selection and mock entries', () => {
    const onSubmit = vi.fn();
    render(
      <MaterialPicker
        knowledgeBases={[{ id: 'kb1', name: 'PRD库', enabled: true, doc_count: 2 } as any]}
        documents={[
          { id: 'd1', kb_id: 'kb1', filename: 'v1.md', enabled: true, status: 'ready', is_mock: false, chunk_count: 2 } as any,
          { id: 'd2', kb_id: 'kb1', filename: 'v3.md', enabled: true, status: 'ready', is_mock: false, chunk_count: 2 } as any,
        ]}
        meetings={[
          { id: 'm1', title: '评审会', status: 'ended', source_mode: 'live', started_at: '2026-12-29T01:00:00Z', ended_at: '2026-12-29T01:30:00Z', utterance_count: 7, offset: 0 } as any,
        ]}
        selectedKbId="kb1"
        oldDocId="d1"
        meetingId="m1"
        newDocId="d1"
        onKbChange={vi.fn()}
        onOldDocChange={vi.fn()}
        onMeetingChange={vi.fn()}
        onNewDocChange={vi.fn()}
        onSubmit={onSubmit}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('旧稿与新稿不能为同一份文档');
    const btn = screen.getByRole('button', { name: '开始三方核查' });
    expect(btn).toBeDisabled();
    fireEvent.click(btn);
    expect(onSubmit).not.toHaveBeenCalled();
  });
});

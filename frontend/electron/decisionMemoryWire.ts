import { request } from 'node:http';
import { createHash } from 'node:crypto';
import type { Change, Selection, Source, Version } from './decisionMemoryTypes';

// Bundle this module with esbuild to include the evidence rules outside the Electron tsc root.
interface Meeting {
  id: string; title: string; started_at: string; ended_at: string; utterance_count: number; status: string; source_mode: string;
}
interface Utterance {
  meeting_id: string; utterance_id: string; start_ms: number; end_ms: number; speaker_id: string;
  speaker_name: string; channel: string; text: string; is_mock?: boolean;
}
type Transcript = [Meeting, Utterance[]];
interface Speech {
  id: string; meetingId: string; meetingTitle: string; startedAt: string; utteranceId: string;
  startMs: number; speaker: string; text: string;
}
interface Rules {
  candidates(speeches: Speech[], topic: string, main: string): { source: Source; withdrawal: boolean }[];
  linked(speeches: Speech[], topic: string, source: Source, previous: Version): boolean;
  displayed(meetings: Meeting[], speeches: Speech[]): string;
}

type Route = 'list' | 'detail' | 'prepare' | 'commit' | 'cancel' | 'result';
export interface Wire {
  post<T>(route: Route, body: object): Promise<T>;
  digest(selection: Selection, change: Change): Promise<string>;
}
function hash(input: string) {
  return createHash('sha256').update(input).digest('hex');
}
export function digestOf(topic: string, transcripts: Transcript[]) {
  return hash(JSON.stringify([topic, transcripts.map(([m, rows]) => [
    m.id, m.started_at, m.ended_at,
    [...rows].sort((a, b) => a.start_ms - b.start_ms || (a.utterance_id < b.utterance_id ? -1 : 1))
      .map(r => [r.utterance_id, r.start_ms, r.end_ms, r.speaker_id, r.channel, r.text]),
  ])]));
}

export function createWire(port: number, token: string, capability: string, live: () => boolean): Wire {
  function send<T>(path: string, until: number, body?: object): Promise<T> {
    return new Promise((resolve, reject) => {
      const payload = body && JSON.stringify(body);
      const ms = until - performance.now();
      if (!live() || ms <= 0 || (payload && Buffer.byteLength(payload) > 16384)) return reject();
      // node:http without a shared agent, proxy, redirect handling or retries.
      const req = request({
        host: '127.0.0.1', port, agent: false, path, method: body ? 'POST' : 'GET',
        headers: {
          'X-MC-Token': token,
          ...(payload ? {
            'X-MC-J4-Capability': capability, 'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(payload),
          } : {}),
        },
      });
      const timer = setTimeout(() => { req.destroy(); reject(); }, ms);
      req.on('close', () => clearTimeout(timer));
      req.on('error', () => reject());
      req.on('response', response => {
        const chunks: Buffer[] = [];
        let size = 0;
        response.on('error', () => reject());
        response.on('data', (chunk: Buffer) => {
          size += chunk.length;
          if (size > (payload ? 131072 : 16 * 1024 * 1024)) { req.destroy(); reject(); }
          else chunks.push(chunk);
        });
        response.on('end', () => {
          if (!live() || performance.now() >= until || response.statusCode !== 200 ||
            (payload && response.headers['cache-control'] !== 'no-store')) return reject();
          try {
            resolve(JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks))));
          } catch { reject(); }
        });
      });
      req.end(payload);
    });
  }
  return {
    post: (route, body) => send('/api/v1/decision-memory/' + route, performance.now() + 15000, body),
    async digest({ meeting_ids, topic }, { source, snapshot, offsets, action, target }) {
      const until = performance.now() + 15000;
      if (!source || source.meeting_id !== meeting_ids[0] || offsets?.length !== meeting_ids.length ||
        !['confirm','revise','reconfirm','withdraw'].includes(action) ||
        (action === 'confirm' ? !!target : target?.state !== (action === 'reconfirm' ? 'stale' : 'current'))) throw Error();
      const meetings: Meeting[] = [];
      const pages = new Map<number, Meeting[]>();
      for (const [index, id] of meeting_ids.entries()) {
        const offset = offsets[index];
        if (!pages.has(offset)) {
          pages.set(offset, (await send<{ items: Meeting[] }>('/api/v1/meetings?limit=50&offset=' + offset, until)).items);
        }
        const found = pages.get(offset)!.filter(m => m.id === id);
        const m = found[0];
        if (found.length !== 1 || m.status !== 'ended' || m.source_mode !== 'live' ||
          !(Date.parse(m.started_at) <= Date.parse(m.ended_at) && Date.parse(m.ended_at) <= Date.now()) ||
          (index && Date.parse(m.started_at) >= Date.parse(meetings[0].started_at)) ||
          !Number.isSafeInteger(m.utterance_count) || m.utterance_count < 1) throw Error();
        meetings.push(m);
      }
      if (meetings.reduce((sum, m) => sum + m.utterance_count, 0) > 6000) throw Error();
      const transcripts: Transcript[] = [];
      const speeches: Speech[] = [];
      let size = 0;
      for (const m of meetings) {
        const { items } = await send<{ items: Utterance[] }>('/api/v1/meetings/' + m.id + '/utterances', until);
        if (items.length !== m.utterance_count || new Set(items.map(r => r.utterance_id)).size !== items.length) throw Error();
        for (const r of items) {
          if (r.meeting_id !== m.id || r.is_mock || typeof r.text !== 'string' ||
            !Number.isSafeInteger(r.start_ms) || r.start_ms < 0 || (size += r.text.length) > 240000) throw Error();
          speeches.push({
            id: JSON.stringify(['speech', m.id, r.utterance_id]), utteranceId: r.utterance_id, meetingId: m.id,
            meetingTitle: m.title, startedAt: m.started_at, startMs: r.start_ms,
            speaker: r.speaker_name || '未命名发言人', text: r.text,
          });
        }
        transcripts.push([m, items]);
      }
      const rules: Rules = require('../src/review/memory/evidence');
      if (hash(rules.displayed(meetings, speeches)) !== snapshot) throw Error();
      const matches = rules.candidates(speeches, topic, meetings[0].id).filter(({ source: s, withdrawal }) =>
        withdrawal === (action === 'withdraw') && s.utterance_id === source.utterance_id &&
        s.start_cp === source.start_cp && s.end_cp === source.end_cp);
      if (matches.length !== 1 || !live() || performance.now() >= until) throw Error();
      if (target) {
        const detail = await send<{ epoch: string; versions: Version[] }>('/api/v1/decision-memory/detail', until, {
          selection: { meeting_ids, topic }, decision_id: target.decision_id, epoch: target.epoch,
        });
        const previous = detail.versions.at(-1);
        if (detail.epoch !== target.epoch || previous?.decision_id !== target.decision_id ||
          previous.revision !== target.revision || previous.state !== target.state ||
          !rules.linked(speeches, topic, source, previous) || performance.now() >= until) throw Error();
      }
      return digestOf(topic, transcripts);
    },
  };
}

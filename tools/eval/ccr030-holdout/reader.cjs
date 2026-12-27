'use strict';

// T31-4. The private pipe admits exactly one anonymised synthetic S, with no
// labels, arm information, paths, answer keys or generic backend passthrough.
const code = value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(value);
const time = n => Number.isSafeInteger(n) && n >= 0 && n <= 8_640_000_000_000_000;
const string = s => typeof s === 'string' && !/[\uD800-\uDFFF]/u.test(s);
function requireValid(ok) {
  if (!ok) throw new Error('invalid_input');
}
function keys(item, names) {
  requireValid(item !== null && typeof item === 'object' && Object.getPrototypeOf(item) === Object.prototype &&
    Reflect.ownKeys(item).sort().join(' ') === names.split(' ').sort().join(' ') &&
    names.split(' ').every(k => Object.hasOwn(item, k)));
}
function list(items, min, max) {
  requireValid(Array.isArray(items) && items.length >= min && items.length <= max &&
    Object.keys(items).length === items.length);
}
function validate(input) {
  keys(input, 'snapshot_ref snapshot');
  requireValid(code(input.snapshot_ref));
  const s = input.snapshot;
  keys(s, 'topic timepoint meetings documents');
  list(s.meetings, 1, 8);
  list(s.documents, 0, 3);
  requireValid(time(s.timepoint) && s.timepoint <= Date.now() && string(s.topic) && s.topic.length <= 60 &&
    (s.meetings.length === 1 || s.topic.trim().length > 0));
  const ids = new Set(), versions = new Set();
  const unique = (set, id) => {
    requireValid(code(id) && !set.has(id));
    set.add(id);
  };
  let length = 0, utterances = 0;
  for (const m of s.meetings) {
    keys(m, 'id started_at ended_at status source_mode rows');
    unique(ids, m.id);
    requireValid(m.status === 'ended' && m.source_mode === 'live' && time(m.started_at) &&
      time(m.ended_at) && m.started_at <= m.ended_at && m.ended_at <= s.timepoint &&
      (m === s.meetings[0] || m.started_at < s.meetings[0].started_at));
    list(m.rows, 1, 6000);
    let last = 0;
    for (const row of m.rows) {
      keys(row, 'id speaker start_ms text');
      unique(ids, row.id);
      requireValid(row.start_ms >= last && row.start_ms <= m.ended_at - m.started_at);
      last = row.start_ms;
      requireValid(code(row.speaker) && time(row.start_ms) && string(row.text) && row.text.trim());
      length += row.text.length;
      requireValid(length <= 240000 && ++utterances <= 6000);
    }
  }
  let chunks = 0;
  for (const d of s.documents) {
    keys(d, 'id kb_id family version filename updated_at enabled status chunks');
    unique(ids, d.id);
    const version = JSON.stringify([d.family, d.version]);
    requireValid(code(d.kb_id) && d.kb_id === s.documents[0].kb_id && code(d.family) &&
      code(d.filename) && code(d.version) && !versions.has(version) && time(d.updated_at) &&
      d.updated_at <= s.timepoint && d.enabled === true && d.status === 'ready');
    versions.add(version);
    list(d.chunks, 1, 400);
    const indexes = new Set();
    for (const row of d.chunks) {
      keys(row, 'id chunk_index heading text');
      unique(ids, row.id);
      requireValid(time(row.chunk_index) && row.chunk_index < d.chunks.length && !indexes.has(row.chunk_index));
      indexes.add(row.chunk_index);
      requireValid(string(row.heading) && string(row.text) && row.text.trim());
      length += row.text.length;
      requireValid(length <= 600000 && ++chunks <= 400);
    }
  }
  return structuredClone(input);
}

const iso = ms => new Date(ms).toISOString();
function catalog(s) {
  const meetings = s.meetings.map(m => ({
    id: m.id, title: m.id, status: m.status, source_mode: m.source_mode, started_at: iso(m.started_at),
    ended_at: iso(m.ended_at), utterance_count: m.rows.length,
  }));
  const documents = s.documents.map(d => ({
    id: d.id, kb_id: d.kb_id, filename: d.filename, version: d.version,
    updated_at: iso(d.updated_at), enabled: true, status: 'ready', is_mock: false,
    chunk_count: d.chunks.length,
  }));
  return { meetings, documents };
}

// Mirror the renderer's readSnapshot order for the separate count audit only.
// This view is never sent to the browser. It must read the authenticated API.
function workerInput(input) {
  const s = validate(input).snapshot;
  const { meetings, documents } = catalog(s);
  const [current, ...prior] = meetings.map(m => ({ ...m, offset: 0 }));
  const speeches = [...s.meetings.slice(1), s.meetings[0]].flatMap(m => m.rows.map(r => ({
    id: JSON.stringify(['speech', m.id, r.id]), utteranceId: r.id, meetingId: m.id,
    meetingTitle: m.id, startedAt: iso(m.started_at), startMs: r.start_ms, speaker: r.speaker, text: r.text,
  })));
  const baseline = s.documents.flatMap(d => [...d.chunks].sort((a,b) => a.chunk_index - b.chunk_index).map(c => ({
    id: JSON.stringify(['document', d.kb_id, d.id, d.version, c.id]),
    chunkId: c.id, chunkIndex: c.chunk_index, docId: d.id, kbId: d.kb_id,
    filename: d.filename, version: d.version, heading: c.heading, text: c.text,
  })));
  return { scope: { current, prior, topic: s.topic.trim(), documents }, speeches, baseline };
}

const deny = Object.freeze({ status: 404, json: null, kind: 'denied' });
function makeReader(input, origin, token) {
  const s = validate(input).snapshot;
  const { meetings, documents } = catalog(s);
  const kb = documents[0]?.kb_id;
  const routes = new Map();
  const add = (route, json, kind = 'read', status = 200) => {
    routes.set(origin + '/api/v1/' + route, { status, json, kind });
  };
  add('meetings?limit=50&offset=0', { items: meetings, total: meetings.length });
  add('kbs', { items: kb ? [{ id: kb, name: kb, enabled: true }] : [] });
  if (kb) add('kbs/' + kb + '/documents', { items: documents });
  for (const [i, doc] of s.documents.entries()) {
    add('documents/' + doc.id, { document: documents[i], chunks: doc.chunks.map(c => ({
      id: c.id, chunk_index: c.chunk_index, heading_path: c.heading, content: c.text,
    })) });
  }
  for (const m of s.meetings) {
    const base = 'meetings/' + m.id + '/';
    add(base + 'utterances', { items: m.rows.map(r => ({
      utterance_id: r.id, meeting_id: m.id, speaker_name: r.speaker, start_ms: r.start_ms,
      text: r.text, is_mock: false,
    })) });
    // History bootstrap in both pinned builds. No recordings, QAs or summaries.
    for (const path of ['segments', 'qas', 'action-items']) add(base + path, { items: [] }, 'boot');
    add(base + 'summary', null, 'boot', 404);
  }
  add('meetings/current', { meeting: null }, 'boot');
  add('audio/devices', { inputs: [], outputs: [], backend: 'mock', is_mock: true }, 'boot');
  add('terms/active', { items: [], hotwords: [] }, 'boot');
  if (kb) add('terms/active?kb_ids=' + kb, { items: [], hotwords: [] }, 'boot');
  add('settings', { audio: { mic_enabled: false }, asr: { provider: 'mock' },
    embedding: { provider: 'mock' }, llm: { profiles: [] }, network: {}, explain: {} }, 'boot');
  return ({ method, url, referer, credential }) => {
    if (method !== 'GET' || !token || credential !== token || referer !== origin + '/index.html') return deny;
    return structuredClone(routes.get(url) ?? deny);
  };
}

module.exports = { validate, makeReader, workerInput };

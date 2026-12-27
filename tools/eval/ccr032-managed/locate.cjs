'use strict';

// Only full captions and exact, successfully opened previews can identify a source.
// Locations use Unicode scalar offsets in the sealed, un-normalized copy.
class Gap extends Error {
  constructor(reason) {
    super(reason);
    this.code = reason;
  }
}

function check(value, reason = 'mismatch') {
  if (!value) throw new Gap(reason);
}

function catalogOf({speeches, baseline}) {
  const labels = new Map();
  const format = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai' });
  for (const row of [...speeches, ...baseline]) {
    const elapsed = Math.trunc(row.startMs / 1000);
    const label = (row.chunkId
      ? [row.filename, row.version, row.heading]
      : [row.meetingTitle, format.format(new Date(row.startedAt)), row.speaker,
         Math.floor(elapsed / 60) + ':' + String(elapsed % 60).padStart(2, '0')]
    ).filter(Boolean).join(' · ');
    if (!labels.has(label)) labels.set(label, new Map());
    const previews = labels.get(label);
    // Ambiguity is permanent even if a third preview matches.
    previews.set(row.text, previews.has(row.text) ? null : row);
  }
  return labels;
}

function locate(catalog, label, verbatim) {
  const hit = catalog.get(label)?.get(verbatim);
  check(hit !== undefined);
  check(hit !== null, 'ambiguous');
  return hit;
}

function position(row, from = 0, to = row.text.length) {
  const {text} = row;
  check(Number.isSafeInteger(from) && Number.isSafeInteger(to) &&
    from >= 0 && from < to && to <= text.length);
  const prefix = text.slice(0, from);
  const interval = text.slice(from, to);
  check(prefix.isWellFormed() && interval.isWellFormed());
  const start = [...prefix].length;
  const end = start + [...interval].length;
  check([...text].slice(start, end).join('') === interval);
  return {source: row.utteranceId ?? row.chunkId, version: row.version ?? null, start, end};
}

function exact(row, excerpt) {
  const at = row.text.indexOf(excerpt);
  check(at >= 0);
  check(row.text.indexOf(excerpt, at + 1) === -1, 'ambiguous');
  return position(row, at, at + excerpt.length);
}

function spoken(row, excerpts) {
  const quotes = new Set(excerpts.filter(q => q && row.utteranceId && row.text.includes(q)));
  if (!quotes.size) return [position(row)];
  return Array.from(quotes, q => exact(row, q)).sort((a, b) => a.start - b.start);
}

function binding(chunks, quote) {
  check(chunks.length && typeof quote === 'string' && quote.length, 'missing');
  check(chunks.every(row => row.chunkId));
  check(new Set(chunks.map(row => row.chunkId)).size === chunks.length, 'ambiguous');
  if (chunks.every(row => row.text.includes(quote))) {
    return chunks.map(row => exact(row, quote));
  }

  // A composite quote can concatenate separated conditions, body and suffix.
  // Consume each source in its registered order; never fill a missing block.
  let offset = 0;
  const intervals = [];
  for (let i = 0; i < chunks.length; i++) {
    const row = chunks[i];
    check(row.docId === chunks[0].docId && row.version === chunks[0].version &&
      (!i || row.chunkIndex > chunks[i - 1].chunkIndex));
    const before = offset;
    const phrases = row.text.match(/[^。；;！!？?\r\n]+[。；;！!？?]*/gu) || [];
    for (const phrase of phrases) {
      const part = phrase.trim();
      if (part && quote.startsWith(part, offset)) {
        intervals.push(exact(row, part));
        offset += part.length;
      }
    }
    check(offset > before);
  }
  check(offset === quote.length);
  return intervals;
}

function citation(opened, quote, direct, rank) {
  const item = {rank, direct, positions: [], reason: opened.reason};
  if (item.reason === null) {
    try {
      item.positions = binding(opened.rows.filter(row => row.chunkId), quote);
    } catch (err) {
      item.reason = err instanceof Gap ? err.code : 'missing';
    }
  }
  return item;
}

module.exports = {Gap, check, catalogOf, locate, position, spoken, binding, citation};

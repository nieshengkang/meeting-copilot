import { traceDecisions, type DecisionEvent } from '../decisions';
import { decisionPhrases, key, mentions } from '../decisionPhrases';
import type { Version, Source } from './contract';
import type { Speech } from '../model';

export type InputSpeech = Speech & { utteranceId: string };
export type InputMeeting = {
  id: string; title: string; started_at: string | null; ended_at: string | null; utterance_count: number;
};

function valid(text: string, start: number, end: number) {
  if (typeof Intl.Segmenter !== 'function' || text.length > 1200 || [...text].length > 600 ||
    /[\p{Cs}\p{Cc}\u202a-\u202e\u2066-\u2069]/u.test(text) ||
    !Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > text.length ||
    !text.slice(start, end).trim() || [...text.slice(start, end)].length > 240) return false;
  const segments = new Intl.Segmenter('zh', { granularity: 'grapheme' }).segment(text);
  return segments.containing(start)?.index === start && (end === text.length || segments.containing(end)?.index === end);
}
export function codePoints(text: string, start: number, end: number) {
  if (!valid(text, start, end)) return;
  return { start_cp: [...text.slice(0, start)].length, end_cp: [...text.slice(0, end)].length };
}
export function utf16(text: string, start: number, end: number): [number, number] | undefined {
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end > [...text].length) return;
  const a = [...text].slice(0, start).join('').length;
  const b = [...text].slice(0, end).join('').length;
  if (valid(text, a, b)) return [a, b];
}

// A detached qualification or reversal could qualify the selected sentence.
// Allow multiple sentences only when every sentence has its own explicit subject
// and independently parsed conclusion. Do this before topic filtering.
function completeUtterance(text: string) {
  if (/[?？]|作废|失效|不算数|口误|说错|未获准|没获准|未批准|没批准|未同意|不同意|未生效|未通过|未批|否决|暂缓|搁置|再议|仅供参考/.test(text)) return false;
  if (/(?:等待|仍待|还待|尚待|待|等|须|需)(?:要|经|经过)?(?:领导|老板|主管|负责人|上级|经理|公司|正式)?(?:签字|签批|同意|确认|核准|批准|审批|审核|通过|表决|拍板|评审)/.test(text.replace(/\s+/gu, ''))) return false;
  const parts = text.split(/[。；;！!]/).map(part => part.trim()).filter(Boolean);
  if (parts.length < 2) return true;
  return parts.every(part => {
    const phrases = [...decisionPhrases(part, '')];
    return phrases.length === 1 && phrases[0].quote === part &&
      ['decided', 'changed', 'withdrawn'].includes(phrases[0].kind) &&
      !/^(?:但|不过|其实|然而|只|仅|除|限|前提|另需|上述|此|该|这|那)/.test(part);
  });
}

export function candidates(speeches: InputSpeech[], topic: string, meetingId: string, events?: DecisionEvent[]) {
  const byId = new Map(speeches.map(s => [s.id, s]));
  const timeline = events ?? traceDecisions(speeches, topic).timeline;
  return timeline.flatMap(event => {
    const s = byId.get(event.atId);
    const { offset, detail } = event;
    const withdrawal = event.kind === 'withdrawn' && event.state === 'withdrawn' && !!event.before;
    const current = (event.kind === 'decided' || event.kind === 'changed') && event.state === 'current';
    if (!s || s.meetingId !== meetingId || (!current && !withdrawal) || offset === undefined || event.caution ||
      !mentions(detail, topic) ||
      s.text.length > 1200 || s.text.slice(offset, offset + detail.length) !== detail ||
      s.text.indexOf(detail) !== s.text.lastIndexOf(detail)) return [];
    if (!completeUtterance(s.text)) return [];
    const left = s.text.slice(0, offset).trimEnd();
    const right = s.text.slice(offset + detail.length).trimStart();
    if ((left && !/[。；;！!？?]$/.test(left)) || (right && !/^[。；;！!？?]/.test(right))) return [];
    if (/建议|提议|待定|未批|未获批|未通过|不通过|假如|如果|是否|可能|待确认|暂定|尚未|否决|例如|[?？]/.test(s.text)) return [];
    const range = codePoints(s.text, offset, offset + detail.length);
    if (!range) return [];
    return [{ source: { meeting_id: meetingId, utterance_id: s.utteranceId, ...range }, withdrawal, detail, speech: s, event }];
  });
}

// A target is eligible only if the exact prior clause is present in this same
// timeline. An invalidated original can be rechecked at its existing position,
// never presented as a valid historical quotation.
export function linked(speeches: InputSpeech[], topic: string, source: Source, previous: Version, events?: DecisionEvent[]) {
  const timeline = events ?? traceDecisions(speeches, topic).timeline;
  const byId = new Map(speeches.map(s => [s.id, s]));
  function locate(ref: Source) {
    const matched = timeline.filter(event => {
      const s = byId.get(event.atId);
      if (!s || s.meetingId !== ref.meeting_id || s.utteranceId !== ref.utterance_id ||
          event.offset === undefined || s.text.length > 1200) return false;
      const location = codePoints(s.text, event.offset, event.offset + event.detail.length);
      return location?.start_cp === ref.start_cp && location.end_cp === ref.end_cp;
    });
    return matched.length === 1 ? matched[0] : undefined;
  }
  const current = locate(source);
  const prior = locate(previous.evidence);
  if (!current || !prior || current.caution || prior.caution ||
    !['current','withdrawn'].includes(current.state) || !['decided','changed'].includes(prior.kind) ||
    !['decided','changed','withdrawn'].includes(current.kind) ||
    key(current.title) !== key(prior.title) || key(current.scope ?? '') !== key(prior.scope ?? '')) return false;
  if (current === prior) return previous.state === 'stale';
  const first = byId.get(prior.atId)!;
  const last = byId.get(current.atId)!;
  const elapsed = Date.parse(last.startedAt) + last.startMs - Date.parse(first.startedAt) - first.startMs;
  if (first.id === last.id ? source.start_cp < previous.evidence.end_cp : !(elapsed > 0)) return false;
  if (current.kind === 'changed' || current.kind === 'withdrawn') {
    return current.before === prior.detail && current.sourceIds.includes(prior.atId);
  }
  return false;
}

// Compare what the user actually saw, including page metadata and displayed speaker.
// The server digest separately binds channel, end time and the stable speaker identity.
export function displayed(meetings: InputMeeting[], speeches: InputSpeech[]) {
  return JSON.stringify(meetings.map(m => [
    m.id, m.title, m.started_at, m.ended_at, m.utterance_count,
    speeches.filter(s => s.meetingId === m.id)
      .sort((a, b) => a.startMs - b.startMs || (a.utteranceId < b.utteranceId ? -1 : 1))
      .map(s => [s.utteranceId, s.startMs, s.speaker, s.text]),
  ]));
}

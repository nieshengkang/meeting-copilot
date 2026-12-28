import { decisionPhrases, key, mentions } from './decisionPhrases';
import type { DecisionPhrase } from './decisionPhrases';
import type { Finding, Speech } from './model';

export interface DecisionEvent extends Finding {
  /** An interrogative without an explicit pending marker, independent of confidence. */
  questionOnly?: true;
  kind: 'proposed' | 'decided' | 'changed' | 'withdrawn' | 'pending' | 'resolved';
  state: 'current' | 'superseded' | 'withdrawn' | 'uncertain' | 'closed';
  atId: string;
  offset?: number;
  /** Speech that explicitly superseded or withdrew this decision. */
  endedBy?: string;
  caution?: string;
  /** Original qualification attached to this clause, retained in the comparison key. */
  scope?: string;
}

export interface DecisionReport {
  timeline: DecisionEvent[];
  open: OpenQuestion[];
  resolved: Finding[];
  possible: Finding[];
  brief: Finding[];
}

type OpenQuestion = Finding & { questionOnly?: true; possible?: true };

type Pending = Extract<DecisionPhrase, { kind: 'pending' }>;
type Conclusion = Extract<DecisionPhrase, { kind: 'decided' | 'changed' | 'withdrawn' }>;
type Version = { events: DecisionEvent[]; from?: string };
type Alternatives = Map<string, Version>;

function unique(ids: string[]) {
  return [...new Set(ids)];
}

function subjectOf(text: string) {
  return key(text.replace(/(?:这个)?问题$/, ''));
}

function isConversationCheck(phrase: Pending & { quote: string }) {
  if (phrase.explicit || phrase.question !== 'question') return false;
  const quote = key(phrase.quote);
  // The question parser treats a trailing 么 as a cue, even in 那么，….
  if (!quote.endsWith('?') && /^(?:那么|这么|要么|多么)(?:（|$)/.test(phrase.subject)) return true;
  // Only ignore complete standalone turns. A named feature, role or other
  // condition makes this a potentially substantive question.
  const check = quote.replace(/^[喂嗯啊哦,]*(?:(?:大家|各位|您|你们?),?)?/, '');
  return /^(?:然后呢|还有呢|试音|(?:能听[到见]|听得[到见])(?:我(?:说话|的声音)?)?[吗么]|(?:能看[到见]|看得[到见])(?:我(?:的)?(?:共享的?)?|共享的?)屏幕[吗么])\??$/.test(check);
}

/** An explicit answer may close one exact question. A decision about a topic
 * does not, by itself, settle every issue containing the topic's name. */
function answerKeys(phrase: Pending) {
  const subject = subjectOf(phrase.subject);
  const keys = ['resolved/' + subject];
  if (phrase.question === 'choice') keys.push('choice/' + subject);
  const sides = subject.split('是否');
  if (sides.length === 2 && sides[1]) {
    const [prefix, predicate] = sides;
    keys.push('answer/' + prefix + predicate, 'answer/' + prefix + '不' + predicate);
  }
  return keys;
}

type Position = { time: number; meetingId: string; sequence: number };
type Response = Pick<DecisionEvent, 'detail' | 'offset' | 'atId'>;
type Turn =
  | { type: 'ask'; event: DecisionEvent; phrase: Pending; keys: string[] }
  | { type: 'strict'; event: DecisionEvent; keys: string[] }
  | { type: 'possible'; event: Response; keys: string[] };

/** Replay only after all selected revisions, withdrawals and qualifications.
 * A question closed in an earlier lifecycle cannot consume a later answer. */
function questionTracker(turns: Turn[], positions: Map<string, Position>) {
  const open = new Map<string, { events: DecisionEvent[]; answers: string[]; hints: Finding[] }>();
  const matches = new Map<string, Set<string>>();
  const resolved: DecisionEvent[] = [];
  // Index competing questions before replay. IDs break display ties only.
  // A null entry means more than one utterance asked at this instant.
  const askedAt = new Map<string, string | null>();
  for (const turn of turns) {
    if (turn.type !== 'ask') continue;
    const { atId } = turn.event;
    const time = positions.get(atId)!.time;
    for (const answer of turn.keys) {
      const slot = time + '/' + answer;
      const previous = askedAt.get(slot);
      askedAt.set(slot, previous === undefined || previous === atId ? atId : null);
    }
  }
  for (const turn of turns) {
    if (turn.type === 'ask') {
      const { phrase, event } = turn;
      const id = phrase.question + '/' + subjectOf(phrase.subject);
      let thread = open.get(id);
      if (!thread) {
        thread = { events: [], answers: turn.keys, hints: [] };
        open.set(id, thread);
        for (const answer of thread.answers) {
          if (!matches.has(answer)) matches.set(answer, new Set());
          matches.get(answer)!.add(id);
        }
      }
      thread.events.push(event);
      continue;
    }
    const ids = unique(turn.keys.flatMap(k => [...(matches.get(k) ?? [])]));
    if (ids.length !== 1) continue;
    const id = ids[0];
    const thread = open.get(id)!;
    const question = thread.events.at(-1)!;
    const asked = positions.get(question.atId)!;
    const reply = positions.get(turn.event.atId)!;
    if (turn.keys.some(answer => {
      const other = askedAt.get(reply.time + '/' + answer);
      return other !== undefined && other !== turn.event.atId;
    })) continue;
    if (question.atId === turn.event.atId
      ? !(question.offset! < turn.event.offset!) : !(asked.time < reply.time)) continue;

    if (turn.type === 'possible') {
      if (asked.meetingId === reply.meetingId && reply.sequence - asked.sequence <= 2) {
        thread.hints.push({
          level: 'review', title: question.title, detail: '对象和动作一致，但回应未明确确认，请对照原话。',
          before: question.detail, after: turn.event.detail,
          sourceIds: unique([question.atId, turn.event.atId]),
        });
      }
      continue;
    }
    const answer = turn.event;
    if (answer.caution || (answer.kind !== 'resolved' && answer.state !== 'current')) continue;
    open.delete(id);
    for (const k of thread.answers) matches.get(k)?.delete(id);
    const first = thread.events[0];
    for (const event of thread.events) event.state = 'closed';
    const resolution: DecisionEvent = {
      ...answer, kind: 'resolved', state: 'closed', level: 'info',
      title: first.title, before: first.detail, after: answer.detail,
      sourceIds: unique([...thread.events.map((e) => e.atId), ...answer.sourceIds]),
    };
    resolved.push(resolution);
    if (answer.kind === 'resolved') Object.assign(answer, resolution);
  }

  const possible: Finding[] = [];
  const remaining = [...open.values()].map(({ events, hints }) => {
    const explicit = events.filter(e => !e.questionOnly).at(-1);
    const latest = explicit ?? events.at(-1)!;
    possible.push(...hints);
    const item: OpenQuestion = {
      title: latest.title, detail: latest.detail, level: 'review',
      ...(!explicit && { questionOnly: true }), ...(hints.length > 0 && { possible: true }),
      sourceIds: unique(events.map(e => e.atId)),
    };
    return { item, time: positions.get(latest.atId)!.time, latest };
  });
  remaining.sort((a, b) => {
    if (a.item.questionOnly || b.item.questionOnly) return Number(!!a.item.questionOnly) - Number(!!b.item.questionOnly);
    return b.time - a.time || a.latest.atId.localeCompare(b.latest.atId) || a.latest.offset! - b.latest.offset!;
  });
  return { open: remaining.map(row => row.item), resolved, possible };
}

function compareWith(event: DecisionEvent, prior: DecisionEvent) {
  event.before = prior.detail;
  event.after = event.detail;
  event.sourceIds = unique([prior.atId, event.atId]);
}

function setState(version: Version, state: DecisionEvent['state'], endedBy?: string) {
  for (const entry of version.events) {
    entry.state = state;
    entry.level = state === 'uncertain' ? 'attention' : 'info';
    if (endedBy) entry.endedBy = endedBy;
  }
}

/** Keep simultaneous alternatives until a revision actually identifies one.
 * Removing the latest revision never reinstates a superseded version. */
function applyConclusion(choices: Alternatives, phrase: Conclusion, event: DecisionEvent) {
  const value = key(phrase.value ?? '');
  const beforeCount = choices.size;
  let from: string | undefined;
  if (phrase.kind !== 'decided') {
    const oldValue = phrase.kind === 'withdrawn' ? phrase.value : phrase.from;
    from = oldValue !== undefined ? key(oldValue) : choices.size === 1 ? choices.keys().next().value : undefined;
    const prior = from === undefined ? undefined : choices.get(from);
    if (prior && prior.events.length !== 1) {
      event.level = 'attention';
      event.caution = '前版原话位置不唯一，请核对更正或撤回指向。';
      event.sourceIds = unique([...prior.events.map(e=>e.atId),event.atId]);
      setState(prior,'uncertain',event.atId);
      choices.delete(from!);
      return;
    }
    if (!prior || from === undefined || (phrase.kind === 'changed' && from === value)
      || (phrase.targetsChange && prior.from === undefined)
      || (phrase.kind === 'withdrawn' && phrase.from !== undefined && key(phrase.from) !== prior.from)) {
      event.level = 'attention';
      if (phrase.kind === 'changed' && choices.size && !prior) {
        event.caution = '更正中的前值与原话不符，请核对。';
        for (const v of choices.values()) setState(v,'uncertain',event.atId);
      }
      return;
    }
    compareWith(event, prior.events.at(-1)!);
    choices.delete(from);
    setState(prior, phrase.kind === 'withdrawn' ? 'withdrawn' : 'superseded', event.atId);
    if (phrase.kind === 'withdrawn') event.state = 'withdrawn';
  }
  if (phrase.kind !== 'withdrawn') {
    const version = choices.get(value) ?? { events: [], from };
    if (choices.size && !choices.has(value) && phrase.kind === 'decided') {
      compareWith(event, choices.values().next().value!.events.at(-1)!);
    }
    version.events.push(event);
    choices.set(value, version);
    event.state = choices.size === 1 ? 'current' : 'uncertain';
    event.level = choices.size === 1 ? 'info' : 'attention';
  }
  // Only a transition into or out of conflict changes existing alternatives.
  if (beforeCount === 1 && choices.size > 1) {
    setState(choices.values().next().value!, 'uncertain');
  } else if (beforeCount > 1 && choices.size === 1) {
    setState(choices.values().next().value!, 'current');
  }
}

export type StructuredBriefCategory = 'disagreement' | 'pending' | 'revisit' | 'recap';

export interface StructuredBriefItem {
  finding: Finding;
  category: StructuredBriefCategory;
  rawSubject: string;
}

function prepareStructured(
  ledger: Map<string, Alternatives>,
  timeline: DecisionEvent[],
  open: OpenQuestion[],
): StructuredBriefItem[] {
  const review: StructuredBriefItem[] = [];
  const recap: StructuredBriefItem[] = [];
  for (const choices of ledger.values()) {
    const versions = [...choices.values()].map((v) => v.events.at(-1)!);
    const last = versions.at(-1);
    if (!last) continue;
    if (versions.length > 1) {
      review.push({
        category: 'disagreement',
        rawSubject: last.title,
        finding: {
          title: '核对不同说法 · ' + last.title,
          detail: '请对照原话，确认本次以哪一条为准。',
          before: versions[0].detail, after: last.detail,
          sourceIds: unique(versions.map((v) => v.atId)), level: 'attention',
        },
      });
    } else if (last.state === 'current') {
      recap.push({
        category: 'recap',
        rawSubject: last.title,
        finding: { ...last, title: '复核上次结论 · ' + last.title },
      });
    }
  }
  const check: StructuredBriefItem[] = [];
  const agenda: StructuredBriefItem[] = open.filter(item => !item.questionOnly).map(item => ({
    category: 'pending',
    rawSubject: item.title,
    finding: { ...item, title: '带到会上确认 · ' + item.title },
  }));
  for (const event of timeline) {
    if (event.kind !== 'withdrawn' && event.kind !== 'changed') continue;
    if (event.state === 'uncertain' && !event.before) {
      check.push({
        category: 'revisit',
        rawSubject: event.title,
        finding: { ...event, title: '找出对应的原决定 · ' + event.title },
      });
    } else if (event.kind === 'withdrawn' && event.state === 'withdrawn' && !ledger.get(key(event.title))?.size) {
      check.push({
        category: 'revisit',
        rawSubject: event.title,
        finding: { ...event, title: '确认撤回后的安排 · ' + event.title },
      });
    }
  }
  const seen = new Set<string>();
  return [...review.reverse(), ...agenda, ...check.reverse(), ...recap.reverse()].filter(item => {
    const id = key(item.finding.title + '/' + item.finding.detail);
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  }).slice(0, 6);
}

function prepare(ledger: Map<string, Alternatives>, timeline: DecisionEvent[], open: OpenQuestion[]): Finding[] {
  return prepareStructured(ledger, timeline, open).map(item => item.finding);
}

function detached(text: string) {
  const part = text.normalize('NFKC').replace(/^[。!！;；\s]+/, '').split(/[。!?;\r\n]/,1)[0].replace(/\s+/g,'');
  const fragment = part.replace(/^(?:但是?|不过|另外|其实|补充一下|更正一下|我),?/, '');
  if (/^(?:适用|针对|面向|仅面向|只是还需|还需(?:要)?审批)/.test(fragment)
    || /^.{1,24}(?:除外|专享|例外|适用)$/.test(fragment)
    || /^(?:审批|申请|审核|方案)(?:没有|没|尚未|未)(?:通过|获批|批准)$/.test(fragment)
    || /^(?:刚才|刚刚|之前)?(?:我)?(?:回答|答复|说|答)错了?$/.test(fragment)
    || /^(?:该|这个|这条|那个|那条|上述|以上|上面的|刚才的|这项)?(?:决定|结论|回答|答复|方案)(?:已|被)?(?:作废|撤回|撤销|失效|未通过|未生效|不生效|不执行|待确认)$/.test(fragment)
    || /^(?:撤回|撤销|取消|收回|废止|废除)(?:该|这个|这条|那个|那条|上述|以上|上面的|刚才的|这项)?(?:答复|回答|结论|决定)$/.test(fragment)) return true;
  return /^(?:仅|只(?:限|对|面向|适用)|限于|限在|除了|除外|不适用|不包括|不含|前提是|另需)/.test(fragment)
    || /^(?:刚才|刚刚|前面)?(?:我)?(?:说错|口误)/.test(fragment)
    || /^(?:这个|那个|这项|上述|此|该|刚才的|之前的|刚刚的)?(?:决定|方案)?(?:已|被)?(?:撤回|撤销|取消|收回|作废|废止|废除)(?:那个|这个|那条|这条|刚才的|前面的)?(?:决定|方案|说法)?了?$/.test(fragment)
    || /^(?:对吧|是吧|对不对|对吗)$/.test(fragment);
}

/** Rebuild from this call's selected speech only. Keep no derived history. */
function traceDecisionsInternal(speeches: readonly Speech[], topic: string): {
  report: DecisionReport;
  briefItems: StructuredBriefItem[];
} {
  const timeline: DecisionEvent[] = [];
  const turns: Turn[] = [];
  const resolutions = new Map<string, DecisionEvent[]>();
  const positions = new Map<string, Position>();
  const counts = new Map<string, number>();
  const ledger = new Map<string, Alternatives>();
  const ordered = speeches.filter(s=>s.text.trim()).map(speech => ({
    speech, time: Date.parse(speech.startedAt) + speech.startMs, phrases: [...decisionPhrases(speech.text, '', true)],
  })).sort((a,b) => a.time - b.time || (a.speech.id < b.speech.id ? -1 : 1));
  const simultaneous = new Map<string, Set<string>>();
  const qualifications = new Map<string, Speech>();
  // The next turn is a time group in the same meeting. ID order within
  // either group cannot make a later correction disappear.
  const nextGroup = new Map<string, string>();
  const previousGroup = new Map<string, string>();
  for (const { speech, time, phrases } of ordered) {
    const group = time + '/' + speech.meetingId;
    if (detached(speech.text)) qualifications.set(group, speech);
    const prior = previousGroup.get(speech.meetingId);
    if (prior && prior !== group) nextGroup.set(prior, group);
    previousGroup.set(speech.meetingId, group);
    for (const p of phrases) {
      if (!('assertion' in p)) continue;
      const id = time + '/' + key(p.subject);
      const group = simultaneous.get(id) ?? new Set<string>();
      group.add(speech.id);
      simultaneous.set(id, group);
    }
  }
  for (const { speech, time, phrases } of ordered) {
    const sequence = (counts.get(speech.meetingId) ?? 0) + 1;
    counts.set(speech.meetingId, sequence);
    positions.set(speech.id, { time, meetingId: speech.meetingId, sequence });
    for (const phrase of phrases) {
      if (phrase.kind === 'pending' && isConversationCheck(phrase)) continue;
      const inspectTail = phrase.kind !== 'pending' && phrase.kind !== 'proposed';
      const tail = inspectTail ? speech.text.slice(phrase.offset + phrase.quote.length) : '';
      const group = time + '/' + speech.meetingId;
      const tied = qualifications.get(group);
      const after = tied && tied.id !== speech.id ? tied : qualifications.get(nextGroup.get(group) ?? '');
      const continuation = !inspectTail ? undefined : /[^。！？!?；;\s]/.test(tail) ? (detached(tail) ? speech : undefined)
        : after;
      if (phrase.kind === 'reply') {
        if (!continuation) turns.push({
          type: 'possible', keys: ['answer/' + key(phrase.subject)],
          event: { detail: phrase.quote, atId: speech.id, offset: phrase.offset },
        });
        continue;
      }
      const event: DecisionEvent = {
        title: phrase.subject, detail: phrase.quote, kind: phrase.kind, state: 'uncertain',
        level: 'review', offset: phrase.offset, atId: speech.id, sourceIds: [speech.id],
        ...(phrase.scope ? { scope: phrase.scope } : {}),
      };
      const compound = phrase.kind === 'withdrawn' && !!phrase.scope && /改为|变更|更正|调整|改成/.test(phrase.scope);
      const subject = key(compound ? phrase.subject.slice(0,-phrase.scope.length-2) : phrase.subject);
      if (phrase.kind === 'pending') {
        if (!phrase.explicit) event.questionOnly = true;
        turns.push({ type: 'ask', phrase, event, keys: answerKeys(phrase) });
      } else if (phrase.kind === 'resolved') {
        const id = subjectOf(phrase.subject);
        if (!resolutions.has(id)) resolutions.set(id, []);
        resolutions.get(id)!.push(event);
        if (!continuation) turns.push({ type: 'strict', event, keys: ['resolved/' + id] });
      } else if (phrase.kind !== 'proposed') {
        // Explicit resolutions have no decision version in the ledger.
        // Invalidate them separately if the exact resolution is withdrawn.
        if (phrase.kind === 'withdrawn') {
          const id = subjectOf(phrase.subject.replace(/(?:已经|现已|已)(?:解决|关闭|澄清|确认|明确|处理完毕)了?$/, ''));
          for (const previous of resolutions.get(id) ?? []) {
            previous.caution = '后续撤回可能影响解决声明，请核对原话。';
            previous.sourceIds = unique([previous.atId, event.atId]);
          }
          resolutions.delete(id);
        }
        const choices = ledger.get(subject) ?? new Map<string, Version>();
        const peers = simultaneous.get(time + '/' + key(phrase.subject))!;
        if (compound || peers.size > 1 || continuation) {
          event.caution = peers.size > 1 ? '同刻发言无法判定先后。' : '后续可能有限定或更正，请分别核对原话。';
          event.level = 'attention';
          event.sourceIds = unique([speech.id, ...peers, ...(continuation ? [continuation.id] : [])]);
          for (const v of choices.values()) {
            setState(v,'uncertain');
            for (const prior of v.events) {
              prior.caution = event.caution;
              prior.sourceIds = unique([...prior.sourceIds,...event.sourceIds]);
            }
          }
          ledger.delete(subject);
          timeline.push(event);
          continue;
        }
        applyConclusion(choices, phrase, event);
        ledger.delete(subject);
        ledger.set(subject, choices); // most recently discussed topics first in the brief
        if (phrase.kind !== 'withdrawn') {
          const keys = ['answer/' + key(phrase.assertion)];
          if (phrase.value) keys.push('choice/' + subject);
          turns.push({ type: 'strict', event, keys });
        }
      }
      timeline.push(event);
    }
  }
  const questions = questionTracker(turns, positions);
  // Only project after the last state transition. Keep the exact object's
  // evidence chain, even when a later value no longer contains the keyword.
  const subjects = new Set(timeline.filter(e => mentions(e.detail,topic) || mentions(e.before ?? '',topic)).map(e=>key(e.title)));
  const visible = timeline.filter(e => subjects.has(key(e.title)));
  const active = new Map([...ledger].filter(([id])=>subjects.has(id)));
  const shown = (item: Finding) => subjects.has(key(item.title));
  const open = questions.open.filter(shown);
  const briefItems = prepareStructured(active, visible, open);
  return {
    report: {
      timeline: visible, open, resolved: questions.resolved.filter(shown), possible: questions.possible.filter(shown),
      brief: briefItems.map(item => item.finding),
    },
    briefItems,
  };
}

/** Rebuild from this call's selected speech only. Keep no derived history. */
export function traceDecisions(speeches: readonly Speech[], topic: string): DecisionReport {
  return traceDecisionsInternal(speeches, topic).report;
}

/** Wave 28 internal adapter entry preserving structural brief categories without changing `traceDecisions`. */
export function traceDecisionsStructured(speeches: readonly Speech[], topic: string): {
  report: DecisionReport;
  briefItems: StructuredBriefItem[];
} {
  return traceDecisionsInternal(speeches, topic);
}

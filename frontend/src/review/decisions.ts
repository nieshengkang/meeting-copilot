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
  brief: Finding[];
}

type OpenQuestion = Finding & { questionOnly?: true };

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
  if (phrase.question !== 'question') return false;
  const quote = key(phrase.quote);
  // The question parser treats a trailing 么 as a cue, even in 那么，….
  if (!quote.endsWith('?') && /^(?:那么|这么|要么|多么)(?:（|$)/.test(phrase.subject)) return true;
  // Only ignore complete standalone turns. A named feature, role or other
  // condition makes this a potentially substantive question.
  const check = quote.replace(/^[喂嗯啊哦,]*(?:(?:大家|各位|您|你们?),?)?/, '');
  return /^(?:然后呢|还有呢|(?:能听[到见]|听得[到见])(?:我(?:说话|的声音)?)?[吗么]|(?:能看[到见]|看得[到见])我(?:共享)?的屏幕[吗么])\??$/.test(check);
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

function questionTracker() {
  const open = new Map<string, { events: DecisionEvent[]; answers: string[] }>();
  const matches = new Map<string, Set<string>>();
  const resolved: DecisionEvent[] = [];
  function ask(phrase: Pending, event: DecisionEvent) {
    const id = phrase.question + '/' + subjectOf(phrase.subject);
    const thread = open.get(id) ?? { events: [], answers: answerKeys(phrase) };
    thread.events.push(event);
    open.set(id, thread);
    for (const answer of thread.answers) {
      if (!matches.has(answer)) matches.set(answer, new Set());
      matches.get(answer)!.add(id);
    }
  }

  function close(answer: DecisionEvent, keys: string[]): DecisionEvent | undefined {
    const possible = unique(keys.flatMap((k) => [...(matches.get(k) ?? [])]));
    if (possible.length !== 1) return;
    const id = possible[0];
    const thread = open.get(id)!;
    open.delete(id);
    for (const k of thread.answers) matches.get(k)?.delete(id);
    const first = thread.events[0];
    for (const question of thread.events) question.state = 'closed';
    const resolution: DecisionEvent = {
      ...answer, kind: 'resolved', state: 'closed', level: 'info',
      title: first.title, before: first.detail, after: answer.detail,
      sourceIds: unique([...thread.events.map((e) => e.atId), ...answer.sourceIds]),
    };
    resolved.push(resolution);
    return resolution;
  }

  function remaining() {
    // Preserve the first question's position in the full list. The agenda
    // uses the last occurrence, even for multiple questions in one utterance.
    const latest = new Map<DecisionEvent, OpenQuestion>();
    for (const { events } of open.values()) {
      const last = events.at(-1)!;
      // A bare question is a clue, not evidence that the matter was left open.
      // Keep the explicit wording when a later speaker merely repeats it.
      const explicit = events.find(event => !event.questionOnly);
      latest.set(last, {
        title: events[0].title, detail: (explicit ?? last).detail, level: 'review',
        ...(!explicit && { questionOnly: true }),
        sourceIds: unique(events.map((e) => e.atId)),
      });
    }
    return latest;
  }
  return { ask, close, resolved, remaining };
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

function prepare(ledger: Map<string, Alternatives>, timeline: DecisionEvent[], latest: ReadonlyMap<DecisionEvent, OpenQuestion>): Finding[] {
  const review: Finding[] = [];
  const recap: Finding[] = [];
  for (const choices of ledger.values()) {
    const versions = [...choices.values()].map((v) => v.events.at(-1)!);
    const last = versions.at(-1);
    if (!last) continue;
    if (versions.length > 1) {
      review.push({
        title: '核对不同说法 · ' + last.title,
        detail: '请对照原话，确认本次以哪一条为准。',
        before: versions[0].detail, after: last.detail,
        sourceIds: unique(versions.map((v) => v.atId)), level: 'attention',
      });
    } else if (last.state === 'current') {
      recap.push({ ...last, title: '复核上次结论 · ' + last.title });
    }
  }
  const check: Finding[] = [];
  const agenda: Finding[] = [];
  const unanswered: Finding[] = [];
  for (const event of timeline) {
    const item = latest.get(event);
    // Keep isolated syllables in the timeline without spending an agenda slot.
    if (item && [...item.detail.replace(/[\p{P}\s]/gu, '')].length > 1) {
      if (item.questionOnly) unanswered.push({ ...item, title: '核对是否已有答复 · ' + item.title });
      else agenda.push({ ...item, title: '带到会上确认 · ' + item.title });
    }
    if (event.kind !== 'withdrawn' && event.kind !== 'changed') continue;
    if (event.state === 'uncertain' && !event.before) {
      check.push({ ...event, title: '找出对应的原决定 · ' + event.title });
    } else if (event.kind === 'withdrawn' && event.state === 'withdrawn' && !ledger.get(key(event.title))?.size) {
      check.push({ ...event, title: '确认撤回后的安排 · ' + event.title });
    }
  }
  return [...review.reverse(), ...agenda.reverse(), ...check.reverse(), ...unanswered.reverse(), ...recap.reverse()].slice(0, 6);
}

function detached(text: string) {
  const part = text.normalize('NFKC').replace(/^[。!！;；\s]+/, '').split(/[。!?;\r\n]/,1)[0].replace(/\s+/g,'');
  const fragment = part.replace(/^(?:但是?|不过|另外|其实|补充一下|更正一下|我),?/, '');
  if (/^(?:适用于|撤回上述决定|仅面向|撤回刚才的决定)/.test(fragment)) return true;
  return /^(?:仅|只(?:限|对|面向|适用)|限于|限在|除了|除外|不适用|不包括|不含|前提是|另需)/.test(fragment)
    || /^(?:刚才|刚刚|前面)?(?:我)?(?:说错|口误)/.test(fragment)
    || /^(?:这个|那个|这项|上述|此|该|刚才的|之前的|刚刚的)?(?:决定|方案)?(?:已|被)?(?:撤回|撤销|取消|收回|作废|废止|废除)(?:那个|这个|那条|这条|刚才的|前面的)?(?:决定|方案|说法)?了?$/.test(fragment)
    || /^(?:对吧|是吧|对不对|对吗)$/.test(fragment);
}

/** Rebuild from this call's selected speech only. Keep no derived history. */
export function traceDecisions(speeches: readonly Speech[], topic: string): DecisionReport {
  const timeline: DecisionEvent[] = [];
  const questions = questionTracker();
  const ledger = new Map<string, Alternatives>();
  const ordered = speeches.filter(s=>s.text.trim()).map(speech => ({
    speech, time: Date.parse(speech.startedAt) + speech.startMs, phrases: [...decisionPhrases(speech.text,'')],
  })).sort((a,b) => a.time - b.time || (a.speech.id < b.speech.id ? -1 : 1));
  const simultaneous = new Map<string, Set<string>>();
  const qualifications = new Map<string, Speech>();
  const next = new Map<string, Speech>();
  const following = new Map<string, Speech>();
  for (let i = ordered.length - 1; i >= 0; --i) {
    const { speech, time, phrases } = ordered[i];
    if (detached(speech.text)) qualifications.set(time + '/' + speech.meetingId,speech);
    const after = following.get(speech.meetingId);
    if (after) next.set(speech.id,after);
    following.set(speech.meetingId,speech);
    for (const p of phrases) {
      if (!('assertion' in p)) continue;
      const id = time + '/' + key(p.subject);
      const group = simultaneous.get(id) ?? new Set<string>();
      group.add(speech.id);
      simultaneous.set(id, group);
    }
  }
  for (const { speech, time, phrases } of ordered) {
    for (const phrase of phrases) {
      if (phrase.kind === 'pending' && isConversationCheck(phrase)) continue;
      const event: DecisionEvent = {
        title: phrase.subject, detail: phrase.quote, kind: phrase.kind, state: 'uncertain',
        level: 'review', offset: phrase.offset, atId: speech.id, sourceIds: [speech.id],
        ...(phrase.scope ? { scope: phrase.scope } : {}),
      };
      const compound = phrase.kind === 'withdrawn' && !!phrase.scope && /改为|变更|更正|调整|改成/.test(phrase.scope);
      const subject = key(compound ? phrase.subject.slice(0,-phrase.scope.length-2) : phrase.subject);
      if (phrase.kind === 'pending') {
        if (!phrase.explicit) event.questionOnly = true;
        questions.ask(phrase, event);
      } else if (phrase.kind === 'resolved') {
        timeline.push(questions.close(event, ['resolved/' + subjectOf(phrase.subject)]) ?? event);
        continue;
      } else if (phrase.kind !== 'proposed') {
        const choices = ledger.get(subject) ?? new Map<string, Version>();
        const peers = simultaneous.get(time + '/' + key(phrase.subject))!;
        const tail = speech.text.slice(phrase.offset + phrase.quote.length);
        const tied = qualifications.get(time + '/' + speech.meetingId);
        const after = tied && tied.id !== speech.id ? tied : next.get(speech.id);
        const continuation = /[^。！？!?；;\s]/.test(tail) ? (detached(tail) ? speech : undefined)
          : after && detached(after.text) ? after : undefined;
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
        if (event.state === 'current') {
          // The answer stays in the questions report. Keep the live rule
          // object here so later revisions and conflicts reach all consumers.
          questions.close(event, ['choice/' + subject, 'answer/' + key(phrase.assertion)]);
        }
      }
      timeline.push(event);
    }
  }
  const latest = questions.remaining();
  // Only project after the last state transition. Keep the exact object's
  // evidence chain, even when a later value no longer contains the keyword.
  const subjects = new Set(timeline.filter(e => mentions(e.detail,topic) || mentions(e.before ?? '',topic)).map(e=>key(e.title)));
  const visible = timeline.filter(e => subjects.has(key(e.title)));
  const active = new Map([...ledger].filter(([id])=>subjects.has(id)));
  return { timeline:visible, open: [...latest].filter(([e])=>subjects.has(key(e.title))).map(([,v])=>v),
    resolved: questions.resolved.filter(e=>subjects.has(key(e.title))), brief: prepare(active, visible, latest) };
}

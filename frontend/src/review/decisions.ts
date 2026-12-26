import { decisionPhrases, key } from './decisionPhrases';
import type { DecisionPhrase } from './decisionPhrases';
import type { Finding, Speech } from './model';

export interface DecisionEvent extends Finding {
  kind: 'proposed' | 'decided' | 'changed' | 'withdrawn' | 'pending' | 'resolved';
  state: 'current' | 'superseded' | 'withdrawn' | 'uncertain' | 'closed';
  atId: string;
  offset?: number;
  /** Speech that explicitly superseded or withdrew this decision. */
  endedBy?: string;
  /** Original qualification attached to this clause, retained in the comparison key. */
  scope?: string;
}

export interface DecisionReport {
  timeline: DecisionEvent[];
  open: Finding[];
  resolved: Finding[];
  brief: Finding[];
}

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

  function remaining(): Finding[] {
    return [...open.values()].map(({ events }) => ({
      title: events[0].title, detail: events.at(-1)!.detail, level: 'review',
      sourceIds: unique(events.map((e) => e.atId)),
    }));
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
    if (!prior || from === undefined || (phrase.kind === 'changed' && from === value)
      || (phrase.targetsChange && prior.from === undefined)
      || (phrase.kind === 'withdrawn' && phrase.from !== undefined && key(phrase.from) !== prior.from)) {
      event.level = 'attention';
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

function prepare(ledger: Map<string, Alternatives>, timeline: DecisionEvent[], open: Finding[]): Finding[] {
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
    } else {
      recap.push({ ...last, title: '复核上次结论 · ' + last.title });
    }
  }
  const check: Finding[] = [];
  for (const event of timeline) {
    if (event.kind !== 'withdrawn' && event.kind !== 'changed') continue;
    if (event.state === 'uncertain' && !event.before) {
      check.push({ ...event, title: '找出对应的原决定 · ' + event.title });
    } else if (event.kind === 'withdrawn' && event.state === 'withdrawn' && !ledger.get(key(event.title))?.size) {
      check.push({ ...event, title: '确认撤回后的安排 · ' + event.title });
    }
  }
  const agenda = open.map((item) => ({ ...item, title: '带到会上确认 · ' + item.title }));
  return [...review.reverse(), ...agenda.reverse(), ...check.reverse(), ...recap.reverse()].slice(0, 6);
}

/** Rebuild from this call's selected speech only. Keep no derived history. */
export function traceDecisions(speeches: readonly Speech[], topic: string): DecisionReport {
  const timeline: DecisionEvent[] = [];
  const questions = questionTracker();
  const ledger = new Map<string, Alternatives>();
  const ordered = speeches.map((speech) => ({
    speech, time: Date.parse(speech.startedAt) + speech.startMs,
  })).sort((a, b) => a.time - b.time);

  for (const { speech } of ordered) {
    for (const phrase of decisionPhrases(speech.text, topic)) {
      const event: DecisionEvent = {
        title: phrase.subject, detail: phrase.quote, kind: phrase.kind, state: 'uncertain',
        level: 'review', offset: phrase.offset, atId: speech.id, sourceIds: [speech.id],
        ...(phrase.scope ? { scope: phrase.scope } : {}),
      };
      const subject = key(phrase.subject);
      if (phrase.kind === 'pending') {
        questions.ask(phrase, event);
      } else if (phrase.kind === 'resolved') {
        timeline.push(questions.close(event, ['resolved/' + subjectOf(phrase.subject)]) ?? event);
        continue;
      } else if (phrase.kind !== 'proposed') {
        const choices = ledger.get(subject) ?? new Map<string, Version>();
        applyConclusion(choices, phrase, event);
        ledger.delete(subject);
        ledger.set(subject, choices); // most recently discussed topics first in the brief
        if (event.state === 'current') {
          const closure = questions.close(event, ['choice/' + subject, 'answer/' + key(phrase.assertion)]);
          // An answer to a yes/no question is one timeline entry. A concrete
          // choice or revision keeps its own lifecycle even when it closes a question.
          if (closure && event.kind === 'decided' && (!phrase.value || phrase.value === '是' || phrase.value === '否')) {
            timeline.push(closure);
            continue;
          }
        }
      }
      timeline.push(event);
    }
  }
  const open = questions.remaining();
  return { timeline, open, resolved: questions.resolved, brief: prepare(ledger, timeline, open) };
}

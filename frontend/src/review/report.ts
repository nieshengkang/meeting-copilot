import type { ReviewSnapshot } from './sources';
import { reviewRequirements } from './requirements';
import { traceDecisions } from './decisions';

export function analyze(snapshot: ReviewSnapshot) {
  const { scope, speeches, baseline } = snapshot;
  const current = speeches.filter(s => s.meetingId === scope.current.id);
  const decisions = traceDecisions(speeches, scope.topic);
  const review = reviewRequirements(current, baseline, scope.topic, decisions, !!scope.documents?.length);
  const documents = new Set(baseline.map(s=>s.id));
  const primarySources = new Set([...current, ...baseline].map(s => s.id));
  const spoken = new Set(speeches.map(s => s.id));
  // A review may never cite a past meeting as if it were a PRD or a new requirement.
  const valid = (keys: string[], sources: Set<string>) =>
    keys.length > 0 && keys.every(key => sources.has(key));
  if (![...review.changes, ...review.gaps, ...review.risks, ...review.impacts, ...review.cases]
    .every(item => valid(item.sourceIds, primarySources)) ||
    !review.changes.every(row=>!row.weak || (!row.before && row.weak.length <= 3 &&
      row.weak.every(hint=>!hint.before && valid(hint.sourceIds,documents)))) ||
    ![...decisions.timeline, ...decisions.open, ...decisions.possible, ...decisions.resolved, ...decisions.brief]
      .every(item => valid(item.sourceIds, spoken)) ||
    !decisions.timeline.every(item => item.sourceIds.includes(item.atId))) {
    throw new Error('Invalid review source');
  }
  const report = { review, decisions };
  if (JSON.stringify(review).length > 2_000_000) throw new RangeError('Review output exceeds budget');
  if (JSON.stringify(report).length > 3_000_000) throw new RangeError('Review output exceeds budget');
  return report;
}

export type Report = ReturnType<typeof analyze>;

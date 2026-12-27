/** Evidence identifiers reference one in-memory snapshot, never an array position. */
export interface Speech {
  id: string;
  meetingId: string;
  meetingTitle: string;
  startedAt: string;
  speaker: string;
  startMs: number;
  text: string;
}

export interface Baseline {
  chunkIndex?: number;
  id: string;
  docId: string;
  kbId: string;
  filename: string;
  version: string;
  heading: string;
  text: string;
}

export interface Finding {
  /** Document-only leads. Never part of the direct evidence list. */
  weak?: Finding[];
  title: string;
  detail: string;
  sourceIds: string[];
  level: 'attention' | 'review' | 'info';
  before?: string;
  after?: string;
}

export interface AcceptanceDraft {
  testable?: boolean;
  missing?: string[];
  title: string;
  given: string;
  when: string;
  then: string;
  sourceIds: string[];
  kind: 'positive' | 'boundary' | 'negative' | 'exception';
}

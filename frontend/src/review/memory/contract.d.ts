export type Action = 'confirm' | 'revise' | 'reconfirm' | 'withdraw' | 'revoke' | 'forget';
export type State = 'current' | 'stale' | 'withdrawn' | 'revoked' | 'superseded' | 'archived';
export type Labels = { object_label: string; metric: string; scope: string };
export type Source = { meeting_id: string; utterance_id: string; start_cp: number; end_cp: number };
export type Target = { decision_id: string; revision: number; state: Exclude<State, 'archived'>; epoch: string };
export type Row = {
  decision_id: string; revision: number; action: Action; state: State; labels: Labels;
  confirmed_at: string; state_at: string; state_seq: string;
};
export type Version = Row & { evidence: Source & { start_ms: number; valid: boolean; text: string | null } };
export type Selection = { meeting_ids: string[]; topic: string };
export type Session = { page_generation: string };
export type View = 'current' | 'history';
export type List = { selection: Selection; view: View } | Session & { next: true };
export type Page = Session & { epoch: string; items: Row[]; more: boolean };
export type Change = Session & {
  action: Action; source?: Source; target?: Target; labels?: Labels;
  offsets?: number[];
  // Untrusted snapshot fingerprint, checked against an independent main-process read.
  snapshot?: string;
};
export type Result = 'committed' | 'unknown' | 'cancelled';
export interface DecisionMemory {
  list(input: List): Promise<Page>;
  detail(input: Session & { decision_id: string }): Promise<Version[]>;
  requestChange(input: Change): Promise<Result>;
  cancel(input: Session): Promise<void>;
  checkResult(input: Session): Promise<Result>;
  openCleanup(): Promise<'closed' | 'refresh'>;
}

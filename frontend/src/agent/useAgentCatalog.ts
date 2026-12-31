import { useEffect, useState } from 'react';
import { eligibleDocument, eligibleMeeting, PAGE_SIZE, type MeetingChoice, type ReviewReader } from '../review/sources';
import type { KbDocumentSummary, KnowledgeBaseSummary } from '../types/contract';

type CatalogView = 'lineage' | 'audit' | 'validation' | 'handoff' | null;

// Only metadata is read here. Each flow independently rechecks its explicit
// selection and owns the lifetime of the bodies it reads.
export function useAgentCatalog(api: ReviewReader | undefined, view: CatalogView) {
  const [meetings, setMeetings] = useState<MeetingChoice[]>([]);
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBaseSummary[]>([]);
  const [documents, setDocuments] = useState<KbDocumentSummary[]>([]);
  const [kbId, setKbId] = useState('');
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [docError, setDocError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  // Drop the previous picker's selection before issuing any request for a new view.
  const [owner, setOwner] = useState({ api, view });
  if (owner.api !== api || owner.view !== view) {
    setOwner({ api, view });
    setOffset(0);
    setDocuments([]);
    setDocError(false);
    setLoading(false);
    setMeetings([]);
    setKnowledgeBases([]);
    setMore(false);
    setError(false);
    setKbId('');
  }

  useEffect(() => {
    if (!api || !view) return;
    const ac = new AbortController();
    const { signal } = ac;
    setLoading(true);
    setError(false);
    void Promise.all([
      api.listMeetings({ limit: PAGE_SIZE, offset }, signal),
      view !== 'lineage' && !offset ? api.listKnowledgeBases(signal) : undefined,
    ]).then(([page, kbs]) => {
      if (signal.aborted) return;
      if (kbs) {
        setKnowledgeBases(kbs.items.filter(k => k.enabled && (k as { is_mock?: boolean }).is_mock !== true));
      }
      const rows = page.items
        .filter(m => view === 'lineage' || (eligibleMeeting(m) && (m as { is_mock?: boolean }).is_mock !== true))
        .map(m => ({ ...m, offset }));
      setMeetings(prev => {
        if (!offset) return rows;
        const seen = new Set(prev.map(m => m.id));
        return [...prev, ...rows.filter(m => !seen.has(m.id))];
      });
      setMore(offset + PAGE_SIZE < page.total && page.items.length > 0);
    }).catch(() => {
      if (!signal.aborted) setError(true);
    }).finally(() => {
      if (!signal.aborted) setLoading(false);
    });
    return () => ac.abort();
  }, [api, view, offset, attempt]);

  useEffect(() => {
    setDocuments([]);
    setDocError(false);
    if (!api || !view || view === 'lineage' || !kbId || !knowledgeBases.some(k => k.id === kbId)) return;
    const ac = new AbortController();
    void api.listKbDocuments(kbId, ac.signal).then(rows => {
      if (!ac.signal.aborted) setDocuments(rows.filter(d => eligibleDocument(d, kbId)));
    }).catch(() => {
      if (!ac.signal.aborted) setDocError(true);
    });
    return () => ac.abort();
  }, [api, view, knowledgeBases, kbId, attempt]);

  return {
    meetings, knowledgeBases, documents, loading, more, error: error || docError,
    selectKb: setKbId,
    next: () => setOffset(offset + PAGE_SIZE),
    retry: () => setAttempt(n => n + 1),
  };
}

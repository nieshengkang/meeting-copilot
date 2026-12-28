/** Use a verbatim excerpt, never infer a topic from the retrieval candidates. */
export function MeetingTopic({ talk, raw }: { talk?: string; raw: string }) {
  const lead = talk?.trim().match(/^([^。！？：\n]{4,36})[：。！？](?=\S)/u)?.[1];
  const excerpt = lead && !/[*#_\[\]<>~`]/u.test(lead) ? lead : raw.trim().split(/[，。！？\n]/u)[0];
  if (!excerpt) return null;
  return <h3 className="ling-meeting-topic-title truncate font-bold text-ink-primary" title={excerpt}>{excerpt}</h3>;
}

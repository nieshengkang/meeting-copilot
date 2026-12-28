/** A small, local grammar for explicit cues. Never infer a subject from adjacent speech. */
export type DecisionPhrase =
  | { kind: 'pending'; subject: string; question: 'issue' | 'choice' | 'question'; explicit?: true }
  | { kind: 'reply'; subject: string }
  | { kind: 'resolved'; subject: string }
  | { kind: 'proposed'; subject: string }
  | { kind: 'decided' | 'changed' | 'withdrawn'; subject: string; value?: string; from?: string; assertion: string; targetsChange?: boolean };

export function key(text: string): string {
  return text.normalize('NFKC').trim().replace(/\s+/gu, ' ').replace(/(?<=[\p{Script=Han}]) | (?=[\p{Script=Han}])/gu, '').toLowerCase();
}

// Keep Latin identifiers intact, e.g. API vs OpenAPI, while allowing Chinese around them.
export function mentions(text: string, topic: string): boolean {
  if (!topic) return true;
  const str = key(text);
  // Split before key() removes whitespace between Han characters.
  return topic.normalize('NFKC').toLowerCase().split(/\s+/u).every((term) => !term || containsTerm(str, term));
}

function containsTerm(str: string, topic: string): boolean {
  for (let at = str.indexOf(topic); at >= 0; at = str.indexOf(topic, at + 1)) {
    const left = /[a-z0-9_]$/.test(str[at - 1] ?? '') && /^[a-z0-9_]/.test(topic);
    const right = /[a-z0-9_]/.test(str[at + topic.length] ?? '') && /[a-z0-9_]$/.test(topic);
    if (!left && !right) return true;
  }
  return false;
}

const tentative = /如果|要是|万一|除非|一旦|的话|若是|^若|“|「|"/;
const illustrative = /假如|假设|可能|也许|或许|比如|例如|举(?:一?个)?例|仅供参考|听说|据说|转述|有人说/;
const proposal = /建议|提议|提案|考虑|拟定|拟将|打算|不妨|暂定|计划将|计划把|准备|希望|倾向|还在讨论|方案之一/;
const question = /(?:对吧|是吧|好吧|行吧)(?=[，,]|$)|[?？]|是否|为何|为什么|能否|要不要|是不是|可不可以|能不能|会不会|谁来|何时|什么时候|怎么[办做样看]|如何|行不行|对不对|好不好|[吗呢么](?=[，,]|$)|(?:多少(?:元|人|次|天|个|小时|分钟|秒|条|笔|件|页|%)?|几(?:次|天|点|号|人|个|小时|分钟|秒|条|笔|件|页))[啊呀呢吧哈]?(?=[，,]|$)/;
const objection = /尚未|还没|未能|没有人|未经|并非|并不|并没有|不同意|不赞成|不代表|否认|反对|禁止|不能|不要|不允许|没打算|不应该|请勿/;
const negated = /(?:未|没|不|别|不用|没有|不是|不再|不应|无法|无需|不必)(?:做出|作出|做|再|去|把|将)?(?:决定|确认|确定|拍板|敲定|撤|取消|作废|改|调整|变更|解决|关闭)/;
const rejected = /(?:未|没(?:有)?|不|无法)(?:能|予以|予|经)?(?:获(?:得)?|得到|被)?(?:领导|主管|负责人|老板|上级|正式)?(?:批准|核准|批复|批(?!量)|获准|审批|通过|同意|认可|采纳|生效|放行|签字|达成(?:共识|一致))|否决|驳回|审批被?退回|无效|失效|不作数|不算数|口误|说错了?|不赞成|反对/;
const deferred = /暂缓|搁置|(?:暂时?|先|目前)?不(?:执行|实施|采纳|生效|落实)|再议|待议|审批中|(?:还|仍|正在)在?(?:审批|审核)|(?:审批|审核)没(?:有)?过|(?:待|尚需|还需|仍需|等)(?:要|经过|领导)?(?:审批|审核|批准|核准|获批|评审|表决|签字|拍板)|(?:^|,)需要(?:经过|领导)?(?:审批|审核|批准|评审|表决|签字|拍板)/;
const undecided = /尚待|待定|待讨论|待确认|请确认|想确认|还在商量|待评估|再看看|不确定|(?:未|没(?:有)?)(?:确认|确定|决定|定(?!义)|拍板|敲定|结论)/;
const revocation = /撤回|撤销|取消|收回|废止|废除|作废/;
const cancelledClause = /(?:^|,)(?:该决定|这项决定|该方案|这项提议)?(?:已|已经|现已|正式|被|刚刚|刚才){0,3}(?:撤回|撤销|取消|收回|废止|废除|作废)了?(?:,|$)/;
const approval = /^(?:该决定|该方案|这项提议|本次变更)?(?:已经|现已|已|正式)?(?:获(?:得)?(?:领导|主管|负责人|上级)?(?:批(?:准|复)?|核准)|核准|通过审批|审批(?:已)?通过|达成共识)了?$/;
const qualification = /^(?:仅|只|限于|限在|针对|面向|适用|不适用|不含|不包括|不包含|排除|除去|除非|除了|除外|对.+(?:有效|开放|生效|适用))|(?:除外|例外|以内|期间|时|情况下|范围内|生效|起)$/;
const inlineScope = /(?:[（(]([^()（）]+)[）)]|((?:仅限|只限|仅适用|只适用|仅对|只对|仅面向|只面向|限于|适用于).+))[？?]?$/;
const measuredValue = /^(?:[+-]?\d+(?:,\d{3})*(?:\.\d+)?|[零一二两三四五六七八九十百千万]+)\s*(?:(?:个)?(?:工作日|自然日|小时|分钟|毫秒|天|秒|周|年|月)|日|万元|元|%|折|次|条|份|张|件|笔|人|个|页|字|kb|mb|gb|ms|s)/i;

// Keep aligned with verification_only() in decision_memory/evidence.py. An
// elliptical request asks for a missing value. Do not consume 下 in 下周、下单
// or a concrete assignment. A workflow starting with 确认 is not by itself
// a decision marker; an explicit leading 决定 still governs the workflow.
function verificationOnly(context: string): boolean {
  return /(?:确认|确定)一下/.test(context)
    || /(?:确认|确定)下(?!周|月|年|季|午|旬|半年|星期|礼拜|次|一|个|单|载|架|线|限|游|拉|调)(?:[^,。;!?]{0,32}(?:时间|日期|期限|时限|周期|范围|条件|规则|额度|金额|上限|下限|要求|方案|流程|状态|数量|次数|价格|费用|参数|配置|版本|负责人|进度))?[吧哈呀啊]?(?=,|$)/.test(context)
    || /^[嗯呃哦啊,]*(?:我们|大家|团队|项目组)?确认(?:订单|收货|支付|付款|到账|退款|发货|签收|提交)?(?:成功|完成)?(?:之|以)?后,?(?:再|才|就|自动|立即|系统|发|通知|推送|生成|执行|触发|处理|更新|创建|提交|扣款|退款|结算|跳转)/.test(context);
}

/** Inspect the entire sentence first. A trailing qualification must survive topic filtering.
 * An approval failure in an explicit business condition is not a verdict on the requirement.
 * Direct, targeted withdrawals are handled separately to preserve their exact prior evidence. */
export function sentenceStatus(sentence: string) {
  const context = sentence.normalize('NFKC').replace(/\s+/g, '').replace(/[。.!;,]+$/, '');
  const verdict = context.replace(/(?:审批|审核|校验|验证|支付|申请|订单|凭证|状态)(?:尚|仍)?(?:没过|未通过|未获批|未核准|不通过|已驳回|无效|失效|待审批|审批中)(?=时|后|前|则|的|状态)/g, '');
  // A restriction on a business operation (e.g. 禁止导出) is itself a rule.
  // An objection or hypothetical about changing a rule blocks that change.
  const checked = (marker.test(context) || withdrawal.test(context)) && !change.test(context)
    ? verdict.replace(/不允许(?=退款|退货|导出|下载|上传|转出|转入|撤单|修改|提交|支付|删除)/g, '') : verdict;
  const disputed = (change.test(context) || marker.test(context) || revocation.test(context))
    && (objection.test(checked) || tentative.test(verdict));
  const blocked = disputed || illustrative.test(context) || rejected.test(verdict)
    || deferred.test(verdict) || cancelledClause.test(context);
  const guarded = question.test(context) || negated.test(context) || proposal.test(context) || undecided.test(context)
    || verificationOnly(context);
  const clauses = context.split(',');
  const approved = !blocked && !guarded && !objection.test(context) && !tentative.test(context)
    && clauses.some((clause) => approval.test(clause) || approval.test(clause.split(change).at(-1)!.replace(measuredValue, '')))
    && !clauses.some((clause) => qualification.test(clause) || inlineScope.test(clause));
  return { context, blocked, guarded, approved, disputedRule: objection.test(checked) };
}
const marker = /^(?:(?:我们|大家|会议|团队|项目组|本次会议|本次|现在|今天|这次|本次评审|经讨论|经过讨论)\s*)?(?:(?:最终|一致|正式|已经|已|明确)\s*){0,3}(?:决定了?|决议|拍板|确定|确认|结论|敲定|定案|定稿|达成一致|定了)[：:,，\s]*/;
const change = /更改为|调整为|变更为|修改为|改为|改成|改用|改到|调整到|修订为|变为|更新为|缩短至|延长至/;
const withdrawal = /^(?:(?:我们|我|现在|正式|已经|已|刚刚|刚才)\s*){0,3}(?:撤回|撤销|取消|收回|废止|废除|作废)了?[：:,，\s]*(.+)$|^(.+?)(?:已经|已|正式)?被?(?:撤回|撤销|取消|作废|废止|废除|收回)了?$/;
const assignment = /^(.+?)(?:确定为|决定为|约定为|设定为|设置为|统一为|定为|设为|定在|选用|采用|使用|就用|就按|为|是|[：:])\s*(.+)$/;
const generic = /^(?:这|那|原|原来|之前|上次|刚才|刚刚|上一个|前面|以上|上述|之前的|其|它|该|此)?(?:个|项|条|份|次)?的?(?:决定|决议|问题|提案|方案|结论|事项|内容|意见|事|需求|说法|安排|事情|点|项|了)?$/;
const polarPredicate = /^(.+?)(不?)(包含|包括|允许|支持|展示|显示|计入|接入)(.+)$/;

// Ignore isolated non-interrogative cues only during question discovery.
// The unmodified sentence still guards every decision and remains the quote.
function asks(text: string) {
  const probe = text.trim()
    .replace(/([好这那近前后上下一二两三四五六七八九十百千万\d])\s*几/g, '$1若干')
    .replace(/(?:那个|这个)什么$/, '')
    .replace(/^(我(?:们)?(?:还|正)在[\p{Script=Han}]{1,4})呢$/u, '$1')
    .replace(/^那(?:行|好)吧$/, '');
  return question.test(probe);
}

function questionSubject(text: string) {
  const body = text.replace(/[吗么]$/, '');
  const match = polarPredicate.exec(body);
  if (!match) return text;
  if (body.includes('是否')) return body;
  return match[1] + '是否' + match[2] + match[3] + match[4];
}

function clean(text: string): string {
  return text.trim().replace(/^[：:，,\s]+|[：:，,\s]+$/g, '');
}

function pending(text: string): DecisionPhrase | undefined {
  const first = /^(待确认|待定|待解决|待讨论|待明确|遗留问题|未决问题|开放问题|待办问题|待澄清|需要确认|有待确认|还需确认)[：:,，\s]*(.+)/.exec(text);
  const last = /^(.+?)(?:还|仍然|仍|暂时|暂|目前|尚|还需要|仍需)?(待确认|待定|待解决|待讨论|待明确|待澄清|有待确认|需要确认|下次再定|没有解决|没解决|未解决|没定|未定|未明确|未确认|未决定|没决定|没有决定|没确定|未确定|没有确定|没结论|没有结论)(?:下来|好|了)?$/.exec(text);
  const cue = first?.[1] ?? last?.[2];
  const subject = clean(first?.[2] ?? last?.[1] ?? text);
  if (asks(subject) || (!cue && asks(text))) {
    return { kind: 'pending', subject: questionSubject(subject), question: 'question', ...(cue && { explicit: true }) };
  }
  if (!cue) return;
  return { kind: 'pending', subject, explicit: true, question: /解决|问题|讨论|澄清/.test(cue) ? 'issue' : 'choice' };
}

function parse(quote: string, guarded: boolean): DecisionPhrase | undefined {
  const text = quote.replace(/[？?]+$/, '').trim();
  const ask = pending(text);
  if (ask || asks(quote)) {
    return ask ?? { kind: 'pending', subject: questionSubject(text), question: 'question' };
  }
  if (proposal.test(text)) return { kind: 'proposed', subject: text };
  if (guarded) return;

  const decision = marker.test(text);
  const body = text.replace(marker, '').trim();
  const revoke = withdrawal.exec(body);
  const resolved = /^(?:已解决|已关闭|已澄清|已确认)[：:,，\s]+(.+)$|^(.+?)(?:已经|现已|已)(?:解决|关闭|澄清|确认|明确|处理完毕)了?$|^(.+?)(?:解决了|澄清了)$/.exec(body);
  if (!revoke && resolved) return { kind: 'resolved', subject: clean(resolved[1] ?? resolved[2] ?? resolved[3]) };

  const target = revoke
    ? clean(revoke[1] ?? revoke[2]).replace(/^(?:上次|之前|原来|刚才|刚刚)?(?:关于|的)?/, '').replace(/的(?:决定|决议|结论)$/, '')
    : body;
  const claim = target.replace(marker, '').replace(/^(?:将|把)/, '').trim();
  const revised = change.exec(claim);
  if (revised) {
    const head = claim.slice(0, revised.index).replace(/(?:已|已经|正式|统一|现在|最终)$/, '').trim();
    const old = /^(.+?)(?:从|由)(.+)$/.exec(head);
    const value = claim.slice(revised.index + revised[0].length).trim();
    const subject = clean(old?.[1] ?? head);
    if (!value || !subject) return;
    return { kind: revoke ? 'withdrawn' : 'changed', subject, value, from: old?.[2], assertion: claim, targetsChange: !!revoke };
  }
  const explicit = /^(.+?)(?:已经|已|正式|最终|一致)?(?:确定|决定|确认|拍板|敲定)(?:为|是|使用|采用|选用|用|[：:])(.+)$/.exec(claim);
  if (!revoke && !decision && !explicit && !/(?:定为|定在|就用|就按|统一为)/.test(claim)) return;
  // The polarity concerns this exact predicate, independent of any decision
  // about the same noun (e.g. refund duration vs inclusion of holidays).
  // A concrete response to one input is a value of that operation, not
  // a different yes/no question for every possible displayed result.
  const result = /^(.+?(?:时|后))[，,]?(不再|不|未)?(显示|提示|返回|弹出)(.+)$/.exec(claim);
  if (result && !explicit) return {
    kind: revoke ? 'withdrawn' : 'decided', subject: result[1] + result[3],
    value: (result[2] ?? '') + result[4], assertion: claim,
  };
  const polar = polarPredicate.exec(claim);
  if (polar && !explicit) {
    return {
      kind: revoke ? 'withdrawn' : 'decided', subject: polar[1] + '是否' + polar[3] + polar[4],
      value: polar[2] ? '否' : '是', assertion: claim,
    };
  }
  // ASR may drop 为 between a metric and an amount. Keep product IDs intact.
  const implicit = /^(.+?(?:上限|下限|期限|阈值|时限|费用|额度|金额|次数|数量|价格|时长|超时))\s*(.+)$/.exec(claim);
  const parts = explicit ?? assignment.exec(claim) ??
    (implicit && measuredValue.exec(implicit[2])?.[0] === implicit[2] ? implicit : null);
  const subject = clean(parts?.[1] ?? claim);
  return { kind: revoke ? 'withdrawn' : 'decided', subject, value: parts?.[2]?.trim(), assertion: claim };
}

// Keep the original quote for display. Only a standalone approval can be
// omitted from the comparison key. Other adjacent qualifiers narrow its scope.
function* qualifiedClauses(sentence: string, guarded: boolean, includeReplies: boolean) {
  const pieces = sentence.split(/([，,](?!\d{3}(?!\d)))/);
  const clauses: { start: number; restriction: string; phrase?: DecisionPhrase }[] = [];
  for (let i = 0; i < pieces.length; i += 2) {
    const start = i;
    let text = pieces[i].trim();
    if (i + 2 < pieces.length && (text.replace(marker, '') === '' || /^(待确认|待定|待解决|待讨论|未决问题|待明确|待澄清|有待确认|还需确认|需要确认|遗留问题|开放问题|待办问题|已解决|已关闭|建议|提议|撤回|更正)$/.test(text))) {
      text += pieces[i + 1] + pieces[i + 2];
      i += 2;
    }
    if (i + 2 < pieces.length && asks(text) &&
      /^(?:待确认|待定|待明确|待讨论|待解决|待澄清|下次再定)$/.test(pieces[i + 2].trim())) {
      text += pieces[i + 1] + pieces[i + 2];
      i += 2;
    }
    // A final question mark may belong to the entire scoped question (“…是否包含节假日，仅限会员？”).
    const bare = text.replace(/[？?]$/, '');
    const adjunct = qualification.test(bare) && !asks(clauses.some(c => c.phrase) ? bare : text) &&
      !marker.test(text) && !change.test(text);
    const tail = inlineScope.exec(text);
    const inline = tail && tail.index > 0 ? tail[1] ?? tail[2] : '';
    const core = inline ? text.slice(0, tail!.index).trim() : text;
    let phrase = adjunct ? undefined : parse(core, guarded);
    // These turns are only for local question matching. Do not strip a
    // condition from a decision or promote a plain reply to a decision.
    if (includeReplies && !phrase && !adjunct && polarPredicate.test(core)
      && (pieces.length === 1 || clauses.at(-1)?.phrase?.kind === 'pending')
      && !marker.test(core) && !question.test(core) && !proposal.test(core)) {
      phrase = { kind: 'reply', subject: core };
    }
    let restriction = phrase ? inline : approval.test(text.replace(/\s+/g, '')) ? '' : text.replace(/[？?]$/, '');
    if (phrase && 'value' in phrase && phrase.value) {
      // “200元仅新客可用” is not the unrestricted value “200元”.
      // Keep even an unfamiliar suffix as scope unless it is explicit approval.
      const amount = measuredValue.exec(phrase.value)?.[0];
      if (amount && amount.length < phrase.value.length) {
        const suffix = phrase.value.slice(amount.length).trim();
        if (!approval.test(suffix)) restriction = [suffix, restriction].filter(Boolean).join('，');
        phrase.value = amount;
      }
    }
    clauses.push({ start, phrase, restriction });
  }
  const positions: number[] = [];
  let length = 0;
  for (const piece of pieces) { positions.push(length); length += piece.length; }
  const heads = clauses.flatMap((clause, i) => clause.phrase ? [i] : []);
  for (let i = 0; i < heads.length; i++) {
    const head = heads[i];
    const first = i === 0 ? 0 : head;
    const next = heads[i + 1] ?? clauses.length;
    const quote = pieces.slice(clauses[first].start, clauses[next] ? clauses[next].start - 1 : undefined).join('').trim();
    const scope = clauses.slice(first, next).map((clause) => clause.restriction).filter(Boolean).join('，');
    const prefix = positions[clauses[first].start];
    const start = prefix + sentence.slice(prefix).search(/\S/);
    yield { phrase: clauses[head].phrase!, quote, scope, start };
  }
}

// Check the complete sentence before topic filtering or extracting a value.
export function* decisionPhrases(text: string, topic: string, includeReplies = false) {
  for (const match of text.matchAll(/[^。！？!?；;\r\n]+[？?]?/g)) {
    const sentence = match[0];
    const status = sentenceStatus(sentence);
    const { context } = status;
    // ASR can emit a detached question particle. Filter the whole fragment
    // only, so a substantive question ending in the same particle survives.
    if (/^(?:[嗯啊哦诶哎呃,]*)(?:的吧|对吧|对吗|是吧|是吗|好吧|行吗|对不对|是不是|[吧呢吗啊嗯哦])\??$/.test(context)) continue;
    if (status.blocked || tentative.test(context)) continue;
    const guarded = status.guarded || status.disputedRule;
    const revoked = revocation.test(context);
    const keepTogether = (change.test(context) || marker.test(context)) && guarded;
    const groups = keepTogether ? [{ phrase: parse(sentence, guarded), quote: sentence, scope: '', start: 0 }]
      : qualifiedClauses(sentence, guarded, includeReplies && !revoked && !change.test(context));
    for (const { phrase, quote, scope, start } of groups) {
      const offset = match.index! + start;
      if (!phrase?.subject || generic.test(phrase.subject) || !mentions(quote, topic)) continue;
      if (revoked && phrase.kind === 'changed') continue;
      const suffix = scope ? '（' + scope + '）' : '';
      const subject = phrase.subject + suffix;
      if ('assertion' in phrase) yield { ...phrase, quote, subject, offset, scope, assertion: phrase.assertion + suffix };
      else yield { ...phrase, quote, subject, offset, scope };
    }
  }
}

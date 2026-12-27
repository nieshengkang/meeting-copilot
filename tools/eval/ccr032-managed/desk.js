'use strict';

(async () => {
  const $ = id => document.getElementById(id);
  const safeId = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
  const say = value => { $('status').textContent = value; };
  const fail = () => { throw new Error('INVALID'); };
  const guard = fn => () => {
    try { fn(); } catch { say('无法保存，请核对所选范围、必填项及理由代号。'); }
  };
  const fill = (select, options) => {
    select.replaceChildren(...Object.entries(options).map(([value, text]) => new Option(text, value)));
  };
  const item = (list, text) => {
    const row = document.createElement('li');
    row.textContent = text;
    list.append(row);
    return row;
  };
  const button = (row, title, run) => {
    const btn = document.createElement('button');
    btn.textContent = title;
    btn.onclick = guard(run);
    row.append(btn);
  };
  const titles = {check:'受理核对', discover:'独立初标', align:'核对双侧发现', resolve:'独立仲裁',
    calibrate:'冻结前校准', quality:'首次观察核查', answer:'本次任务', blind:'匿名答卷复核', review:'独立复算核对'};
  const choices = {
    align:{confirm:'无分歧', dispute:'提交仲裁'}, resolve:{resolved:'采用、合并或拆分', excluded:'排除', unresolved:'未定'},
    quality:{matched:'匹配', unmatched:'未配', duplicate:'重复', missing:'缺证'},
    blind:{correct:'成立', incorrect:'不成立', conflict:'无法判定'},
    calibrate:{verified:'可客观判断', blocked:'存在歧义'}, review:{verified:'一致', blocked:'缺口或差异'},
    check:{verified:'符合', blocked:'有差异'},
  };
  const kinds = {question:'问题', clause:'条款', decision:'决定', case:'用例'};
  const states = {
    question:{pending:'明确待处理', ordinary:'普通', possible:'可能回应', answered:'已答', not_question:'非问题'},
    clause:{positive:'正例', negative:'负例'},
    decision:{current:'有效', withdrawn:'撤回', superseded:'被替代', conflict:'冲突', uncertain:'待核'},
    case:{testable:'可判定', incomplete:'待补全'},
  };
  const semantic = {object:'对象', action:'动作', scope:'适用范围', condition:'条件', unit:'单位',
    version:'版本', purpose:'目的', lifecycle:'生命周期'};
  const caseFields = {precondition:'用例前提', operation:'用例操作', expected:'预期结果', basis:'用例依据'};
  const gestures = ['copy', 'cut', 'paste', 'contextmenu', 'dragstart', 'drop'];
  for (const name of gestures) document.addEventListener(name, e => e.preventDefault());
  let view = await window.receiveDesk();
  if (!view) return;
  const mode = view.mode;
  const annotation = ['discover','resolve'].includes(mode);
  const hasItems = view.items.length > 0;
  const drafts = new Map();
  let current, selectedIndex = -1, busy = false;
  const issue = () => view.items[Number($('task').value)];
  const fresh = () => ({decision:'', reason:'', events:[], spans:[]});
  const state = () => $('state').value;
  const kind = () => $('kind').value;
  const matches = name => current.spans.filter(row => row.name === name).map(row => row.span);
  const resetConfirm = () => { $('confirm').checked = false; $('lock').disabled = true; };
  const key = () => issue()?.id || 'single';
  const title = code => semantic[code] || caseFields[code] || ({
    evidence:'事件证据', related:'前后关系', reply_evidence:'回应证据',
    distractors:'相似干扰', proof:'判断依据',
  })[code] || '条款组合 ' + code.slice(8);
  function renderSpans() {
    $('spans').replaceChildren();
    current.spans.forEach(({name,span}, i) => {
      const row = view.sources.find(s => s.source === span.source);
      const selected = [...row.text].slice(span.start, span.end).join('');
      const li = item($('spans'), title(name) + ' · ' + row.label + ' [' + span.start + ',' + span.end + ')　' + selected);
      button(li, '移除', () => { current.spans.splice(i, 1); updatePicker(); resetConfirm(); });
    });
  }
  function updatePicker() {
    const use = {};
    const canEdit = annotation && (mode !== 'resolve' || $('decision').value === 'resolved');
    $('annotation').hidden = !canEdit;
    if (canEdit) {
      Object.assign(use, {evidence:'事件证据'}, semantic);
      if (kind() === 'question' && ['possible','answered'].includes(state())) use.reply_evidence = '回应证据';
      if (kind() === 'case') Object.assign(use, caseFields);
      if (kind() === 'decision') use.related = '前后关系';
      if (kind() === 'clause' && state() === 'negative') use.distractors = '相似干扰';
      if (kind() === 'clause' && state() === 'positive') {
        let n = 1;
        do { use['accepted'+n] = '条款组合 ' + n; } while (matches('accepted'+n++).length);
      }
    }
    if (['resolve','quality','blind'].includes(mode)) use.proof = '判断依据';
    $('picker').hidden = !Object.keys(use).length;
    $('hint').hidden = $('picker').hidden;
    $('explicitLabel').hidden = kind() !== 'question' || state() !== 'possible';
    $('exclusionLabel').hidden = kind() !== 'clause' || state() !== 'negative';
    const prior = $('field').value;
    fill($('field'), use);
    if (Object.hasOwn(use,prior)) $('field').value = prior;
    renderSpans();
  }
  function passage() {
    $('passage').value = view.sources[$('source').value]?.text || '';
    $('passage').setSelectionRange(0,0);
  }
  function add() {
    const row = view.sources[$('source').value], input = $('passage');
    // Textarea normalizes CRLF, while the contract addresses original code points.
    const offset = pos => {
      let index = 0, codepoints = 0;
      for (const slice of row.text.matchAll(/\r\n|[\s\S]/gu)) {
        if (index === pos) return codepoints;
        const raw = slice[0];
        index += raw === '\r\n' ? 1 : raw.length;
        codepoints += [...raw].length;
        if (index > pos) fail();
      }
      return index === pos ? codepoints : fail();
    };
    const start = offset(input.selectionStart), end = offset(input.selectionEnd);
    const name = $('field').value;
    if (!name || start >= end || matches(name).some(s => s.source === row.source && s.start === start && s.end === end)) fail();
    current.spans.push({name, span:{source:row.source,version:row.version,start,end}});
    updatePicker();
    say('已加入片段，请核对回读原文。');
    resetConfirm();
  }
  const reset = () => {
    current.spans = current.spans.filter(s => s.name === 'proof');
    selectedIndex = -1;
    $('explicit').checked = false;
    $('exclusion').value = '';
    $('save').textContent = '保存本次事件';
    updatePicker();
    resetConfirm();
  };
  function edit(index) {
    reset();
    selectedIndex = index;
    const saved = current.events[index];
    current.spans.push(...saved.spans);
    $('kind').value = saved.event.kind;
    fill($('state'),states[kind()]);
    $('state').value = saved.event.status;
    $('explicit').checked = saved.event.explicit === true;
    $('exclusion').value = saved.event.exclusion || '';
    $('save').textContent = '更新本次事件';
    updatePicker();
  }
  function renderEvents() {
    $('events').replaceChildren();
    current.events.forEach(({event:e}, index) => {
      const li = item($('events'), kinds[e.kind] + ' · ' + states[e.kind][e.status] + '　');
      button(li, '修改', () => edit(index));
      button(li, '删除', () => { current.events.splice(index,1); reset(); renderEvents(); });
    });
  }
  function save() {
    if (current.spans.some(row => ![...$('field').options].some(o => o.value === row.name))) fail();
    const event = {
      id:current.events[selectedIndex]?.event.id || crypto.randomUUID(), kind:kind(), status:state(),
      evidence:matches('evidence'), semantic:Object.fromEntries(Object.keys(semantic).map(k => [k,matches(k)])),
    };
    if (!event.evidence.length || ['object','action','scope','purpose','lifecycle'].some(k => !matches(k).length)) fail();
    if (kind() === 'question') {
      event.explicit = state() === 'pending' || (state() === 'possible' && $('explicit').checked);
      event.reply_evidence = matches('reply_evidence');
      if (['possible','answered'].includes(state()) !== !!event.reply_evidence.length) fail();
    } else if (kind() === 'clause') {
      event.accepted = [];
      for (let n=1; matches('accepted'+n).length; ++n) event.accepted.push(matches('accepted'+n));
      event.distractors = matches('distractors');
      event.exclusion = state() === 'negative' ? $('exclusion').value : null;
      if (state() === 'positive' ? !event.accepted.length : !safeId.test(event.exclusion)) fail();
    } else if (kind() === 'case') {
      event.criteria = {precondition:matches('precondition'),operation:matches('operation'),
        expected:matches('expected'),evidence:matches('basis')};
      if (Object.values(event.criteria).every(a => a.length) !== (state() === 'testable')) fail();
    } else {
      event.related = matches('related');
      if (['withdrawn','superseded','conflict'].includes(state()) && !event.related.length) fail();
    }
    const entry = {event, spans:current.spans.filter(s => s.name !== 'proof')};
    if (selectedIndex < 0) current.events.push(entry);
    else current.events[selectedIndex] = entry;
    $('empty').checked = false;
    reset();
    renderEvents();
    say('已保存到当前会话草稿。');
  }
  function showTask() {
    if (!drafts.has(key())) drafts.set(key(), fresh());
    current = drafts.get(key());
    selectedIndex = -1;
    $('detail').textContent = issue()?.detail || '';
    $('decision').value = current.decision;
    $('reason').value = current.reason;
    $('explicit').checked = false;
    $('exclusion').value = '';
    renderEvents();
    updatePicker();
    resetConfirm();
  }
  function combine() {
    if (mode === 'discover') {
      if (current.spans.length || selectedIndex >= 0 || !!current.events.length === $('empty').checked) fail();
      return {snapshot_ref:view.snapshot_ref, events:current.events.map(s => s.event)};
    }
    if (mode === 'check' && !view.items.length) fail();
    const reviewed = view.items.map(({id}) => {
      const row = drafts.get(id);
      if (!row?.decision || row.spans.some(s => s.name !== 'proof')) fail();
      const result = {id,decision:row.decision};
      if (mode === 'align') return result;
      if (!safeId.test(row.reason)) fail();
      const positions = row.spans.map(s => s.span);
      if (mode === 'resolve') {
        if (!positions.length || (row.decision === 'resolved') !== !!row.events.length) fail();
        return {id,reason:row.reason,disposition:row.decision,positions,events:row.events.map(s => s.event)};
      }
      return {...result,reason:row.reason,positions};
    });
    if (mode === 'align') return {confirmed:reviewed.filter(r => r.decision === 'confirm').map(r => r.id)};
    if (mode === 'resolve') return {rulings:reviewed};
    return {reviewed};
  }
  function clear(text) {
    view = current = null;
    drafts.clear();
    document.querySelector('main')?.remove();
    say(text);
  }
  $('title').textContent = titles[mode];
  for (const note of view.notes) {
    const p = document.createElement('p');
    p.textContent = note.name + '　' + note.value;
    $('notes').append(p);
  }
  $('reader').hidden = !view.sources.length;
  fill($('source'),view.sources.map(s => s.label));
  passage();
  $('source').onchange = passage;
  // In Chromium, readonly textareas scroll rather than move a caret. Support
  // explicit keyboard selection without turning the source into an editor.
  $('passage').onkeydown = e => {
    if (!['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) return;
    e.preventDefault();
    const input = $('passage'), {selectionStart:start, selectionEnd:end, value} = input;
    const backwards = input.selectionDirection === 'backward';
    const anchor = backwards ? end : start, focus = backwards ? start : end;
    const left = [...value.slice(0,focus)].at(-1)?.length || 0;
    const right = [...value.slice(focus)][0]?.length || 0;
    let next = {Home:0,End:value.length,ArrowLeft:focus-left,ArrowRight:focus+right}[e.key];
    if (!e.shiftKey && start !== end && e.key.startsWith('Arrow')) next = e.key === 'ArrowLeft' ? start : end;
    if (e.shiftKey) input.setSelectionRange(Math.min(next,anchor),Math.max(next,anchor),
      next < anchor ? 'backward' : 'forward');
    else input.setSelectionRange(next,next);
  };
  $('add').onclick = guard(add);
  $('tasks').hidden = !hasItems;
  $('why').hidden = mode === 'align';
  fill($('task'),view.items.map(i => i.label));
  fill($('decision'),{'':'请选择', ...choices[mode]});
  fill($('kind'),kinds);
  fill($('state'),states[kind()]);
  $('kind').onchange = () => { fill($('state'),states[kind()]); updatePicker(); };
  $('state').onchange = updatePicker;
  $('decision').onchange = () => { current.decision = $('decision').value; updatePicker(); };
  $('task').onchange = showTask;
  $('reason').oninput = () => { current.reason = $('reason').value; };
  $('save').onclick = guard(save);
  $('reset').onclick = reset;
  $('emptyLabel').hidden = mode !== 'discover';
  $('response').hidden = mode !== 'answer';
  document.querySelector('footer').hidden = mode === 'answer';
  showTask();
  document.querySelector('main').addEventListener('input', e => {
    if (e.target === $('confirm')) $('lock').disabled = !e.target.checked;
    else resetConfirm();
  });
  $('lock').onclick = async () => {
    if (busy || !$('confirm').checked || mode === 'answer') return;
    let submission;
    try { submission = combine(); } catch { say('请检查每项决定，保存事件或确认提交空集。'); resetConfirm(); return; }
    busy = true;
    document.querySelector('main').inert = true;
    try {
      const receipt = await window.lockDesk(submission);
      if (!receipt) throw new Error();
      clear('已锁定，回执 ' + receipt);
    } catch { clear('交接失败，当前会话已停用。'); }
  };
  document.querySelector('main').hidden = false;
  say(mode === 'answer' ? '仅显示本题获准材料。' : '草稿仅在当前会话有效。');
})().catch(() => {
  document.querySelector('main')?.remove();
  document.getElementById('status').textContent = '当前交接被拒绝。';
});

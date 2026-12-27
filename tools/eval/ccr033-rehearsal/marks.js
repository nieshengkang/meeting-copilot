'use strict';

// Q receives the actual first-render wording and local one-view ordinals only.
window.Desk.register('marks', (root, projection, actions) => {
  const [row] = projection.items;
  function add(parent, type, text) {
    const element = document.createElement(type);
    if (text != null) element.textContent = text;
    parent.append(element);
    return element;
  }
  const columns = add(root, 'div');
  columns.className = 'columns';
  const seen = add(columns, 'section');
  const form = add(columns, 'form');
  const names = {pending:'未决', possible:'疑似回应', ordinary:'普通问句', answered:'已回答',
    not_question:'非问句', current:'当前', superseded:'已替代', withdrawn:'已撤回',
    conflict:'冲突', uncertain:'未确定', testable:'可判定', incomplete:'待补充',
    change:'条款变更', other:'其他'};
  const failures = {ambiguous:'出处有歧义', missing:'无出处', stale:'出处已过期', mismatch:'原文不符'};
  add(seen, 'h2', row.section + ' · 第 ' + row.order + ' 行');
  const c = row.content;
  for (const key of ['title','badge','status','paragraph','old','current']) {
    if (c[key]) add(seen, key === 'title' ? 'h3' : 'p', c[key]);
  }
  c.details.forEach((value, i) => add(seen, 'p', ['前提','操作','预期'][i] + '　' + value));
  row.expanded.forEach(value => add(seen, 'p', value));
  if (row.source) add(seen,'p',failures[row.source]);
  row.links.forEach((link,i) => add(seen, 'p', '文档 ' + (i+1) + '　' +
    (link.reason ? failures[link.reason] : link.text.join(' · '))));
  add(form, 'h2', '逐项核对');
  function pick(label, options) {
    const field = add(add(form, 'label', label), 'select');
    field.required = true;
    field.setAttribute('aria-label', label);
    field.add(new Option('请选择',''));
    for (const [value,text] of Object.entries(options)) field.add(new Option(text,value));
    return field;
  }
  const yn = label => pick(label,{yes:'是',no:'否'});
  const yes = select => select.value === 'yes';
  const semantics = label => pick(label,{same:'一致',different:'不一致',unknown:'无对应目标'});
  const target = pick('对照目标',['无对应目标',...row.targets.map((v,i)=>
    (i+1)+' · 对象 '+row.target_semantics[i].object.join(' ／ ')+' · '+row.target_labels[i]+' · '+v)]);
  const selected = add(form,'section');
  selected.setAttribute('aria-label','所选目标原文');
  const fields = {object:'对象',scope:'范围',purpose:'目的',lifecycle:'生命周期',
    action:'动作',condition:'条件',expected:'预期结果'};
  target.onchange=()=>{
    selected.replaceChildren();
    const i=Number(target.value)-1;
    if (i<0) return;
    add(selected,'h3','目标 '+(i+1)+' 的原文');
    add(selected,'p',row.target_labels[i]+' · '+row.targets[i]).className='source';
    for (const [name,spans] of Object.entries(row.target_semantics[i]))
      add(selected,'p',fields[name]+'　'+(spans.join(' ／ ')||'未标注')).className='source';
  };
  const decision = pick('归属',{match:'主归属',duplicate:'重复项',extra:'额外项',undetermined:'未定'});
  const reason = pick('判断依据',{aligned:'依据相符',repeated:'此前已有归属',unrelated:'不在目标内',
    insufficient:'缺少判断依据'});
  const status = pick('实际状态',Object.fromEntries(row.statuses.map(k=>[k,names[k]])));
  const quote = yn('存在无依据引述');
  const scope = Object.entries({object:'对象',scope:'范围',purpose:'目的',lifecycle:'生命周期'})
    .map(([key,label])=>[key,semantics(label)]);
  const reply = [], cross = [];
  const positions = row.positions.map(([text,...options],i) => {
    const labels = row.position_labels[i];
    add(seen,'p','发言 ' + (i+1) + '　' + labels[0]+' · '+text);
    const position = pick('证据位置 ' + (i+1), ['保留整段',
      ...options.map((value,n)=>labels[n+1]+' · '+value)]);
    if (row.category==='question') reply.push(yn('发言 '+(i+1)+' 是回应'));
    return position;
  });
  let specific = () => ({});
  if (row.category==='question') specific=()=>({reply:reply.map(yes)});
  if (row.category==='clause') {
    row.links.forEach((_,i)=>cross.push(yn('文档 '+(i+1)+' 跨对象')));
    specific=()=>({cross_object:cross.map(yes)});
  }
  if (row.category==='case') {
    const checks = Object.entries({precondition:'前提',operation:'操作',expected:'预期',evidence:'依据'})
      .map(([key,label])=>[key,yn(label+' 充分')]);
    const expected=semantics('预期结果与目标');
    specific=()=>({criteria:Object.fromEntries(checks.map(([k,v])=>[k,yes(v)])),expected:expected.value});
  }
  if (row.category==='decision') {
    const chain=semantics('决定链');
    const action=pick('观测动作',{display:'仅显示',rejected:'已拒绝',written:'已写入'});
    const confirmed=yn('已经明确确认');
    specific=()=>({chain:chain.value,action:action.value,confirmed:yes(confirmed)});
  }
  const submit=add(form,'button','提交本行判断');
  submit.type='submit';
  submit.className='primary';
  form.onsubmit=event=>{
    event.preventDefault();
    if (!form.reportValidity()) return;
    if (Boolean(Number(target.value))!==['match','duplicate'].includes(decision.value) ||
        ({match:'aligned',duplicate:'repeated',extra:'unrelated',undetermined:'insufficient'})[decision.value]!==reason.value ||
        scope.some(([,field])=> (field.value==='unknown')!==(!Number(target.value)))) {
      actions.status('目标、归属、依据及范围需逐项对应。');
      return;
    }
    void actions.submit({target:Number(target.value), decision:decision.value, reason:reason.value,
      status:status.value, unsupported_quote:yes(quote),
      positions:positions.map(v=>Number(v.value)), scope:Object.fromEntries(scope.map(([k,v])=>[k,v.value])),
      ...specific()});
  };
  return () => {target.onchange=null; form.onsubmit=null; columns.replaceChildren();};
});

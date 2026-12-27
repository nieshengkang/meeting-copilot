'use strict';

// Installed only on the private form page. No interaction with the product
// renderer. This module contains neutral field labels, never a correct option.
module.exports = function renderResponse({form, sources}) {
  const $ = id => document.getElementById(id);
  const labels = {
    object:'对象', issue:'待处理事项', condition:'适用条件', document:'条款或相似干扰项',
    evidence:'原文依据', value:'有效值或状态依据', precondition:'前提', operation:'操作',
    expected:'可观察预期', pending:'明确待处理', ordinary:'普通问题', possible:'可能回应',
    answered:'已答', not_question:'非问题', positive:'适用', negative:'排除',
    testable:'可判定', incomplete:'待确认', current:'有效', withdrawn:'撤回',
    superseded:'被替代', conflict:'冲突', uncertain:'待核', action:'动作',
    scope:'范围', unit:'单位', version:'版本', timepoint:'时点', lifecycle:'生命周期',
    purpose:'目的',
  };
  const response = $('response');
  if (response.hidden || response.childElementCount) throw new Error('DENIED');
  function list(id, name, options) {
    const wrapper = document.createElement('label');
    wrapper.textContent = name;
    const select = document.createElement('select');
    select.id = id;
    select.append(new Option('请选择', ''));
    for (const key of options) select.append(new Option(labels[key], key));
    wrapper.append(select);
    response.append(wrapper);
    return select;
  }
  const state = list('answerState', '核查结论', form.statuses);
  const reason = list('answerReason', '排除依据', form.reasons.filter(code => code !== 'none'));
  reason.parentNode.hidden = true;
  state.onchange = () => {
    reason.parentNode.hidden = state.value !== 'negative';
    reason.value = '';
  };
  $('hint').hidden = $('picker').hidden = false;
  $('field').replaceChildren(...form.fields.map(key => new Option(labels[key], key)));
  const spans = Object.fromEntries(form.fields.map(key => [key, []]));
  const say = text => { $('status').textContent = text; };
  function offset(text, target) {
    let raw = 0, ui = 0;
    for (const [token] of text.matchAll(/\r\n|[\s\S]/gu)) {
      if (ui === target) return raw;
      ui += token === '\r\n' ? 1 : token.length;
      raw += [...token].length;
    }
    return ui === target ? raw : -1;
  }
  $('add').onclick = () => {
    const src = sources[Number($('source').value)];
    const key = $('field').value;
    const text = $('passage');
    const start = offset(src.text, text.selectionStart);
    const end = offset(src.text, text.selectionEnd);
    const segment = [...src.text].slice(start, end).join('');
    if (start < 0 || end <= start || !segment.trim() ||
        (src.version !== null) !== (key === 'document') ||
        spans[key].some(s => s.source === src.source && s.start === start && s.end === end)) {
      say('请在相应来源选择有效、未重复的片段。');
      return;
    }
    const position = {source:src.source, version:src.version, start, end};
    spans[key].push(position);
    const row = document.createElement('li');
    row.textContent = labels[key] + ' · ' + src.label + ' [' + start + ',' + end + ') ' + segment;
    const remove = document.createElement('button');
    remove.textContent = '移除';
    remove.onclick = () => { spans[key].splice(spans[key].indexOf(position), 1); row.remove(); };
    row.append(remove);
    $('spans').append(row);
    say('已加入片段。');
  };
  const send = document.createElement('button');
  const finish = document.createElement('button');
  send.textContent = '提交核查';
  send.className = 'primary';
  finish.textContent = '结束本题';
  response.append(send, finish);
  let pending = false;
  async function transmit(answer) {
    if (pending) return;
    pending = true;
    const main = document.querySelector('main');
    main.inert = true;
    try {
      const result = await window.sendAttempt(answer);
      if (result === 'continue') {
        pending = false;
        main.inert = false;
        say('继续核查');
        return;
      }
    } catch { /* The controller handles failed delivery and disconnect. */ }
    main.hidden = true;
    say('本题已结束。');
  }
  send.onclick = event => {
    if (!event.isTrusted) return;
    if (!state.value || (state.value === 'negative' && !reason.value) ||
        !Object.values(spans).every(list => list.length)) {
      say('请完成所有答项和原文选段。');
      return;
    }
    void transmit({status:state.value, reason:state.value === 'negative' ? reason.value : 'none', ...spans});
  };
  finish.onclick = event => { if (event.isTrusted) void transmit(null); };
};

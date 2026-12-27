'use strict';
(() => {
  function check(value) { if (!value) throw new Error('DENIED'); }
  const text = value => typeof value === 'string' && value.trim().length > 0;
  const key = value => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
  function fields(row, names) {
    check(row && typeof row === 'object' && !Array.isArray(row) &&
      Object.keys(row).sort().join(' ') === names);
  }
  function add(parent, tag, content, className) {
    const node = document.createElement(tag);
    if (typeof content === 'string') node.textContent = content;
    if (className) node.className = className;
    parent.append(node);
    return node;
  }
  function menu(parent, name, options) {
    const select = add(add(parent,'label',name),'select');
    select.setAttribute('aria-label',name);
    add(select,'option','请选择').value = '';
    for (const [value, caption] of Object.entries(options))
      add(select,'option',caption).value = value;
    return select;
  }
  function act(parent, label, run) {
    const button = add(parent,'button',label,'primary');
    button.type = 'button';
    button.onclick = run;
    return () => { button.onclick = null; };
  }
  function qualify(root, data, actions) {
    if (data.mode === 'practice') {
      fields(data,'mode rows');
      check(Array.isArray(data.rows) && data.rows.length);
      add(root,'h1','首评练习');
      for (const row of data.rows) {
        fields(row,'content section');
        check(text(row.section) && text(row.content));
        const item = add(root,'section');
        add(item,'h2',row.section);
        add(item,'p',row.content,'source');
      }
      return act(root,'完成阅读',()=>actions.submit({reviewed:true}));
    }
    fields(data,'detail id mode source text');
    check(data.mode==='qualification' && text(data.detail) && text(data.text) &&
      key(data.source) && key(data.id) && data.id!==data.source);
    add(root,'h1','辨版练习');
    const panel=add(root,'section');
    add(panel,'p',data.detail,'source');
    add(panel,'h2','选段');
    add(panel,'p',data.text,'source');
    const guess=menu(root,'能否辨认版本',{baseline:'对照版',candidate:'候选版',unknown:'无法辨认'});
    const basis=add(add(root,'label','判断依据'),'textarea');
    basis.setAttribute('aria-label','判断依据');
    basis.rows=3;
    return act(root,'提交判断',()=>{
      if (!guess.value || !basis.value.trim()) return actions.status('请选择判断并说明依据。');
      actions.submit({id:data.id,source:data.source,guess:guess.value,basis:basis.value.trim()});
    });
  }
  function review(root, {items:data}, actions) {
    if (data.mode !== 'blind') return qualify(root,data,actions);
    fields(data,'items mode notes snapshot_ref sources');
    check(data.snapshot_ref===null && Array.isArray(data.notes) && data.notes.length===0 &&
      Array.isArray(data.items) && data.items.length===1 && Array.isArray(data.sources) &&
      data.sources.length>0);
    const row=data.items[0];
    fields(row,'detail id label');
    check(row.label==='独立复核' && text(row.detail) && key(row.id));
    const names=new Set([row.id]);
    for (const [i,part] of data.sources.entries()) {
      fields(part,'label source text version');
      check(key(part.source) && !names.has(part.source) && part.version===null &&
        part.label==='选段 '+(i+1) && typeof part.text==='string' && part.text.length);
      names.add(part.source);
    }
    add(root,'h1',row.label);
    const columns=add(root,'div',undefined,'columns');
    const task=add(columns,'section');
    add(task,'h2','题面、答卷与判据');
    add(task,'p',row.detail,'source');
    const evidence=add(columns,'fieldset',undefined,'sources');
    add(evidence,'legend','核对选段并勾选判断依据');
    const choices=data.sources.map(part=>{
      const box=add(evidence,'section');
      const label=add(box,'label',part.label);
      const input=add(label,'input');
      input.type='checkbox';
      input.setAttribute('aria-label',part.label);
      add(box,'p',part.text,'source');
      return input;
    });
    const decision=menu(root,'复核判断',{correct:'正确',incorrect:'错误',conflict:'存在冲突'});
    const reason=menu(root,'判断理由',{
      evidence:'依据证据',scope:'范围不符',conflict:'证据冲突',insufficient:'证据不足',
    });
    return act(root,'提交本卷',()=>{
      const positions=data.sources.filter((part,i)=>choices[i].checked).map(part=>({
        source:part.source,version:null,start:0,end:Array.from(part.text).length,
      }));
      if (!positions.length || !decision.value || !reason.value)
        return actions.status('请勾选依据并完成判断和理由。');
      actions.submit({reviewed:[{id:row.id,decision:decision.value,reason:reason.value,positions}]});
    });
  }
  window.Desk.register('blind',review);
})();

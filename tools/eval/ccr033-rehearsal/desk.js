'use strict';
(() => {
  const main=document.querySelector('#desk'), notice=document.querySelector('#notice');
  const registry=new Map();
  let live=false, used=false, dispose=null;
  function must(ok) { if (!ok) throw new Error('INVALID'); }
  function el(parent,tag,text,cls) {
    const item=document.createElement(tag);
    if (text!==undefined) item.textContent=String(text);
    if (cls) item.className=cls;
    parent.append(item);
    return item;
  }
  const tell = text => {notice.textContent=text;};
  function guard(task) {
    return () => {
      try {tell(''); task();}
      catch {tell('请核对必填项和选取范围，每次只选同一句或同一块中的文字。');}
    };
  }
  function btn(parent,text,task,cls) {
    const b=el(parent,'button',text,cls);
    b.type='button';
    b.onclick=guard(task);
    return b;
  }
  function pick(parent,text,entries) {
    const label=el(parent,'label',text);
    const select=el(label,'select');
    select.setAttribute('aria-label',text);
    for (const [key,name] of Object.entries(entries)) select.add(new Option(name,key));
    return select;
  }
  const types={question:'问题',clause:'条款',case:'用例',decision:'决定'};
  const statuses={
    question:{pending:'明确待处理',ordinary:'普通',possible:'可能回应',answered:'已答',not_question:'非问题'},
    clause:{positive:'正例',negative:'高相似负例'},
    case:{testable:'可判定',incomplete:'待补全'},
    decision:{current:'有效',withdrawn:'撤回',superseded:'被替代',conflict:'冲突',uncertain:'未定'},
  };
  const semantics={object:'对象',action:'动作',scope:'范围',condition:'条件',unit:'单位',
    version:'版本',purpose:'目的',lifecycle:'生命周期'};
  const criteria={precondition:'前提',operation:'操作',expected:'预期结果',evidence:'判定依据'};
  const extras={question:{reply_evidence:'回应位置'},clause:{accepted:'等价组合',distractors:'相似干扰'},
    decision:{related:'关联位置'},case:criteria};
  const boundary=(text,i) => Number.isSafeInteger(i) && i>=0 && i<=text.length &&
    !(i>0 && i<text.length && /[\uD800-\uDBFF]/.test(text[i-1]) && /[\uDC00-\uDFFF]/.test(text[i]));
  function sourcesIn(parent, sources) {
    const nodes=new Map();
    const list=el(parent,'div',undefined,'sources');
    for (const source of sources) {
      el(list,'small',source.label);
      const block=el(list,'div',source.text,'source');
      nodes.set(block.firstChild,source);
    }
    return nodes;
  }

  // Offsets remain DOM UTF-16 units until the private controller reverses
  // this specific projection. Equal text in another node is never searched.
  function editor(root,sources,initial=null) {
    const panel=el(root,'div',undefined,'columns');
    const left=el(panel,'section'), right=el(panel,'section');
    el(left,'h2','选取原文');
    el(left,'p','在同一句或文档块内选择文字，随后选择右侧字段记录。');
    const nodes=sourcesIn(left,sources);
    const byKey=new Map(sources.map(s=>[s.key,s]));
    const kind=pick(right,'类型',{'':'请选择',...types});
    const details=el(right,'div');
    let state, explicit, exclusion, group, current, marks=[];
    function redraw() {
      const list=right.querySelector('ol');
      list.replaceChildren();
      marks.forEach((m,i)=>{
        const source=byKey.get(m.key);
        const line=el(list,'li',m.title+' · '+source.label+' · '+m.start+'–'+m.end+
          ' · '+source.text.slice(m.start,m.end));
        btn(line,'移除',()=>{marks.splice(i,1);redraw();});
      });
    }
    function capture(name,title) {
      const selected=window.getSelection();
      must(selected.rangeCount===1 && !selected.isCollapsed);
      const r=selected.getRangeAt(0), source=nodes.get(r.startContainer);
      must(source && r.startContainer===r.endContainer);
      const start=r.startOffset, end=r.endOffset;
      must(boundary(source.text,start) && boundary(source.text,end) && start<end &&
           source.text.slice(start,end).trim());
      if (['accepted','distractors'].includes(name)) must(source.document);
      if (['evidence','related','reply_evidence'].includes(name)) must(!source.document);
      const batch=name==='accepted' ? Number(group.value) : 0;
      must(Number.isSafeInteger(batch) && (name!=='accepted' || (batch>=1 && batch<=10000)));
      must(!marks.some(m=>m.key===source.key && m.start===start && m.end===end &&
        m.name===name && m.batch===batch));
      marks.push({key:source.key,name,start,end,batch,title:title+(batch?' '+batch:'')});
      redraw();
    }
    function rangeButton(name,title) {
      const button=btn(details,title,()=>capture(name,title));
      button.onmousedown=e=>e.preventDefault();
    }
    function choose() {
      details.replaceChildren();
      marks=[];
      current=kind.value;
      if (!current) return;
      state=pick(details,'状态',{'':'请选择',...statuses[current]});
      if (current==='question') explicit=pick(details,'明确待办依据',{'':'请选择',yes:'有',no:'无'});
      if (current==='clause') {
        exclusion=pick(details,'排除理由',{'':'无',...semantics,timepoint:'时点'});
        const label=el(details,'label','组合序号');
        group=el(label,'input');
        Object.assign(group,{type:'number',min:'1',max:'10000',value:'1'});
      }
      el(details,'h2','记录所选范围');
      rangeButton('evidence','原始证据');
      for (const [key,title] of Object.entries(semantics)) rangeButton('semantic.'+key,title);
      for (const [key,title] of Object.entries(extras[current]))
        rangeButton(current==='case'?'criteria.'+key:key,title);
      el(details,'ol');
    }
    kind.onchange=choose;
    if (initial) {
      kind.value=initial.kind;
      choose();
      state.value=initial.status;
      if (current==='question') explicit.value=initial.explicit?'yes':'no';
      if (current==='clause') exclusion.value=initial.exclusion||'';
      const restore=(positions,name,title,batch=0)=>{
        for (const p of positions) marks.push({...p,name,title:title+(batch?' '+batch:''),batch});
      };
      restore(initial.evidence,'evidence','原始证据');
      for (const [name,title] of Object.entries(semantics))
        restore(initial.semantic[name],'semantic.'+name,title);
      for (const [name,title] of Object.entries(extras[current])) {
        if (current==='case') restore(initial.criteria[name],'criteria.'+name,title);
        else if (name==='accepted') initial.accepted.forEach((arr,i)=>restore(arr,name,title,i+1));
        else restore(initial[name],name,title);
      }
      redraw();
    }
    function read() {
      must(current && state.value);
      const ranges=(name,batch=0)=>marks.filter(m=>m.name===name && m.batch===batch)
        .map(({key,start,end})=>({key,start,end}));
      const evidence=ranges('evidence');
      const semantic=Object.fromEntries(Object.keys(semantics).map(k=>[k,ranges('semantic.'+k)]));
      must(evidence.length && ['object','action','scope','purpose','lifecycle'].every(k=>semantic[k].length));
      const result={kind:current,status:state.value,evidence,semantic};
      if (current==='question') {
        must(explicit.value);
        result.explicit=explicit.value==='yes';
        result.reply_evidence=ranges('reply_evidence');
        must((result.status==='possible'||result.explicit===(result.status==='pending')) &&
          Boolean(result.reply_evidence.length)===['possible','answered'].includes(result.status));
      } else if (current==='clause') {
        const ids=[...new Set(marks.filter(m=>m.name==='accepted').map(m=>m.batch))].sort((a,b)=>a-b);
        must(ids.every((v,i)=>v===i+1));
        result.accepted=ids.map(i=>ranges('accepted',i));
        result.distractors=ranges('distractors');
        result.exclusion=exclusion.value||null;
        must(result.status==='positive' ?
          result.accepted.length && !result.exclusion && !result.distractors.length :
          !result.accepted.length && result.exclusion && result.distractors.length);
      } else if (current==='case') {
        result.criteria=Object.fromEntries(Object.keys(criteria).map(k=>[k,ranges('criteria.'+k)]));
        must(Object.values(result.criteria).every(spans=>spans.length)===(result.status==='testable'));
      } else {
        result.related=ranges('related');
        must(result.related.length || ['current','uncertain'].includes(result.status));
      }
      return result;
    }
    return {read,dispose(){nodes.clear();byKey.clear();marks=[];panel.remove();}};
  }

  function admit(root,{items},actions) {
    el(root,'h1','核对匿名交付');
    const choices=items.map(item=>{
      const card=el(root,'section');
      el(card,'h2',item.topic+' · '+(item.reserve?'备用':'主样'));
      el(card,'p','副本版本 '+item.version+' · 时点 '+item.timepoint);
      sourcesIn(card,item.sources);
      return [item.key,pick(card,'来源、次序与保真核对',
        {'':'请选择',verified:'一致',blocked:'发现差异'})];
    });
    btn(root,'提交核对',()=>{
      must(choices.every(([,field])=>field.value));
      return actions.submit(choices.map(([key,field])=>({key,decision:field.value})));
    },'primary');
    return ()=>{choices.length=0;};
  }

  function discover(root,{items},actions) {
    el(root,'h1','独立初标');
    const drafts=items.map(item=>({key:item.key,events:[],empty:false,history:[]}));
    const identities=items.map(()=>[]);
    const ids=()=>identities[Number(menu.value)];
    let serial=0;
    function change(draft,event) {
      const history=row().history;
      const parent=history.findLast(item=>item.draft===draft)?.revision||0;
      history.push({draft,revision:parent+1,parent,event:structuredClone(event)});
    }
    const menu=pick(root,'选区',Object.fromEntries(items.map((item,i)=>[i,
      (i+1)+' · '+item.topic+' · '+item.timepoint])));
    const pane=el(root,'div'), list=el(root,'ol');
    let form=null, edit=-1;
    const row=()=>drafts[Number(menu.value)];
    function render(index=-1) {
      form?.dispose();
      edit=index;
      form=editor(pane,items[Number(menu.value)].sources,row().events[index]);
      list.replaceChildren();
      if (row().empty) el(list,'li','本选区已明确标为空集');
      row().events.forEach((e,i)=>{
        const line=el(list,'li',types[e.kind]+' · '+statuses[e.kind][e.status]);
        btn(line,'修改',()=>render(i));
        btn(line,'删除',()=>{
          change(ids()[i],null);
          ids().splice(i,1);row().events.splice(i,1);render();
        });
      });
    }
    btn(root,'保存事件',()=>{
      const event=form.read();
      if (edit===-1) {
        const draft='d'+(++serial);
        change(draft,event);
        ids().push(draft);row().events.push(event);
      } else {
        change(ids()[edit],event);
        row().events[edit]=event;
      }
      row().empty=false;
      render();
    });
    btn(root,'标为空集',()=>{
      must(!row().events.length);
      row().empty=true;
      render();
    });
    btn(root,'确认全卷并锁定',()=>{
      must(edit===-1 && !pane.querySelector('select').value);
      must(drafts.every(d=>d.empty!==Boolean(d.events.length)));
      return actions.submit(structuredClone(drafts));
    },'primary');
    btn(root,'取消本次编辑',()=>render());
    let selected=menu.value;
    menu.onchange=()=>{
      if (edit!==-1 || pane.querySelector('select').value) {
        menu.value=selected;
        tell('请先保存事件或取消本次编辑。');
        return;
      }
      selected=menu.value;
      render();
    };
    render();
    return ()=>{form?.dispose();drafts.length=0;identities.length=0;};
  }
  function inspect(root,{items},actions) {
    el(root,'h1','核对匿名版本');
    for (const item of items) el(root,'p','来源数 '+item.count+' · 版本 '+item.version);
    btn(root,'提交复核',()=>actions.submit(items.map(item=>({key:item.key}))));
    return ()=>{};
  }

  function register(kind, mount) {
    must(!used && !registry.has(kind) && typeof mount==='function');
    registry.set(kind,mount);
  }
  register('admit',admit);
  register('discover',discover);
  register('inspect',inspect);
  function close() {
    live=false;
    try {if (typeof dispose==='function') dispose();}
    finally {
      dispose=null;
      window.getSelection()?.removeAllRanges();
      main.replaceChildren();
      registry.clear();
      tell('');
    }
  }
  function open(projection) {
    must(!used && projection && Object.keys(projection).sort().join(',')==='items,kind,view' &&
      registry.has(projection.kind) && /^[A-Za-z0-9_-]{1,64}$/.test(projection.view));
    used=live=true;
    const view=projection.view;
    const actions=Object.freeze({
      async submit(answer) {
        if (!live) return false;
        live=false;
        try {
          const outgoing=structuredClone({view,answer});
          close();
          const ok=await window.deskMessage(outgoing);
          tell(ok===true?'已接收，请等待清场。':'本次操作已结束。');
          return ok===true;
        } catch { tell('未能确认交付，请停止操作。'); return false; }
      },
      status:tell,
    });
    dispose=registry.get(projection.kind)(main,projection,actions);
    registry.clear();
  }
  for (const name of ['copy','cut','paste','dragstart','drop','contextmenu'])
    document.addEventListener(name,e=>e.preventDefault(),true);
  window.addEventListener('pagehide',close,{once:true});
  Object.defineProperty(window,'Desk',{value:Object.freeze({open,register,close,editor})});
})();

// Read-only projection of each scope's ledger. No task state is inferred from reports.
function createWaveBoard({data,items,scope,esc,icon,label,open,fileRows,taskRows,handle,delivery}) {
  const el=document.createElement('main');
  el.id='wave-board';
  el.hidden=true;
  el.setAttribute('aria-label','Wave 研发看板');
  const find=s=>el.querySelector(s);
  const scopes=scopeOptions;
  const roleNames=new Map(Object.entries({
    backend:'后端',frontend:'前端',qa:'测试',orchestrator:'统筹',integration:'集成',
    design:'设计','backend+frontend':'前后端'
  }));
  const roleName=r=>roleNames.get(r)||r||'未分配';
  const byId=new Map(items.filter(t=>!t.cand).map(t=>[t.id,t]));
  const paths=new Map(data.files.map(f=>[f.path,f]));
  const waveOf=t=>String(t.wave||'');
  const waves=[...new Set([...byId.values()].map(waveOf))].sort((a,b)=>b.localeCompare(a,'zh-CN',{numeric:true}));
  const current=String(data.waveProgress?.wave ?? waves[0] ?? '');
  const allWaves=new Set(waves);
  const waveName=w=>w?'Wave '+w:'未分批';
  const requested=/^#wave-board\/(\d+(?:\.\d+)?)$/.exec(location.hash)?.[1];
  let pinned=allWaves.has(requested);
  let wave=pinned?requested:current;
  let mode='role',status='ALL',role='',term='',qa=false;
  const qaIds=new Set(delivery.openQA.map(t=>t.id));
  const delta=data.audit?.ledgerDelta;
  const dirty=new Set([...(delta?.added||[]),...(delta?.edited||[])]);
  const states=['BLOCKED','REVIEW','IN_PROGRESS','READY','BACKLOG','DONE','SUPERSEDED','UNKNOWN'];
  const tones={BLOCKED:'orange',REVIEW:'purple',IN_PROGRESS:'blue',READY:'blue',DONE:'teal'};
  const stateOf=t=>Object.hasOwn(data.statusMeta,t.status)||Object.hasOwn(data.statusAlias,t.status)?t.norm:'UNKNOWN';
  const statusName=k=>k==='ALL'?'全部':label[k]||'未知状态';
  const waveRows=()=>[...byId.values()].filter(t=>waveOf(t)===wave)
    .sort((a,b)=>states.indexOf(stateOf(a))-states.indexOf(stateOf(b))||a.priority.localeCompare(b.priority)||a.id.localeCompare(b.id));
  let rows=[],reports=[],plan='';
  const hash=()=>pinned && /^\d+(?:\.\d+)?$/.test(wave)?'wave-board/'+wave:'wave-board';
  function setHash(){
    const url=new URL(location.href);
    url.hash=hash();
    history.replaceState(history.state,'',url);
  }
  function resources(){
    plan='planning/WAVE_'+wave.replace('.','_')+'_PLAN.md';
    if(!paths.has(plan))plan='planning/WAVE_'+wave+'_PLAN.md';
    const found=new Map();
    const add=(path,caption)=>{
      if(paths.has(path)&&!found.has(path))found.set(path,[caption,path]);
    };
    if(wave) add(plan,'研发计划');
    // Include reviews for later rounds even if the CSV still points at the first report.
    for(const path of paths.keys()){
      const m=/^planning\/progress\/(\d{4}-\d{2}-\d{2})\/wave-?(\d+(?:[._-]\d+)?)(?:-([a-z][^/]*))?\/(?:.*\/)?([^/]+\.(?:md|csv))$/i.exec(path);
      if(!m||m[2].replace(/[_-]/,'.')!==wave)continue;
      const kind=/REVIEW/i.test(m[4])?'评审记录':/ACCEPTANCE/i.test(m[4])?'验收记录':
        /APPROVALS|REGISTRATION/i.test(m[4])?'审批与登记':/TASKS|EXECUTION/i.test(m[4])?'任务记录':
        /VERIFICATION|E2E|CLOSEOUT/i.test(m[4])?'验证记录':'';
      if(kind)add(path,(/^r\d+$/i.test(m[3])?m[3].toUpperCase()+' · ':'')+kind+' · '+m[1]);
    }
    for(const t of rows)for(const [p] of t.ev||[])if(p.startsWith('planning/progress/'))add(p,'台账关联资料');
    return [...found.values()];
  }
  function openReports(){
    const checks=rows.filter(t=>qaIds.has(t.id));
    const flagged=rows.filter(t=>t.notExecuted);
    const missing=rows.filter(t=>t.reportMissing);
    open(esc(waveName(wave))+' · 验收与复审',`
      <p>资料来自所选视角的计划、归档和台账。未执行项需核对后续补测。</p>
      ${wave===current && data.state?.NEXT_PHASE && !lanReadOnly ? `<h3>当前下一步</h3><p>${esc(data.state.NEXT_PHASE)}</p>` : ''}
      <h3>计划与证据 · ${reports.length}</h3>${fileRows(reports)||'<p>本快照未收录匹配资料。</p>'}
      ${missing.length?`<h3>报告未收录</h3>${taskRows(missing)}`:''}
      <h3>报告含未执行项 · ${flagged.length}</h3>${taskRows(flagged)||'<p>未检出明确记录。</p>'}
      <h3>待核验任务 · ${checks.length}</h3>${taskRows(checks)||'<p>暂无在途 QA、受阻或标注未执行的任务。</p>'}`);
  }
  function summary(){
    const total=rows.length,active=rows.filter(t=>t.norm!=='SUPERSEDED').length;
    const done=rows.filter(t=>t.norm==='DONE').length;
    const counts=k=>rows.filter(t=>stateOf(t)===k).length;
    const heading=paths.get(plan)?.t||'';
    const topic=heading===plan.split('/').pop()?'':heading.replace(/^Wave\s*\d+(?:\.\d+)?\s*(?:详细规划|研发计划|计划)?[｜|：:（( ·—-]*/i,'').replace(/[）)]$/,'');
    const blocked=rows.filter(t=>t.norm==='BLOCKED');
    const focus=blocked[0]||rows.find(t=>!['DONE','SUPERSEDED'].includes(t.norm));
    const pending=rows.filter(t=>dirty.has(t.id)).length;
    const scopeCounts=scopes.map(([k,name])=>`<span>${name} <b>${sources[k]?sources[k].tasks.filter(t=>waveOf(t)===wave).length:'—'}</b></span>`).join('');
    const chips=['ALL',...states.filter(k=>counts(k)||k==='DONE')];
    return `<section class="wb-summary">
      <div class="wb-progress">
        <div class="wb-title"><select aria-label="选择研发批次" data-wb-wave>
          ${[...new Set([...(waves.includes(wave)?[]:[wave]),...waves])].map(w=>`<option value="${esc(w)}" ${w===wave?'selected':''}>${esc(waveName(w))}</option>`).join('')}
        </select>${wave===current?'<span class="wb-current">当前批次</span>':`<button data-wb-current>回到 ${esc(waveName(current))}</button>`}
        <span class="wb-count">${total?'登记 '+total+' 项':'未登记'}${pending?' · 台账未提交 '+pending+' 项':''}</span></div>
        <h2>${esc(topic||(!total?'本视角暂无该批任务':waveName(wave)+' 任务进展'))}</h2>
        <div class="wb-meter"><div class="wb-track" aria-hidden="true">${['DONE','REVIEW','IN_PROGRESS','READY','BLOCKED','BACKLOG','UNKNOWN'].map(k=>counts(k)?`<i class="wb-${tones[k]||'gray'}" style="width:${100*counts(k)/Math.max(1,active)}%"></i>`:'').join('')}</div>
        <strong>已完成 ${done} / ${active}${total!==active?'（不含已替代）':''}</strong></div>
        <div class="wb-status" role="group" aria-label="按台账状态筛选">${chips.map(k=>`<button data-wb-status="${k}" class="wb-${tones[k]||'gray'}" aria-pressed="${status===k}">${k==='ALL'?'':'<i></i>'}${esc(statusName(k))} <b>${k==='ALL'?total:counts(k)}</b></button>`).join('')}</div>
      </div>
      <div class="wb-handoff">
        <div class="wb-line"><b>${blocked.length?'优先关注':focus?'待跟进':'交付记录'}</b>
          <button data-wb-reports>${icon('fileText')}验收与复审 · ${reports.length} ${icon('right')}</button></div>
        ${focus?`<button class="wb-focus" data-task="${esc(focus.id)}"><span class="wb-${tones[stateOf(focus)]||'gray'}">${esc(statusName(stateOf(focus)))}</span>
          <b>${esc(focus.t)}</b>${icon('right')}</button>`:`<p>${total?'本批没有在途任务，验收与发布以记录为准。':'可切换视角或查看分支交付对比。'}</p>`}
        <div class="wb-line wb-cross"><div>${scopeCounts}</div>
          <button data-wb-compare>分支交付对比 ${icon('arrow')}</button></div>
      </div></section>`;
  }
  function card(t){
    const state=stateOf(t);
    const evid=(t.ev||[]).filter(([p])=>p.startsWith('planning/progress/')).length;
    const hint=t.notExecuted?'含未执行项':t.reportMissing?'报告未收录':evid?'资料 '+evid:'';
    const deps=t.requires?.length;
    return `<button class="wb-card wb-${tones[state]||'gray'}" data-task="${esc(t.id)}">
      <span class="wb-id"><code>${esc(t.id)}</code><span>${esc(t.priority||'')}</span></span>
      <strong>${esc(t.t)}</strong>
      <span class="wb-meta"><span class="wb-tag">${esc(state==='UNKNOWN'?t.status:statusName(state))}</span>
        <span>${esc(roleName(t.owner))}</span>
        ${dirty.has(t.id)?'<span class="wb-dirty">未提交</span>':''}</span>
      ${deps||hint?`<span class="wb-tail">${deps?`<span>${icon('layers')}前置 ${deps}</span>`:''}
        ${hint?`<span class="${t.notExecuted||t.reportMissing?'wb-warn':''}">${icon('file')}${hint}</span>`:''}</span>`:''}</button>`;
  }

  function refresh(){
    const q=term.trim().toLowerCase();
    const shown=rows.filter(t=>(status==='ALL'||stateOf(t)===status)&&(!role||role===t.owner)
      &&(!qa||qaIds.has(t.id))&&(!q||(t.id+' '+t.t+' '+roleName(t.owner)).toLowerCase().includes(q)));
    for(const b of el.querySelectorAll('[data-wb-status]'))b.setAttribute('aria-pressed',String(status===b.dataset.wbStatus));
    for(const b of el.querySelectorAll('[data-wb-mode]'))b.setAttribute('aria-pressed',String(mode===b.dataset.wbMode));
    find('[data-wb-qa]').setAttribute('aria-pressed',String(qa));
    find('[data-wb-count]').textContent=`显示 ${shown.length} / ${rows.length} 项`;
    find('[data-wb-clear]').hidden=!(role||term||qa||status!=='ALL');
    const groups=mode==='role'?[
      ['后端研发','blue',t=>t.owner==='backend'],
      ['前端研发','purple',t=>t.owner==='frontend'],
      ['测试验收','teal',t=>t.owner==='qa'],
      ['统筹与集成','indigo',t=>['orchestrator','integration'].includes(t.owner)],
      ...[...new Set(shown.map(t=>t.owner))].filter(k=>!['backend','frontend','qa','orchestrator','integration'].includes(k))
        .map(k=>[roleName(k),'indigo',t=>t.owner===k])
    ]:states.map(k=>[statusName(k),tones[k]||'gray',t=>stateOf(t)===k]);
    const lanes=groups.map(([name,tone,test])=>[name,tone,shown.filter(test)]).filter(([, ,ts])=>ts.length);
    const target=find('.wb-lanes');
    const balance=lanes.length===2?lanes[0][2].length/lanes[1][2].length:1;
    target.dataset.balance=balance<0.4?'right':balance>2.5?'left':'equal';
    target.style.setProperty('--columns',Math.max(1,Math.min(lanes.length,4)));
    target.innerHTML=lanes.map(([name,tone,list])=>`<section class="wb-lane wb-${tone}">
      <h3><i></i>${esc(name)} <span>${list.length}</span></h3>
      <div class="wb-cards">${list.map(card).join('')}</div></section>`).join('')||
      `<div class="wb-empty">${rows.length?'没有符合这些条件的任务。':`${esc(waveName(wave))} 在本视角的台账中没有记录。`}
      ${rows.length?'<button data-wb-clear>清除筛选</button>':wave!==current?`<button data-wb-current>查看 ${esc(waveName(current))}</button>`:''}</div>`;
  }
  function draw(){
    rows=waveRows();
    reports=resources();
    const roles=[...new Set(rows.map(t=>t.owner).filter(Boolean))];
    if(!roles.includes(role))role='';
    if(status!=='ALL'&&!rows.some(t=>stateOf(t)===status))status='ALL';
    el.innerHTML=`<div class="ov-wrap">
      <div class="wb-head"><h1>Wave 研发看板</h1>
        <div class="wb-head-actions">
          <button data-tab="${WAVE}">${icon('flag')}14 步指引</button>
          <div class="wb-source" role="group" aria-label="看板视角">${scopes.map(([k,name])=>`<button data-wb-source="${k}" aria-pressed="${scope===k}" ${sources[k]?'':'disabled'}>${name}</button>`).join('')}</div>
        </div>
      </div>
      ${summary()}
      <div class="wb-tools">
        <div class="wb-mode" role="group" aria-label="任务分组"><button data-wb-mode="role">按岗位</button><button data-wb-mode="status">按状态</button></div>
        <span data-wb-count aria-live="polite"></span>
        <button data-wb-clear hidden>重置筛选</button>
        <div class="wb-filters">
          <button data-wb-qa>待核验 ${rows.filter(t=>qaIds.has(t.id)).length}</button>
          <select aria-label="筛选岗位" data-wb-role><option value="">全部岗位</option>
            ${roles.map(r=>`<option value="${esc(r)}" ${role===r?'selected':''}>${esc(roleName(r))}</option>`).join('')}
          </select>
          <input type="search" data-wb-find placeholder="搜索任务编号、标题" aria-label="搜索本批任务" value="${esc(term)}">
        </div>
      </div>
      <div class="wb-lanes"></div>
      <div class="wb-foot">${esc(sourceName+' · '+data.phase+' · '+data.branch)} · ${esc(data.head)} · 台账 ${esc(data.state?.UPDATED_AT||'日期未知')}　<span data-audit-health>${lanReadOnly?'局域网只读快照':'只读看板'}</span>
        <button data-audit>数据自检中心 ${icon('right')}</button></div>
    </div>`;
    refresh();
    delivery.refreshHealth();
  }
  function clear(){
    status='ALL';qa=false;role='';term='';
  }
  function selectWave(next){
    wave=next;
    pinned=wave!==current;
    clear();
    draw();
    setHash();
    el.scrollTop=0;
    find('[data-wb-wave]').focus({preventScroll:true});
  }
  el.addEventListener('click',e=>{
    const btn=e.target.closest('button');
    if(!btn)return;
    const d=btn.dataset;
    if(d.wbSource){
      if(d.wbSource===scope)return;
      const url=new URL(location.href);
      url.searchParams.set('view',d.wbSource);
      url.hash=hash();
      location.assign(url.href);
      return;
    }
    if('wbCurrent' in d)return selectWave(current);
    if('wbReports' in d)return openReports();
    if('wbCompare' in d)return delivery.compare(wave);
    if('wbClear' in d){
      clear();
      find('[data-wb-find]').value='';
      find('[data-wb-role]').value='';
    }else if(d.wbStatus)status=status===d.wbStatus?'ALL':d.wbStatus;
    else if(d.wbMode)mode=d.wbMode;
    else if('wbQa' in d)qa=!qa;
    else if('tab' in d)return; // handled by the global tab switcher
    else return handle(e);
    refresh();
  });
  el.addEventListener('change',e=>{
    if(e.target.matches('[data-wb-wave]'))selectWave(e.target.value);
    if(e.target.matches('[data-wb-role]')){role=e.target.value;refresh()}
  });
  el.addEventListener('input',e=>{
    if(e.target.matches('[data-wb-find]')){term=e.target.value;refresh()}
  });
  return {
    el,
    activate(){
      if(!el.children.length)draw();
      setHash();
    },
    snapshot:()=>({wave:pinned?wave:null,mode,status,role,qa,term,top:el.scrollTop}),
    restore(s){
      if(!s)return;
      pinned=allWaves.has(s.wave);
      wave=pinned?s.wave:current;
      mode=s.mode==='status'?'status':'role';
      status=states.includes(s.status)?s.status:'ALL';
      term=String(s.term||'');role=s.role||'';qa=!!s.qa;
      draw();
      if(!el.hidden)setHash();
      el.scrollTop=Number(s.top)||0;
    }
  };
}

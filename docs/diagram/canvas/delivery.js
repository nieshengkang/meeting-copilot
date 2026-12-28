// Cross-view checks use only the snapshots already embedded in this page.
function createDelivery({data,items,scope,scopeLabel,esc,icon,open,dialog,taskRows,fileRows,github,ciText}) {
  const primary = scope==='latest' || !sources.local ? 'latest' : 'local';
  const keys = [primary,'develop','main'];
  const names = [primary==='latest'?'最新版本':'本地研发','develop','main'];
  const views = keys.map(k=>sources[k]);
  const available = views.map(v=>Array.isArray(v?.tasks));
  const remote = data.remote;
  const audit = data.audit || {};
  const delta = sources[primary].audit?.ledgerDelta;
  const added = new Set(delta?.added);
  const edited = new Set(delta?.edited);
  const deleted = new Set(delta?.removed);
  const maps = views.map(v=>new Map((v?.tasks || []).map(t=>[t.id,t])));
  const states = t=>t?.status || '';
  const rows = [...new Set([...maps.flatMap(m=>[...m.keys()]), ...deleted])].map(id=>{
    const ts = maps.map(m=>m.get(id));
    const first = ts.find(Boolean);
    const dirty = added.has(id)?'新增':edited.has(id)?'修改':deleted.has(id)?'删除':'';
    const diff = (a,b)=>available[a] && available[b] && states(ts[a])!==states(ts[b]);
    const risk = ts.some(t=>t?.status==='BLOCKED');
    return {id,ts,dirty,first,risk,ld:diff(0,1),dm:diff(1,2)};
  }).sort((a,b)=>Number(b.risk)-Number(a.risk) || Number(b.first?.wave||0)-Number(a.first?.wave||0) || a.id.localeCompare(b.id));
  const different = r=>r.ld || r.dm;
  const count = (a,b,key)=>available[a] && available[b] ? rows.filter(r=>r[key]).length : '—';
  const mapped = new Set(data.config.features.flatMap(f=>[...(f.taskIds||[]),...(f.cells||[]).flatMap(c=>c.tasks||[])]));
  const byWave = (a,b)=>Number(b.wave||0)-Number(a.wave||0);
  const direct = new Set(data.config.features.flatMap(f=>f.taskIds||[]));
  const stageOnly = items.filter(t=>!t.cand && mapped.has(t.id) && !direct.has(t.id)).sort(byWave);
  const unlinked = items.filter(t=>!t.cand && !mapped.has(t.id)).sort(byWave);
  const drift = Object.entries(data.evidenceMeta||{}).filter(([,m])=>m.missing || m.fingerprintChanged);
  const missing = items.filter(t=>!t.cand && t.reportMissing);
  const unknown = items.filter(t=>!t.cand && !data.statusMeta[t.norm]);
  const untested = items.filter(t=>!t.cand && t.notExecuted).sort(byWave);
  const openQA = items.filter(t=>!t.cand && !['DONE','SUPERSEDED'].includes(t.norm) &&
    (t.owner==='qa' || t.notExecuted || t.norm==='BLOCKED')).sort(byWave);
  const versionSources = [audit.package,audit.projectVersion,remote?.[scope]?.tag].filter(Boolean).map(s=>s.toUpperCase());
  const conflict = new Set(versionSources).size>1;
  const namesMissing = audit.missingFields || [];
  const orphans = audit.orphanCards || [];
  const title = '数据自检中心 · '+scopeLabel;
  const groups = [
    ['fields','工作状态',namesMissing.length, namesMissing.length ? '缺少 '+namesMissing.join('、') : '项目、阶段、状态、下一步和日期'],
    ['version','版本来源',conflict || !audit.package, conflict?'版本记录不一致':audit.package ? '桌面包 '+audit.package : '包版本缺失或格式异常'],
    ['cards','任务登记',orphans.length+unknown.length,`任务卡未登记 ${orphans.length} · 未识别状态 ${unknown.length}`],
    ['map','功能地图',unlinked.length+stageOnly.length,`未关联 ${unlinked.length} 项 · 其中当前批次 ${unlinked.filter(t=>String(t.wave)===String(data.waveProgress?.wave)).length} 项`],
    ['evidence','证据文件',drift.length+missing.length,`指纹变化 ${drift.filter(([,m])=>!m.missing).length} · 文件缺失 ${drift.filter(([,m])=>m.missing).length} · 报告未收录 ${missing.length} 项`],
    ['tests','验收范围',openQA.length,`待核对 ${openQA.length} 项 · 其中报告含未执行项 ${openQA.filter(t=>t.notExecuted).length} 项`]
  ];
  const age = s => (Date.now()-Date.parse(String(s).replace(' ','T')+'+08:00'))/1000;
  let pulse = null;
  function health() {
    const last = pulse?.lastSuccess || remote?.generated;
    if (pulse?.fingerprint && pulse.fingerprint!==bundle.rev) return ['已有更新 · 关闭弹窗后刷新',true];
    if (pulse?.error) return ['同步异常 · 保留上次快照',true];
    if (pulse?.active===false || pulse?.watching===false) return ['同步已停止',true];
    if (pulse?.localChecked && age(pulse.localChecked)>60) return ['本地检查超时',true];
    if (!available.every(Boolean) || !last) return ['远端待同步',true];
    if (lanReadOnly && !pulse) return ['仅显示生成时快照',false];
    if (!Number.isFinite(age(last))) return ['检查时间未知',true];
    if (age(last) > (data.syncConfig?.staleSeconds || 360)) return ['远端检查超时',true];
    return [pulse?'同步正常':'快照模式',false];
  }
  function setPulse(info) {
    pulse=info;
    const [text,warn]=health();
    document.querySelectorAll('[data-audit-health]').forEach(el=>{
      el.textContent=text;
      el.classList.toggle('warn',warn);
    });
    for (const el of document.querySelectorAll('[data-last-success]')) el.textContent=pulse?.lastSuccess||remote?.generated||'未知';
  }
  function strip() {
    return `<div class="dv-strip">
      <button data-audit>${icon('shield')}<b>数据自检中心</b><span class="dv-hint">${conflict||namesMissing.length||!audit.package?'状态或版本需核对':`未关联 ${unlinked.length} · 证据变化或缺失 ${drift.length}`}</span>${icon('right')}</button>
      <button data-branch-diff>${icon('layers')}<b>分支交付对比</b><span class="dv-hint">本地 ↔ develop ${count(0,1,'ld')} 项　develop ↔ main ${count(1,2,'dm')} 项</span>${icon('right')}</button>
      </div>`;
  }
  const healthText=()=>`<span data-audit-health class="dv-health ${health()[1]?'warn':''}">${health()[0]}</span>`;
  function selfCheck() {
    open(title,`<section class="dv">
      <div class="dv-call"><strong>${healthText()}　${groups.filter(g=>g[2]).length} 类待核对</strong>
      <small>页面生成 ${esc(bundle.time)} · 远端${lanReadOnly?'快照':'成功'} <span data-last-success>${esc(pulse?.lastSuccess||remote?.generated||'未知')}</span> · 北京时间</small></div>
      <div class="dv-checks">${groups.map(([id,name,n,note])=>`<button data-inspect="${id}">
        <span class="dv-dot ${n?'warn':''}">${icon(n?'alert':'check')}</span><b>${name}</b>
        <span>${esc(note)}</span>${icon('right')}</button>`).join('')}</div>
      <small>按当前视角核对。未关联、文件变化和未执行项都需要复核，不计作测试失败。</small>
      <div class="ov-links"><button data-branch-diff>分支交付对比 ${icon('arrow')}</button></div>
    </section>`);
  }
  function inspected(id) {
    const group=groups.find(g=>g[0]===id);
    if(!group)return;
    const fieldNames={PROJECT:'项目',CURRENT_PHASE:'当前阶段',CURRENT_STATUS:'当前状态',NEXT_PHASE:'下一步',UPDATED_AT:'台账日期'};
    const ws=fileRows([['项目状态','WORK_STATE.md']]);
    let body='';
    if(id==='fields') body=`<p>${esc(group[3])}</p>`+(lanReadOnly?`<p>${esc(data.summary)} · 状态原文仅在主机查看。</p>`:
      Object.entries(fieldNames).map(([key,name])=>`<h3>${name}</h3><p>${esc(data.state[key]||'未识别')}</p>`).join(''))+ws;
    if(id==='version') body=`<p>首页优先采用本视角的桌面包版本，其次为项目名称中的版本，再次为当前提交的标签。历史基线不参与回退。</p>
      <dl class="ov-kv"><dt>桌面包</dt><dd>${esc(audit.package||'未识别')}</dd><dt>项目名称</dt><dd>${esc(audit.projectVersion||'未注明版本')}</dd>
      <dt>提交标签</dt><dd>${scope==='local'?'本地未查询':esc(remote?.[scope]?.tag||'未检测到')}</dd>
      <dt>当前批次</dt><dd>${data.waveProgress?.wave?'Wave '+esc(data.waveProgress.wave):'未知'}</dd></dl>
      ${fileRows([['桌面包','frontend/package.json']])}${ws}`;
    if(id==='cards') body=`<p>核对 planning/issues 目录中带任务编号的卡片与主台账。候选卡片不会自动计入任务。</p>
      ${fileRows(orphans.map(p=>['主台账未登记',p]))}${taskRows(unknown)}${fileRows([['任务主台账','planning/ISSUE_CATALOG.csv']])}`;
    if(id==='map'){
      const waves=[...new Set(unlinked.map(t=>t.wave))];
      body='<p>以下任务未出现在功能总表或任何阶段清单中，按所属批次排列。</p>'+waves.map((w,i)=>{
        const list=unlinked.filter(t=>t.wave===w);
        return `<details class="dv-fold" ${i===0?'open':''}><summary>${w?'Wave '+esc(w):'未分组'} · ${list.length} 项</summary>${taskRows(list)}</details>`;
      }).join('');
    }
    if(id==='map' && stageOnly.length) body+=`<details class="dv-fold"><summary>仅关联阶段 · ${stageOnly.length} 项（不计入未关联）</summary>${taskRows(stageOnly)}</details>`;
    if(id==='evidence') body=`<p>变更文件应复核原验收范围。缺失文件按快照路径定位，未收录的报告请核对任务台账。</p>`+
      drift.map(([p,m])=>m.missing?`<p>缺失 · ${esc(p)}</p>`:fileRows([['指纹变化',p]])||`<p>指纹变化 · ${esc(p)}</p>`).join('')+taskRows(missing);
    if(id==='tests') body=`<p>汇集未完成的 QA、阻塞任务及报告含未执行项的在途任务。报告仅检查台账明确引用的表格记录，离线验证无法证明真机或实云通过。</p>
      <h3>报告含 NOT_EXECUTED · 在途</h3>${taskRows(openQA.filter(t=>t.notExecuted))||'<p>未检出</p>'}
      <h3>其余在途 QA 与阻塞任务</h3>${taskRows(openQA.filter(t=>!t.notExecuted))||'<p>暂无</p>'}
      <details class="dv-fold"><summary>回看已完成或已替代任务的原始记录</summary>${taskRows(untested.filter(t=>!openQA.includes(t)))||'暂无'}</details>`;
    open(group[1]+' · '+scopeLabel,body);
  }

  const filters=[
    ['diff','有差异',different],['dirty','未提交',r=>!!r.dirty],
    ['ld','本地 ↔ develop',r=>r.ld],['dm','develop ↔ main',r=>r.dm],
    ['blocked','受阻',r=>r.risk],['review','评审中',r=>r.ts.some(t=>['REVIEW','IN_REVIEW','PLANNING_REVIEW'].includes(t?.status))],
    ['all','全部',()=>true]
  ];
  function uniqueCommits(){
    const logs=views.map(v=>new Map(Object.entries(v.history || {}).flatMap(([date,list])=>
      list.map(([short,subject,sha,time])=>[sha,{short,subject,date,time}]))));
    return [[0,1],[1,0],[1,2],[2,1]].map(([a,b])=>{
      const label=names[a]+' 有，'+names[b]+' 未见';
      if(!logs[a].size || !logs[b].size) return `<small>${label} · 历史缺失</small>`;
      const commits=[...logs[a]].filter(([sha])=>!logs[b].has(sha)).reverse();
      return `<details class="dv-commits"><summary>${label} · ${commits.length} 次提交</summary>
        ${commits.map(([,c])=>`<p><code>${esc(c.short)}</code>　${esc(c.date)} ${esc(c.time)} · ${esc(c.subject)}</p>`).join('')||'<small>当前快照未发现独有提交。</small>'}
      </details>`;
    }).join('');
  }
  function releaseCheck(){
    const main=remote?.main;
    const result={published:'正式 Release 已发布',prerelease:'预发布版本'}[main?.release];
    const release = main?.tag?esc(main.tag)+' · '+(result||'Release 未确认'):'当前 main 无已知标签';
    return `<div class="dv-releases">${['develop','main'].map(k=>`<button data-branch="${k}">${k} CI · ${esc(ciText[remote[k].ci]||'未知')} ${icon('right')}</button>`).join('')}
      <span>${release}</span></div>
      <details class="dv-fold"><summary>分支全量提交与发布核对</summary>
      <p>以下逐条对照快照中的完整提交号。历史不完整、压缩合并或挑选提交可能影响判断。</p>
      ${uniqueCommits()}
      <p>develop 已完成、main 尚未登记完成 · ${esc(rows.filter(r=>r.ts[1]?.status==='DONE'&&r.ts[2]?.status!=='DONE').map(r=>r.id).join('、')||'无')}</p>
      <p>develop 待裁决 ${sources.develop.blocks.length} 项 · main 受阻 ${sources.main.counts.BLOCKED||0} 项。签名、更新源、实测和发布授权须另查相应版本记录。</p>
      ${lanReadOnly?'':`<div class="branch-links">${github('compare/main...develop','GitHub Diff')}${github('actions','GitHub Actions')}${github('releases','GitHub Releases')}</div>`}
      </details>`;
  }
  function waveRows(wave){
    return wave===undefined?rows:rows.filter(r=>r.ts.some(t=>t && String(t.wave||'')===wave));
  }
  function compare(wave){
    const subset=waveRows(wave);
    const need=subset.filter(different);
    const init=wave!==undefined?'all':need.length?'diff':delta && rows.some(r=>r.dirty)?'dirty':'all';
    const complete=available.every(Boolean);
    const totals=views.map(v=>(v?.tasks||[]).filter(t=>wave===undefined||String(t.wave||'')===wave));
    const suffix=wave===undefined?'':wave?' · Wave '+esc(wave):' · 未分批';
    open('分支交付对比'+suffix,`<section class="dv dv-compare" ${wave===undefined?'':'data-dv-wave="'+esc(wave)+'"'}>
      <div class="dv-summary">${views.map((v,i)=>`<div><b>${names[i]}</b>
        <strong>${available[i]?`${totals[i].filter(t=>t.status==='DONE').length} <em>/ ${totals[i].length}</em>`:'—'}</strong>
        <small>${available[i]?esc(v.head)+'<i> · </i><span>已完成 / 登记</span>':'等待同步'}</small></div>`).join('')}</div>
      <div class="dv-message">${healthText()} · ${complete?`三端台账差异 ${need.length} 项`:'缺少快照，暂不判断三端差异'} · ${delta?`本地台账未提交 ${subset.filter(r=>r.dirty).length} 项`:'本地 HEAD 未知'}</div>
      ${complete&&remote?releaseCheck():''}
      <div class="dv-filter">${filters.map(([k,label,test])=>{
        const disabled=k==='dirty'?!delta:!complete&&['ld','dm','diff'].includes(k);
        return `<button data-dv-filter="${k}" aria-pressed="${k===init}" ${disabled?'disabled':''}>${label} ${disabled?'—':subset.filter(test).length}</button>`;
      }).join('')}</div>
      <div class="dv-tools"><input type="search" data-dv-find aria-label="搜索任务编号或标题" placeholder="搜索任务编号、标题或 Wave 23"><small aria-live="polite" data-dv-count></small></div>
      <div class="dv-grid dv-heading"><b>任务与本地改动</b><b>本地</b><b>develop</b><b>main</b></div>
      <div data-dv-rows></div>
      <small>按任务编号比较登记与状态。未提交按本地台账与 HEAD 逐行核对，未登记不代表代码未合入。主分支标签、CI 和 Release 各自取证。</small>
    </section>`);
    renderRows();
  }
  function renderRows(){
    const input=dialog.querySelector('[data-dv-find]');
    if(!input)return;
    const q=input.value.toLowerCase().replace(/\s/g,'');
    input.setAttribute('value',input.value);
    const key=dialog.querySelector('[data-dv-filter][aria-pressed=true]').dataset.dvFilter;
    const test=filters.find(f=>f[0]===key)[2];
    const selected=waveRows(input.closest('.dv-compare').dataset.dvWave).filter(r=>test(r) && [r.id,...r.ts.map(t=>t && ('Wave'+t.wave+' '+t.t))]
      .some(s=>s && s.toLowerCase().replace(/\s/g,'').includes(q)));
    dialog.querySelector('[data-dv-count]').textContent=selected.length+' 项';
    dialog.querySelector('[data-dv-rows]').innerHTML=selected.map(({id,ts,first,dirty})=>{
      const badges=ts.map((t,i)=>!available[i]?'<span>未知</span>':!t?'<span class="dv-none">未登记</span>':
        `<span><i class="dv-status" data-state="${esc(t.status)}">${esc(t.label||t.status)}</i></span>`).join('');
      return `<button class="dv-grid" data-dv-task="${esc(id)}"><span><b>${esc(first?.t||id)}</b>
        <small>${esc(id)} ${dirty?`<em>未提交 · ${dirty}</em>`:''}</small></span>${badges}</button>`;
    }).join('')||'<p class="dv-empty">当前筛选没有匹配任务</p>';
  }
  function detail(id){
    const row=rows.find(r=>r.id===id);
    if(!row)return;
    const local=items.find(t=>t.id===id);
    const records=row.ts.map((t,i)=>`<div class="dv-record"><b>${names[i]}</b>
      <span>${!available[i]?'快照未知':!t?'未登记':`${esc(t.label||t.status)} · ${esc(t.t)}${t.notExecuted?' · 报告含未执行项':''}`}</span>
      ${t && keys[i]!==scope?`<button data-dv-switch="${keys[i]}" data-id="${esc(id)}">查看此视角 ${icon('right')}</button>`:''}</div>`).join('');
    open(id+' · 交付记录',`<div class="dv">${row.dirty?`<p>本地台账相对 HEAD 未提交 · ${row.dirty}</p>`:''}${records}
      ${local?`<h3>${scopeLabel} · 任务及验收依据</h3>${taskRows([local])}${fileRows(local.ev.filter(([p])=>p.startsWith('planning/progress/')).map(([p])=>['验收资料',p]))}`:''}</div>`);
  }
  function handle(button){
    const d=button.dataset;
    if('audit' in d) selfCheck();
    else if(d.inspect) inspected(d.inspect);
    else if('branchDiff' in d) compare();
    else if(d.dvFilter){
      dialog.querySelectorAll('[data-dv-filter]').forEach(el=>el.setAttribute('aria-pressed',String(el===button)));
      renderRows();
    } else if(d.dvTask)detail(d.dvTask);
    else if(d.dvSwitch){
      const url=new URL(location.href);
      url.searchParams.set('view',d.dvSwitch);
      url.searchParams.set('deliveryTask',d.id);
      location.assign(url.href);
    } else return false;
    return true;
  }
  const navURL=new URL(location.href);
  const selectedId=navURL.searchParams.get('deliveryTask');
  if(selectedId){
    navURL.searchParams.delete('deliveryTask');
    history.replaceState(history.state,'',navURL);
    queueMicrotask(()=>{compare();detail(selectedId)});
  }
  dialog.addEventListener('input',e=>{if(e.target.matches('[data-dv-find]'))renderRows()});
  return {strip,handle,setPulse,openQA,compare,refreshHealth:()=>setPulse(pulse)};
}

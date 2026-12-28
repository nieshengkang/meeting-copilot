// Read-only lenses on the selected tree. Only materialize the active view.
function createStudio({data,items,scope,scopeLabel,esc,icon,open,fileRows,taskRows,handle,delivery,featureMap,github,ciText}) {
  const el=document.createElement('main');
  el.id='studio';
  el.hidden=true;
  el.setAttribute('aria-label','研发中心');
  const tabs=[
    ['features','功能地图 2.0'],['quality','质量验收'],['versions','版本发布'],
    ['impact','代码影响'],['reports','日报周报'],['decisions','CTO 决策']
  ];
  const sections=new Set(tabs.map(([id])=>id));
  const info=data.studio||{};
  const files=data.files||[];
  const paths=files.map(f=>f.path);
  const index=new Map(paths.map((p,i)=>[p,i]));
  const existing=list=>[...new Set(list.filter(p=>index.has(p)))];
  const base=p=>p.split('/').pop();
  const renderPaths=ps=>fileRows(existing(ps).map(p=>[base(p),p]));
  const issues=new Map(items.map(t=>[t.id,t]));
  const official=items.filter(t=>!t.cand);
  const pending=t=>!t.cand&&!['DONE','SUPERSEDED'].includes(t.norm);
  const blocked=official.filter(t=>t.norm==='BLOCKED');
  const review=official.filter(t=>t.norm==='REVIEW');
  const untested=official.filter(t=>t.notExecuted);
  const tests=new Set(info.tests||paths.filter(p=>/(?:^|\/)(?:tests?|e2e|integration_test)\/|_test\.|\.test\.|\/test_/i.test(p)));
  const reports=Object.entries(info.reports||{}).filter(([p])=>index.has(p));
  const decisions=(info.decisions||[]).slice().reverse();
  const isPending=x=>['OPEN','PARTIAL'].includes(x.status);
  const undecided=info.decisions?decisions.filter(isPending).length:(data.blocks||[]).length;
  const days=data.dashboard?.days||[];
  const main=data.remote?.main;
  const features=featureMap.evaluated.map(({feature:f,cells},i)=>{
    const ts=f.taskIds.map(id=>issues.get(id)).filter(Boolean);
    const direct=existing([...(f.keyFiles||[]),...f.cells.flatMap(c=>c.docs||[])].map(d=>d[1]));
    const similar=existing(info.related?.[f.id]||[]).filter(p=>!direct.includes(p));
    const evidence=existing([...direct,...ts.flatMap(t=>(t.ev||[]).map(row=>row[0]))]).filter(p=>p.startsWith('planning/progress/'));
    const active=ts.filter(t=>!t.cand&&t.norm!=='SUPERSEDED');
    const check=cells.filter(c=>c.needsRecheck).length;
    return {f,i,cells,ts,direct,similar,evidence,active,check,stuck:ts.some(t=>t.norm==='BLOCKED')||cells.some(c=>c.tone==='block'),
      testPaths:[...direct,...similar].filter(p=>tests.has(p)),done:active.filter(t=>t.norm==='DONE').length};
  });
  const linked=new Set(features.flatMap(x=>x.ts.map(t=>t.id)));
  const unlinked=official.filter(t=>!linked.has(t.id));
  const localFiles=files.filter(f=>f.local);
  const drift=Object.values(data.evidenceMeta||{}).filter(m=>m.missing||m.fingerprintChanged);
  const access=lanReadOnly?'<p class="st-note">只读分享 · 完整验收资料、裁决原文和授权范围请在主机查看。</p>':'';
  const empty=s=>`<div class="st-empty">${esc(s)}</div>`;
  const caption=s=>`<p class="st-note">${esc(s)}</p>`;
  const action=(name,label)=>`<button class="st-link" data-st-action="${esc(name)}">${esc(label)} ${icon('right')}</button>`;
  const cards=list=>`<div class="st-stats">${list.map(([name,val,note,id])=>{
    const tag=id?'button':'div';
    return `<${tag} ${id?'data-st-action="'+esc(id)+'"':''}><span>${esc(name)}${id?icon('right'):''}</span><b>${esc(String(val))}</b><small>${esc(note)}</small></${tag}>`;
  }).join('')}</div>`;
  const start=location.hash.split('/')[1];
  let section=sections.has(start)?start:'features', term='', filter='all',limit=20;
  let period='day',date=days.at(-1)||'',chosen='',markdown='';
  const find=sel=>el.querySelector(sel);
  const matches=(...values)=>!term.trim()||values.join(' ').toLowerCase().includes(term.trim().toLowerCase());
  const more=n=>n>limit?`<button class="st-more" data-st-action="more">再显示 ${Math.min(20,n-limit)} 条 · 剩余 ${n-limit}</button>`:'';
  const tools=(options,placeholder)=>`<div class="st-tools"><div class="st-options">${options.map(([key,name])=>
    `<button data-st-filter="${esc(key)}" aria-pressed="${key===filter}">${esc(name)}</button>`).join('')}</div>
    <label>${icon('search')}<input type="search" data-st-find autocomplete="off" value="${esc(term)}" aria-label="${esc(placeholder)}" placeholder="${esc(placeholder)}"></label></div>`;
  const page=(title,subtitle,right='')=>`<div class="st-head"><div><h2>${esc(title)}</h2><p>${esc(subtitle)}</p></div>${right}</div>`;
  const panel=(title,content)=>`<section class="st-panel"><h3>${esc(title)}</h3>${content}</section>`;
  const papers=(ps,label)=>ps.length?`<h3>${label} · ${ps.length}</h3>${renderPaths(ps)}`:'';
  function featurePage(){
    return page('功能地图 2.0','从需求追到代码、任务和验收资料。点阶段查看判定依据。','<button data-guide>判定口径与图例</button>')+
      cards([['功能分组',features.length,'同一任务可关联多组'],['已关联正式任务',(official.length-unlinked.length)+' / '+official.length,'任务编号去重','linked'],
        ['待关联',unlinked.length,'新任务自动进入此处','inbox'],['待复核阶段',featureMap.recheckTotal,'证据或基线发生变化','recheck']])+
      tools([['all','全部'],['pending','在途'],['stuck','有阻断'],['check','待复核'],['inbox','待关联 '+unlinked.length]],'搜功能、任务编号、文件名')+
      '<div data-st-results></div>';
  }
  function featureList(){
    if(filter==='inbox'){
      const ts=unlinked.filter(t=>matches(t.id,t.t,t.owner));
      return panel('待关联任务',caption('标题匹配仅作建议。可在任务台账的可选 feature_id 列或地图配置中登记正式归属。')+
        (ts.map(t=>taskRows([t])+caption('建议分组 · '+(features.filter(x=>info.suggestions?.[t.id]?.includes(x.f.id)).map(x=>x.f.name).join('、')||'待人工归类'))).join('')||empty('没有匹配的待关联任务')));
    }
    if(!features.length)return empty('这个视角尚无正式任务，未生成阶段结论。');
    const list=features.filter(x=>(filter==='all'||(filter==='pending'?x.active.some(pending):x[filter]))&&
      matches(x.f.name,x.f.summary,x.f.id,...x.ts.flatMap(t=>[t.id,t.t]),...x.direct,...x.similar,...x.evidence));
    const html=list.map(({f,i,cells,ts,active,check,stuck,testPaths,evidence,done})=>{
      const n=ts.filter(t=>t.cand).length;
      return `<article class="st-feature">
        <div class="st-line"><button data-topic="${i}" class="st-title">${esc(f.name)} ${icon('right')}</button>
          <span class="st-tag" data-tone="${stuck?'block':check?'review':'normal'}">${stuck?'有阻断':check?check+' 项待复核':'在途 '+active.filter(pending).length}</span></div>
        <p>${esc(f.summary)}</p>
        <div class="st-cells">${cells.map((c,j)=>`<button data-stage="${i}-${j}" data-tone="${esc(c.tone)}" title="${esc(data.config.stages[j])}">
          <small>${esc(data.config.stages[j].split(' / ')[0])}</small>${esc(c.text)}</button>`).join('')}</div>
        <div class="st-line"><span>已完成 ${done} / ${active.length}${n?' · 候选 '+n:''}　测试线索 ${testPaths.length}　资料 ${evidence.length}</span>${action('feature-'+i,'追溯关联')}</div>
      </article>`;
    }).join('');
    return (html?'<div class="st-grid">'+html+'</div>':empty('没有匹配的功能。可尝试更短的关键词或切换筛选。'))+
      caption('完成数按有效正式任务统计，排除已替代项。测试线索包括路径匹配，须核对实际覆盖范围。');
  }
  function trace(x){
    open(x.f.name+' · 追溯关联',`<p>${esc(x.f.summary)}</p><h3>登记任务 · ${x.ts.length}</h3>${taskRows(x.ts)||'<p>暂无登记</p>'}`+
      papers(x.direct.filter(p=>!x.evidence.includes(p)),'地图明确关联的文档与代码')+papers(x.evidence,'任务与阶段关联的归档资料')+
      papers(x.similar.filter(p=>tests.has(p)),'路径匹配的测试线索 · 待核实')+papers(x.similar.filter(p=>!tests.has(p)),'路径匹配的代码线索 · 待核实'));
  }
  function qualityPage(){
    return page('质量验收中心','按资料中提及的测试类型筛选。文件数不代表用例通过数，模拟结果与真机、实云分别核验。',action('tests','测试文件清单'))+
      cards([['验收相关资料',info.reports?reports.length:'—','按归档路径去重'],['待核验任务',delivery.openQA.length,'在途 QA、受阻或含未执行项','qa'],
        ['含未执行记录',untested.length,'台账关联报告明确标注','untested'],['证据变化或缺失',drift.length,'按基线文件核对','evidence']])+
      (info.reports?tools([['all','全部'],...['单测','集成','E2E','模拟','真机','实云','未执行'].map(k=>[k,k+' '+reports.filter(([,tags])=>tags.includes(k)).length])],'搜归档路径、任务编号')+
      '<div data-st-results></div>':panel('待核验任务',taskRows(delivery.openQA)||empty('暂无列入的任务')));
  }
  function qualityList(){
    const list=reports.filter(([p,tags])=>(filter==='all'||tags.includes(filter))&&matches(p,...tags,...items.filter(t=>t.ev?.some(e=>e[0]===p)).map(t=>t.id)));
    return panel('报告索引 · '+list.length, list.slice(0,limit).map(([p,tags])=>
      `<button class="st-row" data-st-action="report-${index.get(p)}"><span><b>${esc(base(p))}</b><small>${esc(p.slice(18,p.lastIndexOf('/')))}</small></span>
      <span class="st-tags">${tags.map(t=>`<i class="st-tag" data-tone="${t==='未执行'?'block':''}">${t}</i>`).join('')||'未分类'}</span>${icon('right')}</button>`).join('')+more(list.length)||empty('没有符合筛选的报告'));
  }
  function reportDetail(p){
    const ts=items.filter(t=>t.ev?.some(e=>e[0]===p));
    open('验收资料 · '+base(p),`<p>文中提及 ${esc(info.reports[p].join('、')||'未分类')}。请打开原文核对执行环境与结果。</p>${renderPaths([p])}
      <h3>关联任务 · ${ts.length}</h3>${taskRows(ts)||'<p>尚未按任务编号关联。</p>'}`);
  }
  const releaseText=({published:'已正式发布',prerelease:'预发布'})[main?.release]||'未确认';
  const versionDocs=paths.filter(p=>/^(?:frontend\/(?:package\.json|pubspec\.yaml)|(?:.*\/)?(?:changelog|release_notes)\.md)$|(?:release|发版|版本发布|发布说明|安装包)[^/]*\.(?:md|ya?ml)$/i.test(p));
  function versionPage(){
    const tags=info.versions||[];
    const artifacts=main?.packages;
    const branches=['develop','main'].map(k=>{
      const b=data.remote?.[k];
      if(!b)return caption(k+' 暂无远端快照');
      return `<button class="st-row" data-branch="${k}"><span><b>${k} · ${esc(b.sha.slice(0,7))}</b><small>${esc(b.tag||'未发现版本标签')} ${b.pr?' · PR #'+esc(b.pr):''}</small></span>
        <span>CI ${esc(ciText[b.ci]||'未知')}</span>${icon('right')}</button>`;
    }).join('');
    const list=tags.map(([tag,day,sha])=>`<div class="st-row"><b>${lanReadOnly?esc(tag):github('releases/tag/'+encodeURIComponent(tag),tag)}</b><span>${esc(day)}</span><code>${esc(sha.slice(0,7))}</code></div>`).join('');
    return page('版本发布中心','版本取自当前视角，发布状态单独核对 main 对应提交。标签只表示 Git 记录。','<button data-branch-diff>分支交付对比</button>')+
      cards([['当前包版本',data.audit?.package||'—',scopeLabel+' · '+data.head],['可达版本标签',info.versions?tags.length:'—','按语义版本倒序'],
        ['main · Release',releaseText,main?.tag||'未发现已关联标签'],['安装包附件',artifacts?.length??'—',artifacts?'按 Release 文件名识别':'尚无可核对的附件清单']])+
      `<div class="st-split"><div>${panel('远端交付',branches+caption('CI 仅匹配当前提交。签名、安装与升级结果须另查验收证据。')+
        (artifacts||[]).map(a=>`<p>${esc(a)}</p>`).join('')+(lanReadOnly?'':'<div class="st-actions">'+github('releases','查看 Releases')+github('actions','查看 CI')+'</div>'))}
        ${panel('发布前核对 · '+scopeLabel,`<div class="st-actions">${action('blocked','受阻 '+blocked.length)}${action('qa','待核验 '+delivery.openQA.length)}${action('decisions','待裁决 '+undecided)}</div>`+
          caption('问题清单仅用于复核，发布授权以人工记录为准。')+action('versionDocs','清单与发布文档 · '+versionDocs.length))}</div>
        ${panel('版本历史 · '+scopeLabel,caption('轻量标签使用提交日期，附注标签使用创建日期。')+(list||empty(info.versions?'当前分支未发现可达的版本标签':'此快照未提供标签历史')))}</div>`;
  }
  const incoming=paths.map(()=>[]),outgoing=paths.map(()=>[]);
  for(const [a,b,type] of data.links||[]){
    if(!files[a]||!files[b]||a===b)continue;
    incoming[b].push([a,type]);
    outgoing[a].push([b,type]);
  }
  const codePath=p=>/\.(?:[jt]sx?|py|dart|kt|swift|[cm]js|sql|ps1)$/i.test(p);
  const rank=i=>(files[i].local?100000:0)+(codePath(paths[i])?10000:0)+incoming[i].length+outgoing[i].length;
  const order=paths.map((_,i)=>i).sort((i,j)=>rank(j)-rank(i));
  let impacted={};
  function impactPage(){
    return page('代码影响分析','选择文件追踪引用、受影响的模块和关联测试。依据静态引用，动态加载和运行时调用可能缺失。')+
      tools([['all','全部 '+files.length],...(scope==='local'?[['local','工作区变更 '+localFiles.length]]:[]),['code','代码'],['tests','测试'],['api','接口与契约']],'搜文件名或完整路径')+
      '<div data-st-results class="st-impact"></div>';
  }
  function impactList(){
    const list=order.filter(i=>(filter==='all'||(filter==='local'?files[i].local:filter==='code'?codePath(paths[i]):filter==='tests'?tests.has(paths[i]):/\/(?:04-api|api|contracts?|schemas?)\/|openapi/i.test(paths[i])))&&matches(paths[i],files[i].t));
    if(!list.length)return empty('没有匹配的文件');
    if(!list.includes(index.get(chosen)))chosen=paths[list[0]];
    const idx=index.get(chosen);
    const side=list.slice(0,limit).map(i=>`<button data-st-file="${i}" aria-pressed="${i===idx}"><b>${esc(base(paths[i]))}</b><small>${files[i].local?'变更 · ':''}${esc(paths[i])}</small></button>`).join('');
    // Reverse static imports only. Ignore document links in the transitive traversal.
    const seen=new Set([idx]),queue=[[idx,0]];
    for(const [i,depth] of queue){
      if(depth===3)continue;
      for(const [j,k] of incoming[i]){
        if(seen.has(j)||!['模块引用','代码依赖'].includes(k))continue;
        seen.add(j);
        queue.push([j,depth+1]);
      }
    }
    const affected=queue.slice(1).map(([i])=>paths[i]);
    const testHits=affected.filter(p=>tests.has(p));
    const indirect=queue.filter(([,depth])=>depth>1).map(([i])=>paths[i]);
    impacted={affected:indirect,regress:testHits};
    const related=features.filter(x=>x.direct.includes(chosen)||x.similar.includes(chosen));
    const jump=(label,entries)=>`<div class="st-refs"><h4>${label} · ${entries.length}</h4>${entries.map(([i,type])=>`<button data-st-jump="${i}"><span>${esc(paths[i])}</span><small>${esc(type)}</small></button>`).join('')||caption('未检出静态引用')}</div>`;
    return `<div class="st-files"><h3>匹配文件 · ${list.length}</h3>${side}${more(list.length)}</div>
      <section class="st-panel"><div class="st-line"><h3>${esc(base(chosen))}</h3><button data-relation="${idx}">关系图 ${icon('arrow')}</button></div>
        ${renderPaths([chosen])}
        <div class="st-actions">${action('affected','间接影响 '+indirect.length)}${action('regress','关联测试 '+testHits.length)}</div>
        ${caption('沿反向导入最多追溯 3 层。测试列表供回归选取，未执行测试。')}
        <div class="st-actions">${related.map(x=>action('feature-'+x.i,(x.direct.includes(chosen)?'关联 · ':'线索 · ')+x.f.name)).join('')||caption('尚未关联到功能')}</div>
        ${jump('谁引用了它',incoming[idx])}${jump('它引用了谁',outgoing[idx])}</section>`;
  }
  function reportsPage(){
    if(!days.length)return empty('没有可用的历史日期');
    const end=days.indexOf(date);
    const offset=period==='day'?0:(new Date(date+'T00:00:00Z').getUTCDay()+6)%7;
    const start=Math.max(0,end-offset);
    const range=days.slice(start,end+1);
    const done=data.dashboard.done;
    const before=done[start-1],after=done[end];
    const delta=Number.isInteger(before)&&Number.isInteger(after)?(after-before>=0?'+':'')+(after-before):'未知';
    const commits=range.flatMap(day=>(data.history?.[day]||[]).map(row=>[day,...row]));
    const archive=reports.filter(([p])=>range.includes(p.split('/')[2]));
    const type=period==='day'?'日报':'周报';
    const title=data.config.project.name+' · 研发'+type;
    const span=range.length===1?date:range[0]+' 至 '+date;
    const changes=data.audit?.ledgerDelta;
    const transitions=data.dashboard.transitions;
    const moves=range.flatMap(day=>(transitions?.[day]||[]).map(([id,from,to])=>
      '- '+day+' · '+id+' · '+(from??'未登记')+' → '+(to??'移出正式台账')));
    const transitionLines=transitions?['','## 逐日台账变化','',
      '逐日对比日末状态。缺少可比记录的日期跳过，同一天内的中间过程未计入。','',
      ...(moves.length?moves:['- 未检出可核对的状态变化。'])]:[];
    const lines=['# '+title,'',scopeLabel+' · '+span+'（北京时间）'+(end<offset?' · 仅含可用日期':''),'',
      '## 区间进展','', '- Git 提交 '+commits.length+' 次，含合并 '+commits.filter(row=>row[5]).length+' 次。',
      '- 已完成任务净变化 '+delta+'，期末已完成 '+(after??'未知')+' 项。'+(scope==='local'&&end===days.length-1?'本日期末包含工作区台账。':''),
      '- 验收相关资料 '+(info.reports?archive.length+' 份。':'清单不可用。'),'',
      ...commits.map(([day,sha,title])=>'- '+day+' · '+sha+' '+title),
      ...archive.map(([p])=>'- '+p),...transitionLines,'','## 当前风险与后续安排','','快照 '+data.time+' · '+data.head+'，以下为现状，历史报表不回推当时风险。','',
      '- 受阻 '+blocked.length+' 项，评审中 '+review.length+' 项，待核验 '+delivery.openQA.length+' 项，待裁决 '+undecided+' 项。',
      ...blocked.map(t=>'- 受阻 '+t.id+' '+t.t),
      ...decisions.filter(isPending).map(x=>'- '+x.id+' '+(x.topic||statuses[x.status])),
      ...['develop','main'].map(k=>'- '+k+' CI '+(ciText[data.remote?.[k]?.ci]||'未知')),
      '- 下一步 '+(data.state?.NEXT_PHASE||'查阅项目工作状态与待核验清单。')];
    if(changes){
      lines.push('','## 当前工作区与 HEAD 的台账差异','');
      for(const [key,label] of [['added','新增'],['edited','修改'],['removed','移除']])lines.push('- '+label+' '+(changes[key].join('、')||'无'));
    }
    markdown=lines.join('\n')+'\n';
    return page('研发日报与周报','按北京时间统计，周报从周一算到所选日期。内容在浏览器本地生成。')+
      `<div class="st-tools"><div class="st-options">${[['day','日报'],['week','周报']].map(([v,n])=>`<button data-st-period="${v}" aria-pressed="${v===period}">${n}</button>`).join('')}</div>
        <select data-st-date aria-label="报告截止日期">${days.slice().reverse().map(v=>`<option ${v===date?'selected':''}>${esc(v)}</option>`).join('')}</select>
        <span data-st-copy-state role="status"></span><button data-st-action="copy">复制全文</button><button class="st-primary" data-st-action="download">下载 Markdown</button></div>`+
      cards([['Git 提交',commits.length,span],['完成净变化',delta,'相对区间前一天'],['新增归档资料',info.reports?archive.length:'—','按归档目录日期'],['当前受阻',blocked.length,'按当前台账','blocked']])+
      `<pre class="st-paper" tabindex="0">${esc(markdown)}</pre>`;
  }
  async function copyReport(){
    const status=find('[data-st-copy-state]');
    try{
      await navigator.clipboard.writeText(markdown);
      status.textContent='已复制';
    }catch{
      const range=document.createRange();
      range.selectNodeContents(find('.st-paper'));
      const selection=window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent='已选中，请按 Ctrl+C';
    }
  }
  function download(){
    const a=document.createElement('a');
    a.download=data.config.project.name+'-'+scope+'-'+date+'-'+(period==='day'?'日报':'周报')+'.md';
    a.href=URL.createObjectURL(new Blob([markdown],{type:'text/markdown;charset=utf-8'}));
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }
  const ccr=paths.filter(p=>/^planning\/ccr\/.*\.md$/i.test(p)).sort().reverse();
  const statuses={OPEN:'待裁决',PARTIAL:'部分裁决',CLOSED:'已关闭',RESOLVED:'已解决',DEFERRED:'暂缓',UNKNOWN:'待核对'};
  function decisionPage(){
    const done=decisions.filter(x=>['CLOSED','RESOLVED'].includes(x.status));
    return page('CTO 决策中心','只读追溯待裁决事项与历史结论。裁决关闭、批准开工和发布授权分别核对。',action('ccr','变更申请 · '+ccr.length))+
      cards([['待裁决',undecided,'含部分裁决','open'],['已关闭或解决',info.decisions?done.length:'—','按决策台账','closed'],['任务评审中',review.length,'按正式台账','review'],['受阻任务',blocked.length,'按正式台账','blocked']])+
      (lanReadOnly?'':panel('当前授权与下一步',`<p>${esc(data.state?.['CURRENT_'+'AUTHORIZATION']||'未登记授权，需人工确认')}</p>
        <p>下一步 · ${esc(data.state?.NEXT_PHASE||'待核对')}</p>${renderPaths(['WORK_STATE.md','planning/OPEN_DECISIONS.md'])}`))+
      (info.decisions?tools([['all','全部'],['open','待裁决'],['partial','部分裁决'],['closed','已关闭或解决']],lanReadOnly?'搜裁决编号或日期':'搜裁决编号、主题、结论')+
        '<div data-st-results></div>':panel('待核对编号',(data.blocks||[]).map(x=>caption(String(x[2]).split(' · ')[0])).join('')||empty('无公开条目')));
  }
  function decisionList(){
    const list=decisions.filter(x=>(filter==='all'||(filter==='open'?isPending(x):filter==='partial'?x.status==='PARTIAL':['CLOSED','RESOLVED'].includes(x.status)))&&
      matches(x.id,x.topic,x.options,x.scope,x.result,x.date));
    return panel('裁决记录 · '+list.length,list.slice(0,limit).map(x=>`<button class="st-row" data-st-decision="${esc(x.id)}"><span>
      <small>${esc(x.id)}　${esc(x.date)}</small><b>${esc(x.topic||"裁决原文仅主机可见")}</b></span><i class="st-tag" data-tone="${isPending(x)?'block':''}">${esc(statuses[x.status]||'待核对')}</i>${icon('right')}</button>`).join('')+more(list.length)||empty('未找到相应记录'));
  }
  function decisionDetail(x){
    if(lanReadOnly)return open(x.id+' · '+statuses[x.status],caption('裁决内容请在主机查看。')+papers(['planning/OPEN_DECISIONS.md',...x.refs],'原始记录与引用'));
    open(x.id+' · '+(statuses[x.status]||'待核对'),`<h3>${esc(x.topic||"裁决原文仅主机可见")}</h3><p>${esc(x.date)} · 原台账第 ${x.line} 行</p>`+
      [['方案与建议',x.options],['影响范围',x.scope],['裁决记录',x.result]].map(([k,v])=>`<h3>${k}</h3><p>${esc(v||'未登记')}</p>`).join('')+
      papers(['planning/OPEN_DECISIONS.md',...x.refs],'原始记录与引用'));
  }
  const pages={features:featurePage,quality:qualityPage,versions:versionPage,impact:impactPage,reports:reportsPage,decisions:decisionPage};
  const lists={features:featureList,quality:qualityList,impact:impactList,decisions:decisionList};
  function results(){
    const node=find('[data-st-results]');
    if(!node)return;
    const top=find('.st-files')?.scrollTop||0;
    node.innerHTML=lists[section]();
    if(find('.st-files'))find('.st-files').scrollTop=top;
    el.querySelectorAll('[data-st-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.stFilter===filter)));
  }
  const menu=()=>tabs.map(([id,name],i)=>`<button data-studio="${id}" aria-pressed="${section===id}">
    <small>${String(i+5).padStart(2,'0')}</small> ${name}</button>`).join('');
  function render(){
    const scopes=scopeOptions;
    el.innerHTML=`<div class="ov-wrap">
      <div class="wb-head"><h1>研发中心</h1><div class="wb-head-actions"><span>${esc(data.phase)} · ${esc(data.head)}</span>
        <div class="wb-source" role="group" aria-label="研发视角">${scopes.map(([k,name])=>`<button data-source="${k}" aria-pressed="${scope===k}" ${sources[k]?'':'disabled'}>${name}</button>`).join('')}</div></div></div>
      <div class="st-menu" role="group" aria-label="研发专题">${menu()}</div>${access}${pages[section]()}</div>`;
    results();
  }
  function setFilter(value){
    filter=value;
    limit=20;
    results();
  }
  function activate(next){
    if(sections.has(next)&&next!==section){
      section=next;
      term='';filter='all';limit=20;
      el.scrollTop=0;
    }
    const u=new URL(location.href);
    u.hash='studio/'+section;
    history.replaceState(history.state,'',u);
    render();
  }
  function act(key){
    if(key==='more'){limit+=20;results();return;}
    if(key==='inbox'||key==='recheck'||key==='open'||key==='closed'){
      term='';find('[data-st-find]').value='';
      setFilter(key==='recheck'?'check':key);return;
    }
    if(key==='copy')return void copyReport();
    if(key==='download')return download();
    if(key==='decisions')return activate('decisions');
    if(key==='evidence')return delivery.handle({dataset:{inspect:'evidence'}});
    if(key.startsWith('feature-'))return trace(features[Number(key.slice(8))]);
    if(key.startsWith('report-'))return reportDetail(paths[Number(key.slice(7))]);
    const groups={linked:['已关联正式任务',official.filter(t=>linked.has(t.id))],blocked:['受阻任务',blocked],qa:['待核验任务',delivery.openQA],
      untested:['报告含未执行记录',untested],review:['评审中',review]};
    if(groups[key]){
      const [name,ts]=groups[key];
      return open(name+' · '+scopeLabel,taskRows(ts)||'<p>没有符合条件的任务。</p>');
    }
    const docs={tests:['测试文件',[...tests]],versionDocs:['版本清单与发布资料',versionDocs],ccr:['变更申请与记录',ccr],
      regress:['反向依赖中的关联测试',impacted.regress],affected:['间接引用文件',impacted.affected]};
    if(docs[key])open(docs[key][0],renderPaths(docs[key][1])||'<p>此视角未检出相关文件。</p>');
  }
  function click(button){
    const d=button.dataset;
    if(d.studio){
      if(el.hidden){
        section=d.studio;term='';filter='all';limit=20;
        el.scrollTop=0;
        switchTo(STUDIO);
      }else activate(d.studio);
    }else if(d.stAction)act(d.stAction);
    else if(d.stFilter)setFilter(d.stFilter);
    else if(d.stPeriod){period=d.stPeriod;render();}
    else if(d.stDecision)decisionDetail(decisions.find(x=>x.id===d.stDecision));
    else if(d.stFile!==undefined||d.stJump!==undefined){
      chosen=paths[Number(d.stFile??d.stJump)];
      if(d.stJump!==undefined){
        term='';filter='all';limit=Math.max(20,order.indexOf(index.get(chosen))+1);
        render();
        find('.st-files [aria-pressed=true]')?.scrollIntoView({block:'nearest'});
      }else results();
      if(innerWidth<=760||d.stJump!==undefined)find('.st-impact .st-panel')?.scrollIntoView({block:'start'});
    }else return false;
    return true;
  }
  el.addEventListener('click',handle);
  el.addEventListener('input',e=>{
    if(e.target.matches('[data-st-find]')){term=e.target.value;limit=20;results();}
  });
  el.addEventListener('change',e=>{
    if(e.target.matches('[data-st-date]')){date=e.target.value;render();}
  });
  return {el,activate,handle:click,
    shortcuts:()=>`<div class="st-shortcuts" aria-label="研发中心快捷入口">${menu().replaceAll(/ aria-pressed="(?:true|false)"/g,'')}</div>`,
    snapshot:()=>({section,term,filter,period,date,chosen,limit,top:el.scrollTop,side:find('.st-files')?.scrollTop||0}),
    restore(s){
      if(!s||!sections.has(s.section))return;
      section=s.section;
      term=String(s.term||'');filter=String(s.filter||'all');period=s.period==='week'?'week':'day';
      date=days.includes(s.date)?s.date:days.at(-1);
      chosen=index.has(s.chosen)?s.chosen:'';
      limit=Math.max(20,Number(s.limit)||20);
      if(!el.hidden){
        activate();el.scrollTop=Number(s.top)||0;
        if(find('.st-files'))find('.st-files').scrollTop=Number(s.side)||0;
      }
    }
  };
}

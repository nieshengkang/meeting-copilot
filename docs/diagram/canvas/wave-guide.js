/* A read-only guide alongside the twelve-stage engineering canvas. */
function createWaveGuide({data, scope, esc, icon, link}) {
  const {wave, step, basis} = data.waveProgress || {};
  const closed = basis === 'closed';
  const handbook = !lanReadOnly && bundle.wavePrompts?.length === 14 ? bundle.wavePrompts : null;
  const master = !lanReadOnly && bundle.waveMaster;
  // The card describes who may decide. The banner describes the current handoff,
  // even while browsing a different card or previewing the master prompt.
  const attention = data.waveAttention || 'unknown';
  const notices = {
    review: ['free', '暂时无需你介入', '先等独立复审报告。通过后再交你终审，开工另行授权。'],
    auto: ['free', '暂时无需你介入', 'AI 可在已授权范围内继续。有新取舍或缺少授权时再交你决定。'],
    intake: ['input', '等你提出需求', '说清要解决的问题，AI 会核对现状、整理方案。'],
    scope: ['decide', '需要你确认范围', '请确定目标和本次要做的功能，AI 再细化方案。'],
    product: ['decide', '需要你裁决产品方案', '请确认产品取舍或新增范围，AI 按你的决定登记。'],
    technical: ['decide', '需要你审批技术变更', '请核对重大契约、风险及允许修改的基线文件。'],
    human: ['decide', '需要你介入', '请核对当前待决事项。AI 可继续推进不受影响的部分。'],
    final: ['decide', '需要你终审', '请核对独立复审结论和剩余风险。终审通过后，开工仍需单独授权。'],
    start: ['required', '需要你拍板开工范围', '请核对任务和前置条件，明确批准哪些任务可以启动。READY 仅表示已就绪。'],
    closed: ['quiet', '本批任务已收尾', '这批任务没有待启动项。合并、生产启用与发布须分别核对授权。'],
    unknown: ['quiet', '暂时无法判断是否需要你介入', '当前记录不足或不一致，请核对工作状态和任务台账。']
  };
  const tasks = data.tasks.filter(t => String(t.wave) === String(wave) && t.status !== 'SUPERSEDED');
  const blocked = tasks.filter(t=>t.status==='BLOCKED').length;
  const inProgress = tasks.filter(t=>t.status==='IN_PROGRESS').length;
  const [tone, headline, action] = attention==='auto' && basis==='approved'
    ? ['free', '首批已批准', '仅推进已授权任务。后续任务仍需分批批准，完成情况以验收记录为准。']
    : attention==='auto' && blocked
      ? ['decide', (inProgress ? inProgress+' 项进行中 · ' : '本批 ')+blocked+' 项受阻', '请在分支交付对比中核对受阻任务。其余任务仍按已授权范围推进。']
      : notices[attention] || notices.unknown;
  const badge = cls => `<span class="${cls} wg-${tone}" data-attention="${esc(attention)}">${headline}</span>`;
  // The read-only LAN page receives no handbook contents.
  const roles = {input:'你发起', auto:'AI 自主推进', decide:'按需裁决', required:'CTO 必须拍板'};
  const owner = i => {
    const fallback = i === 1 ? 'input' : i === 13 ? 'required' : [2,7,9,10].includes(i) ? 'decide' : 'auto';
    const kind = Object.keys(roles).find(k => roles[k] === handbook?.[i - 1]?.decision) || fallback;
    return `<span class="wg-owner wg-${kind}">${roles[kind]}</span>`;
  };
  const groups = [
    ['需求', 'users', ['提出需求', '确认范围']],
    ['规划', 'layers', ['规划与草案', '独立评审', '修订复审']],
    ['产品', 'flag', ['整理方案', '登记裁决']],
    ['技术', 'shield', ['整理审批', '批准与同步', '开工前终审']],
    ['交付', 'rocket', ['拆任务', '写岗位指令', '确认开工', '交给执行 AI']]
  ];
  const labels = groups.flatMap(group => group[2]);
  const title = i => handbook?.[i - 1]?.title || labels[i - 1];
  const waveName = wave ? 'Wave ' + wave : 'Wave';
  const position = closed ? '已收尾' : step ? '第 ' + step + ' 步' : '待定位';
  const banner = closed ? '实施任务已完成' : step ? title(step) : '当前步骤待定位';
  const basisText = {
    phase: '依据工作状态', review: '依据治理任务与下一步记录', ledger: '依据实施任务进度',
    approved: '依据首批开工审批记录', ready: '有任务就绪，开工仍需明确授权', closed: '依据已完成的实施任务'
  }[basis] || '记录不足，可按需浏览';
  const next = !lanReadOnly && !closed && data.state?.NEXT_PHASE;
  const counts = (data.statusOrder || []).map(status => {
    const n = tasks.filter(t => (data.statusAlias?.[t.status] || t.status) === status).length;
    return n ? `<span>${esc(data.statusMeta[status].label)} <b>${n}</b></span>` : '';
  }).join('');
  const guide = document.createElement('main');
  guide.id = 'wave-guide';
  guide.hidden = true;
  guide.setAttribute('aria-label', 'Wave 进度与提示词');
  let index = 0;
  const rows = groups.map(([name, glyph, tags]) => `<div class="wg-row">
      <div class="wg-group">${icon(glyph)}${name}</div>
      <div class="wg-steps">${tags.map(tag => {
        const i = ++index;
        const state = closed || i < step ? 'past' : i === step ? 'current' : 'future';
        return `<button class="wg-card ${state}" data-step="${i}"
            title="${esc(title(i))}" ${state === 'current' ? 'aria-current="step"' : ''}>
            <span class="wg-card-head"><b>${num(i)}</b>${owner(i)}</span>
            <span class="wg-card-name">${tag}${state === 'current' ? '<small>当前</small>' : ''}</span></button>`;
      }).join('')}</div></div>`).join('');
  guide.innerHTML = `<div class="ov-wrap">
    <div class="wg-head">
      <h1>从需求到开工</h1>
      ${master ? `<div class="wg-master">
        <button data-copy-master>${icon('fileText')}复制总控提示词</button>
        <button data-master aria-label="预览总控提示词">预览</button>
        <span aria-live="polite">只需在末尾填需求</span>
      </div>` : ''}
      <div class="wg-actions">
        <select aria-label="进度数据源" data-wave-source>
          ${scopeOptions.map(([key,name]) =>
            `<option value="${key}" ${scope === key ? 'selected' : ''} ${sources[key]?'':'disabled'}>${name}</option>`).join('')}
        </select>
        ${!lanReadOnly ? link('WAVE_PROMPT_GUIDE.md', icon('book') + '提示词手册', 'wg-doc', true) : ''}
      </div>
    </div>
    <section class="wg-banner" aria-label="当前进度与 CTO 待办">
      <div class="wg-rank"><b>${step ? num(step) : '—'}</b> / 14</div>
      <div class="wg-state">
        <h2>${esc(waveName)} <span>·</span> ${esc(banner)}</h2>
        <div class="wg-meta"><span>${basisText}</span>${counts}</div>
      </div>
      <div class="wg-handoff" aria-live="polite">${badge('wg-attention')}<p>${action}</p></div>
      ${next ? `<details class="wg-evidence"><summary>查看状态依据</summary>
        <p>${esc(next.replace(/\[([^\]]+)\]\([^)]+\)/g,'$1').replace(/[*\x60]/g,''))}</p>
      </details>` : ''}
    </section>
    <div class="wg-grid">
      <section class="wg-map ov-panel" aria-label="14 步进程卡">
        <div class="wg-bar"><h2>14 步进程卡</h2>
          <button data-current ${step ? '' : 'hidden'}>${closed ? '查看交付' : '定位当前'}${icon('arrow')}</button>
        </div>
        <div class="wg-flow">${rows}</div>
        <div class="wg-legend">${lanReadOnly ? '局域网只读 · 点击卡片浏览决策权' : '点击卡片查看分步指令，蓝色高亮跟随实际进度。'}</div>
      </section>
      <section class="wg-detail ov-panel" aria-label="步骤详情">
        <div class="wg-bar"><span class="wg-kicker"></span><button data-map>返回进程卡</button></div>
        <h2 aria-live="polite"></h2>
        <div class="wg-rule"></div>
        <p class="wg-output"></p>
        <div class="wg-text" ${handbook ? '' : 'hidden'}>
          <div class="wg-tools">
            <select aria-label="提示词版本" data-version></select>
            <span class="wg-master-label" hidden>整段复制 · 末尾填需求</span>
            <button data-copy>${icon('fileText')}复制提示词</button>
          </div>
          <pre tabindex="0" aria-label="可复制提示词"></pre>
        </div>
        <div class="wg-bar wg-pager">
          <button data-wave-prev>${icon('back')}上一步</button>
          <small role="status"></small>
          <button data-wave-next>下一步${icon('arrow')}</button>
        </div>
      </section>
    </div>
    <div class="wg-note">${icon('clock')}${esc((data.time || '').slice(0,16))} 同步 · 全景仅展示记录。浏览和复制不会启动 AI、变更进度或批准开工。</div>
  </div>`;

  const find = s => guide.querySelector(s);
  const cards = guide.querySelectorAll('.wg-card');
  const text = find('pre'), version = find('[data-version]'), message = find('[role=status]');
  const stacked = () => matchMedia('(max-width: 1000px)').matches;
  let selected, copyTimer;
  function preview() {
    message.textContent = '';
    text.textContent = selected ? handbook[selected - 1].prompts[version.selectedIndex].text : master;
    text.scrollTop = 0;
  }
  function choose(i, variant = 0) {
    if (!Number.isInteger(i) || i < 0 || i > 14 || (!i && !master)) return;
    selected = i;
    cards.forEach(c => c.setAttribute('aria-pressed', String(+c.dataset.step === i)));
    find('[data-master]')?.setAttribute('aria-pressed', String(!i));
    version.hidden = !i;
    find('.wg-master-label').hidden = !!i;
    find('[data-wave-prev]').disabled = i <= 1;
    find('[data-wave-next]').disabled = i === 14;
    find('.wg-rule').hidden = !i;
    if (!i) {
      find('.wg-kicker').textContent = '适用于每个 Wave';
      find('.wg-detail h2').textContent = '总控提示词';
      find('.wg-output').textContent = '把需求补在最后，发给主控 AI。它会在授权范围内接续工作，遇到需要你决定的事项再停下来。';
      preview();
      return;
    }
    const info = handbook?.[i - 1];
    find('.wg-kicker').textContent = 'STEP ' + num(i) + (step === i && !closed ? '  ·  当前步骤' : '  ·  浏览步骤');
    find('.wg-detail h2').textContent = title(i);
    find('.wg-rule').innerHTML = owner(i) + esc(info?.rule);
    find('.wg-output').textContent = info ? '产出 · ' + info.output : lanReadOnly
      ? '局域网只读视图仅展示进度。可在本地全景查看和复制提示词。'
      : '手册暂未载入。请查看项目根目录的提示词手册。';
    if (!info) return;
    version.replaceChildren(...info.prompts.map(p => new Option(p.label)));
    version.selectedIndex = info.prompts[variant] ? variant : 0;
    version.disabled = info.prompts.length === 1;
    preview();
  }
  function showDetail() {
    find('.wg-detail').scrollIntoView({block: stacked() ? 'start' : 'nearest'});
  }
  async function copy(fromHeader = false) {
    const value = fromHeader ? master : text.textContent;
    const feedback = fromHeader ? find('.wg-master span') : message;
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      if (fromHeader) { choose(0); showDetail(); }
      if (value !== text.textContent) return;
      const selection = window.getSelection();
      selection.selectAllChildren(text);
      let ok = false;
      try { ok = document.execCommand('copy'); } catch {}
      if (!ok) { message.textContent = '已选中，请手动复制'; return; }
      selection.removeAllRanges();
    }
    if (fromHeader) {
      feedback.textContent = '已复制 · 末尾填需求';
      clearTimeout(copyTimer);
      copyTimer = setTimeout(() => { feedback.textContent = '只需在末尾填需求'; }, 2500);
    } else if (value === text.textContent) feedback.textContent = '已复制';
  }
  guide.addEventListener('click', e => {
    const btn = e.target.closest('button');
    if (!btn || btn.disabled) return;
    const d = btn.dataset;
    if ('master' in d) { choose(0); showDetail(); }
    if ('copyMaster' in d) void copy(true);
    if (d.step) { choose(+d.step); if (stacked()) showDetail(); }
    if ('current' in d) {
      choose(step);
      cards[step - 1].focus({preventScroll:true});
      cards[step - 1].scrollIntoView({block:'nearest'});
    }
    if ('map' in d) {
      const card = cards[(selected || step || 1) - 1];
      card.focus({preventScroll:true});
      card.scrollIntoView({block:'center'});
    }
    if ('wavePrev' in d) choose(selected - 1);
    if ('waveNext' in d) choose(selected + 1);
    if ('copy' in d) void copy();
  });
  version.addEventListener('change', preview);
  find('[data-wave-source]').addEventListener('change', e => {
    const url = new URL(location.href);
    url.searchParams.set('view', e.target.value);
    url.hash = 'wave';
    location.assign(url.href);
  });
  choose(step || 1);
  return {
    el: guide, label: waveName + ' · ' + position, homeStatus: badge('wg-home-status'),
    snapshot: () => ({wave, step, attention, selected, variant: version.selectedIndex, top: guide.scrollTop, scroll: text.scrollTop}),
    restore(saved) {
      if (!saved || String(saved.wave) !== String(wave) || saved.step !== step || saved.attention !== attention) return;
      choose(saved.selected, saved.variant);
      guide.scrollTop = saved.top;
      text.scrollTop = saved.scroll;
    }
  };
}

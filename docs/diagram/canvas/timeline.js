function mountHistory({board, cfg, data, tasks, files, taskRows, fileRows, icon, esc}) {
  const root = board.querySelector('.ov-history');
  const history = data.history || {};
  const milestones = cfg.milestones || {};
  const archives = data.archivesByDay || {};
  const localOverlay = data.localOverlay || null;
  const repo = cfg.project?.repo || '';
  const today = (data.time || '').slice(0, 10);

  // Merge all recorded dates: remote git history + local uncommitted day (if any) + archive dirs
  const recordedSet = new Set([...Object.keys(history), ...Object.keys(archives)]);
  if (localOverlay && localOverlay.dirtyCount > 0 && today) recordedSet.add(today);
  const recorded = [...recordedSet].sort();
  const start = recorded[0] || today;
  const end = recorded.at(-1) > today ? recorded.at(-1) : today;
  const allDays = [];
  if (start && end) {
    for (let d = start; d <= end; d = new Date(Date.parse(d) + 86400000).toISOString().slice(0, 10)) {
      allDays.push(d);
    }
  }

  function isLocalDay(date) {
    return Boolean(localOverlay && localOverlay.dirtyCount > 0 && date === today && !(history[date]?.length));
  }
  function dayPhase(date) {
    if (isLocalDay(date)) return 'local';
    if (date <= '2026-11-28') return 'early';
    if (date <= '2026-12-11') return 'mid';
    return 'late';
  }
  function dayTitle(date) {
    if (isLocalDay(date)) return localOverlay.headline || '本地未提交改动';
    if (milestones[date]?.title) return milestones[date].title;
    if (history[date]?.length) {
      const m = history[date].find(c => /merge pull request #\d+/i.test(c[1]) || /release/i.test(c[1]));
      return m ? '合并/发布' : '代码提交';
    }
    if (archives[date]?.length) return '资料归档';
    return '暂无记录';
  }
  function hasRelease(date) {
    return (history[date] || []).some(c => /v\d+\.\d+\.\d+.*release|release.*v\d+\.\d+\.\d+|版本号同步/i.test(c[1]));
  }
  function matchFilter(date, filter) {
    if (filter === 'all') return true;
    if (filter === 'active') return Boolean(history[date]?.length || archives[date]?.length || isLocalDay(date));
    if (filter === '2026-11' || filter === '2026-12') return date.startsWith(filter);
    if (filter === 'local') return isLocalDay(date);
    return dayPhase(date) === filter;
  }

  const filters = cfg.phaseFilters || [{id:'all',label:'全部'},{id:'active',label:'仅活跃日'}];
  let activeFilter = 'active';
  let visibleDays = allDays.filter(d => matchFilter(d, activeFilter));
  if (!visibleDays.length) visibleDays = allDays;
  let currentDate = visibleDays.at(-1) || today;

  const dateLabel = d => d.slice(5).replace('-', ' / ');

  function renderFrame() {
    root.innerHTML = `
      <div class="ov-heading">
        <h2>项目时间轴</h2>
        <small>北京时间 · ${allDays.length} 天跨度（${Object.keys(history).length} 个提交日${localOverlay?.dirtyCount ? ' + 1 个本地未提交日' : ''}）</small>
        <button data-latest>回到最近 ${icon('arrow')}</button>
      </div>
      <div class="day-controls">
        <div class="day-filters" role="tablist" aria-label="时间轴筛选">
          ${filters.map(f => `<button data-filter="${esc(f.id)}" aria-pressed="${f.id === activeFilter}">${esc(f.label)}</button>`).join('')}
        </div>
        <button class="day-nav-btn" data-prev aria-label="上一天">‹ 上一天</button>
        <button class="day-nav-btn" data-next aria-label="下一天">下一天 ›</button>
      </div>
      <div class="day-strip" role="listbox" aria-label="日期节点">
        ${visibleDays.map(date => {
          const t = dayTitle(date);
          const cls = isLocalDay(date) ? 'day-local' : (t === '暂无记录' ? 'day-empty' : '');
          return `<button data-day="${date}" class="${cls}" aria-pressed="${date === currentDate}" aria-label="${date} ${esc(t)}">
            <time datetime="${date}">${dateLabel(date)}</time>
            <i></i>
            <b title="${esc(t)}">${esc(t)}</b>
          </button>`;
        }).join('')}
      </div>
      <div class="day-detail" aria-live="polite"></div>
    `;
    renderDetail();
    centerDay();
  }

  function centerDay() {
    const strip = root.querySelector('.day-strip');
    const active = strip?.querySelector(`[data-day="${currentDate}"]`);
    if (!strip || !active) return;
    strip.scrollLeft += active.getBoundingClientRect().left - strip.getBoundingClientRect().left + (active.offsetWidth - strip.clientWidth) / 2;
  }

  function renderDetail() {
    const detail = root.querySelector('.day-detail');
    if (!detail) return;
    const date = currentDate;
    const idx = visibleDays.indexOf(date);
    const prevBtn = root.querySelector('[data-prev]');
    const nextBtn = root.querySelector('[data-next]');
    if (prevBtn) prevBtn.disabled = idx <= 0;
    if (nextBtn) nextBtn.disabled = idx < 0 || idx >= visibleDays.length - 1;

    root.querySelectorAll('.day-strip [data-day]').forEach(el => {
      el.setAttribute('aria-pressed', String(el.dataset.day === date));
    });

    const commits = history[date] || [];
    const entry = milestones[date];
    const localDay = isLocalDay(date);
    const refIds = new Set();
    for (const c of commits) {
      const subj = c[1] || '';
      for (const id of subj.match(/\bM\d+-(?:BE|FE|QA|UI|UX|OPS|INT)-\d+\b/gi) || []) {
        refIds.add(id.toUpperCase());
      }
    }
    const dayArchives = archives[date] || [];
    for (const [label, path] of dayArchives) {
      for (const id of (label + ' ' + path).match(/\bM\d+-(?:BE|FE|QA|UI|UX|OPS|INT)-\d+\b/gi) || []) {
        refIds.add(id.toUpperCase());
      }
    }
    if (localDay && localOverlay?.deltaTasks) {
      for (const dt of localOverlay.deltaTasks.slice(0, 10)) refIds.add(dt.id);
    }
    const relatedTasks = [...refIds].map(id => tasks.get(id)).filter(Boolean);

    let workText, resultText, fixText;
    if (localDay) {
      workText = localOverlay.workSummary || '当前工作树存在未提交改动（详见下方本地资料与台账差异）。';
      resultText = localOverlay.resultSummary || '尚未提交至远端分支；测试与返工证据请核对下方资料。';
      fixText = localOverlay.fixSummary || '待独立 Reviewer 复核及人工裁决后提交开 PR。';
    } else if (entry) {
      workText = entry.work;
      resultText = entry.result;
      fixText = entry.fix;
    } else if (commits.length) {
      const nonMerge = commits.filter(c => !/^merge /i.test(c[1]));
      workText = (nonMerge.slice(-2).map(c => c[1]).join('；')) || commits.at(-1)[1];
      resultText = '已提交至分支历史；无人工提炼摘要，请核对下方提交与归档资料。';
      fixText = '待补充或核对对应 PR / 验收报告。';
    } else if (dayArchives.length) {
      workText = '发现当日归档资料，未找到当前分支 Git 提交记录。';
      resultText = '请直接查看下方归档资料核实结论。';
      fixText = '待复核。';
    } else {
      workText = '未找到当日 Git 提交或进度归档记录。';
      resultText = '暂无可核实的完成记录。';
      fixText = '暂无记录。';
    }

    const docs = dayArchives.slice(0, 10).map(([label, path, localOnly]) => [label, path, localOnly ? '本地未提交' : '']);
    const badgeHtml = localDay
      ? '<span class="day-badge local">本地未提交 · 未入远端</span>'
      : (hasRelease(date) ? '<span class="day-badge release">含版本发布</span>' : '');
    const commitStat = localDay
      ? `远端提交 0 · 本地未提交文件 ${localOverlay.dirtyCount} 个`
      : `${esc(data.branch)} 分支 · ${commits.length} 次提交`;

    const commitsHtml = commits.length ? `
      <details>
        <summary>查看当天 Git 提交记录（${commits.length} 条 · 按北京时间排序）</summary>
        <div class="day-commit-list">
          ${commits.map(c => {
            const [shortSha, subj, fullSha, hhmm, isMerge, prNum] = c;
            const ghCommit = repo && fullSha ? `https://github.com/${repo}/commit/${fullSha}` : '';
            const ghPr = repo && prNum ? `https://github.com/${repo}/pull/${prNum}` : '';
            return `<div class="day-commit">
              ${hhmm ? `<small>${esc(hhmm)}</small>` : ''}
              ${ghCommit ? `<a href="${ghCommit}" target="_blank" rel="noopener"><code>${esc(shortSha)}</code></a>` : `<code>${esc(shortSha)}</code>`}
              ${isMerge ? '<span class="cm-tag">合并</span>' : ''}
              ${prNum ? (ghPr ? `<a class="cm-tag pr" href="${ghPr}" target="_blank" rel="noopener">PR #${prNum}</a>` : `<span class="cm-tag pr">PR #${prNum}</span>`) : ''}
              <span>${ghCommit ? `<a href="${ghCommit}" target="_blank" rel="noopener">${esc(subj)}</a>` : esc(subj)}</span>
            </div>`;
          }).join('')}
        </div>
      </details>` : `<details><summary>当天 Git 提交记录（0 条）</summary><p>${localDay ? '以上改动目前仅保存在本地工作区，尚未 commit / push 至远端 develop。' : '本视角当天没有 Git 提交记录。'}</p></details>`;

    detail.innerHTML = `
      <div class="day-title">
        <span><b>${date}　${esc(dayTitle(date))}</b>${badgeHtml}</span>
        <small>${esc(commitStat)}</small>
      </div>
      <div class="day-notes">
        <div><b>${icon('layers')}当天工作</b><p>${esc(workText)}</p></div>
        <div><b>${icon('check')}完成成果</b><p>${esc(resultText)}</p></div>
        <div><b>${icon('flag')}问题处理</b><p>${esc(fixText)}</p></div>
      </div>
      <div class="day-refs">
        <div>
          <h3>关联任务 <small>${localDay ? '本地未提交台账状态' : '当前台账状态（非当日快照）'}</small></h3>
          ${relatedTasks.length ? taskRows(relatedTasks.slice(0, 8)) : '<small>未匹配到已登记任务编号（可展开提交查看明细）</small>'}
          ${relatedTasks.length > 8 ? `<small>仅显示前 8 项，共关联 ${relatedTasks.length} 项。</small>` : ''}
        </div>
        <div>
          <h3>验收与参考资料</h3>
          ${docs.length ? fileRows(docs) : '<small>当日无对应归档报告</small>'}
        </div>
      </div>
      ${commitsHtml}
    `;
  }

  root.addEventListener('click', e => {
    const fBtn = e.target.closest('[data-filter]');
    if (fBtn) {
      activeFilter = fBtn.dataset.filter;
      const next = allDays.filter(d => matchFilter(d, activeFilter));
      visibleDays = next.length ? next : allDays;
      if (!visibleDays.includes(currentDate)) currentDate = visibleDays.at(-1);
      renderFrame();
      return;
    }
    const dayBtn = e.target.closest('[data-day]');
    if (dayBtn) { currentDate = dayBtn.dataset.day; renderDetail(); centerDay(); return; }
    if (e.target.closest('[data-latest]')) {
      activeFilter = 'active';
      visibleDays = allDays.filter(d => matchFilter(d, activeFilter));
      if (!visibleDays.length) visibleDays = allDays;
      currentDate = visibleDays.at(-1);
      renderFrame();
      return;
    }
    if (e.target.closest('[data-prev]')) {
      const i = visibleDays.indexOf(currentDate);
      if (i > 0) { currentDate = visibleDays[i - 1]; renderDetail(); centerDay(); }
      return;
    }
    if (e.target.closest('[data-next]')) {
      const i = visibleDays.indexOf(currentDate);
      if (i >= 0 && i < visibleDays.length - 1) { currentDate = visibleDays[i + 1]; renderDetail(); centerDay(); }
    }
  });

  const ro = new ResizeObserver(centerDay);
  renderFrame();
  const stripEl = root.querySelector('.day-strip');
  if (stripEl) ro.observe(stripEl);

  const jumpBtn = board.querySelector('[data-timeline]');
  if (jumpBtn) {
    jumpBtn.onclick = () => {
      centerDay();
      root.scrollIntoView({block: 'start', behavior: 'smooth'});
      root.querySelector(`[data-day="${currentDate}"]`)?.focus({preventScroll: true});
    };
  }

  return {
    selected: () => ({date: currentDate, filter: activeFilter}),
    restore: saved => {
      if (!saved) return;
      if (typeof saved === 'string') {
        if (allDays.includes(saved)) { currentDate = saved; if (!visibleDays.includes(saved)) { activeFilter = 'all'; visibleDays = allDays; } renderFrame(); }
        return;
      }
      if (saved.filter) {
        activeFilter = saved.filter;
        const next = allDays.filter(d => matchFilter(d, activeFilter));
        visibleDays = next.length ? next : allDays;
      }
      if (saved.date && visibleDays.includes(saved.date)) currentDate = saved.date;
      renderFrame();
    }
  };
}

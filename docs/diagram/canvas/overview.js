function createOverview({data, items, esc, home, showFile, showTask}) {
  const cfg = data.config || {};
  const project = cfg.project || {};
  const features = cfg.features || [];
  const quickSources = cfg.quickSources || [];
  const localOverlay = data.localOverlay || null;
  const files = new Map((data.files || []).map((f, index) => [f.path, index]));
  const tasks = new Map(items.map(t => [t.id, t]));
  const localTaskMap = new Map(((localOverlay && localOverlay.deltaTasks) || []).map(t => [t.id, t]));
  const remote = data.remote || bundle.remote || null;
  const repo = project.repo || '';
  const scope = data.view || 'local';
  const shareURL = document.querySelector('meta[name="mc-canvas-lan"]')?.content;
  const scopeLabel = sourceName;

  const shapes = {
    right: 'M9 6l6 6-6 6',
    arrow: 'M4 12h16m-6-6 6 6-6 6',
    out: 'M6 18 18 6M7 6h11v11',
    close: 'M6 6l12 12M6 18 18 6',
    back: 'M20 12H4m7-7-7 7 7 7',
    search: 'M17 17l4 4M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
    monitor: 'M3 4h18v12H3zM8 20h8M12 16v4',
    mic: 'M12 3a3 3 0 0 1 3 3v6a3 3 0 1 1-6 0V6a3 3 0 0 1 3-3ZM5 11a7 7 0 0 0 14 0M12 18v3M8 21h8',
    users: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 7a4 4 0 1 1 0 8 4 4 0 0 1 0-8ZM22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75',
    database: 'M12 5c4.97 0 9-1.34 9-3s-4.03-3-9-3-9 1.34-9 3 4.03 3 9 3ZM3 5v14c0 1.66 4.03 3 9 3s9-1.34 9-3V5M3 12c0 1.66 4.03 3 9 3s9-1.34 9-3',
    sparkles: 'M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2L12 3Z',
    layers: 'M2 7l10-5 10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5',
    fileText: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8ZM14 2v6h6M8 13h8M8 17h5',
    barChart: 'M4 20h16M7 16v-5M12 16V7M17 16v-8',
    shield: 'M12 2l8 4v6c0 5-3.4 9.5-8 10-4.6-.5-8-5-8-10V6l8-4ZM9 12l2 2 4-4',
    package: 'M12 2l9 5-9 5-9-5 9-5ZM3 7v10l9 5 9-5V7M12 12v10',
    book: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5Q16 3 12 6v14',
    flag: 'M5 22V3m0 1c6-5 8 4 15 0v10c-7 4-9-5-15 0',
    code: 'M8 7l-5 5 5 5m8-10 5 5-5 5M14 4l-4 16',
    check: 'M20 11v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h10M8 11l4 4 9-11',
    file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8ZM14 2v6h6',
    clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
    alert: 'M12 9v4M12 17h.01M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z',
    rocket: 'M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09ZM12 15l-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2Z',
    plug: 'M12 22v-5M9 8V2M15 8V2M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z'
  };
  const icon = key => `<svg aria-hidden="true" class="ov-icon" viewBox="0 0 24 24"><path d="${shapes[key] || shapes.file}"/></svg>`;
  const tile = (key, color) => `<span class="ov-tile ${color || 'blue'}">${icon(key)}</span>`;
  const url = (path, localOnly = false) => '../../' + (localOnly ? '' : (data.snapshotPrefix || remote?.prefix || '')) + path.split('/').map(encodeURIComponent).join('/');
  const link = (path, caption, style = '', localOnly = false) => (files.has(path) || localOnly)
    ? `<a class="${style}" href="${url(path, localOnly)}" target="_blank" rel="noopener">${caption}${icon('out')}</a>`
    : '';
  const github = (path, caption) => repo
    ? `<a href="https://github.com/${repo}/${path}" target="_blank" rel="noopener">${esc(caption)} ${icon('out')}</a>`
    : esc(caption);

  const label = {DONE:'已完成',REVIEW:'评审中',IN_PROGRESS:'进行中',READY:'可开工',BLOCKED:'受阻',BACKLOG:'待排期',CANDIDATE:'候选待排',SUPERSEDED:'已替代'};
  const toneColor = {DONE:'#0d9488',REVIEW:'#7c3aed',IN_PROGRESS:'#0284c7',READY:'#2563eb',BLOCKED:'#d97706',BACKLOG:'#64748b',CANDIDATE:'#94a3b8',SUPERSEDED:'#cbd5e1'};
  const statusTag = k => `<span class="ov-tag ${esc(k)}">${esc(label[k] || k)}</span>`;

  // Progress counts strictly from main ledger snapshot (deduplicated). Superseded excluded from active denominator.
  const order = ['DONE','REVIEW','IN_PROGRESS','READY','BLOCKED','BACKLOG','CANDIDATE','SUPERSEDED'];
  const counts = order.map(k => ({k, n: items.filter(t => t.norm === k).length})).filter(x => x.n > 0);
  const doneCount = items.filter(t => t.norm === 'DONE').length;
  const supersededCount = items.filter(t => t.norm === 'SUPERSEDED').length;
  const activeTotal = Math.max(0, items.length - supersededCount);
  const pct = activeTotal ? Math.round(doneCount * 100 / activeTotal) : 0;

  function ringHtml() {
    if (!items.length) return '<p>尚无任务数据</p>';
    let start = 0;
    const segments = counts.map(({k, n}) => {
      const size = n * 100 / items.length;
      const gap = counts.length > 1 ? Math.min(0.7, size * 0.14) : 0;
      const circle = `<circle cx="60" cy="60" r="50" stroke="${toneColor[k]}" pathLength="100"
        stroke-dasharray="${Math.max(0.2, size - gap)} ${100 - Math.max(0.2, size - gap)}" stroke-dashoffset="${-start}" />`;
      start += size;
      return circle;
    }).join('');
    const bar = counts.map(({k, n}) => `<button data-list="${k}" title="${label[k]} ${n} 项" style="width:${(n * 100 / items.length).toFixed(2)}%;background:${toneColor[k]}"></button>`).join('');
    return `
      <div class="ov-progress">
        <button class="ov-ring" data-list="all" aria-label="有效任务已完成 ${doneCount} / ${activeTotal} 项，查看全部">
          <svg viewBox="0 0 120 120" fill="none" stroke-width="13" aria-hidden="true">${segments}</svg>
          <strong>${pct}<span>%</span></strong>
          <span>${doneCount} / ${activeTotal} 有效</span>
        </button>
        <div class="ov-key">
          ${counts.map(({k, n}) => `<button data-list="${k}">
            <i style="background:${toneColor[k]}"></i>${label[k]}<b>${n}</b>${icon('right')}
          </button>`).join('')}
        </div>
      </div>
      <div class="ov-ring-bar" aria-label="分段任务进度条">${bar}</div>
      <div class="ov-ring-foot">
        口径：${scopeLabel}登记 <b>${items.length}</b> 项（已去重）；排除已替代 ${supersededCount} 项后分母为 <b>${activeTotal}</b>。
        ${localOverlay?.deltaTasks?.length ? `<br>另：本地未提交工作区新增 <b>${localOverlay.deltaTasks.length}</b> 项任务（未计入远端分母）。` : ''}
        任务完成率不等同于真机验收或上线准备度。
      </div>
    `;
  }

  function nextStepsHtml() {
    const pending = ['BLOCKED','IN_PROGRESS','REVIEW','READY','BACKLOG'].flatMap(k =>
      items.filter(t => t.norm === k).map(t => ({
        id: t.id, task: true, title: t.t, statusTag: k, statusText: label[k],
        icon: k === 'BLOCKED' ? 'alert' : 'code', color: 'blue',
        blocker: [t.id, t.priority, t.owner].filter(Boolean).join(' · ')
      })));
    const decisions = (cfg.nextStepsConfig || []).filter(item => item.matchOpenDecision &&
      data.blocks?.some(b => String(b[2] || '').includes(item.matchOpenDecision)));
    return [...pending, ...decisions].slice(0, 5);
  }
  const activeNextSteps = nextStepsHtml();
  function renderNextSteps() {
    return activeNextSteps.map(item => `
      <button class="ov-action" data-nextstep="${esc(item.id)}">
        ${tile(item.icon || 'flag', item.color || 'blue')}
        <span><b>${esc(item.title)}</b><span>${esc(item.blocker)}</span></span>
        <span class="ov-tag ${item.statusTag || 'READY'}">${esc(item.statusText || '待推进')}</span>
        ${icon('right')}
      </button>
    `).join('') || '<p>暂无登记的下一步事项。</p>';
  }

  const ciText = {
    success: '通过', failure: '失败', in_progress: '运行中', queued: '排队中',
    pending: '等待中', waiting: '等待中', cancelled: '已取消', skipped: '跳过',
    timed_out: '超时', missing: '未触发', unknown: '未知', forbidden: '无权限读取'
  };
  const ciTagClass = ci => ci === 'success' ? 'DONE' : ['failure','timed_out'].includes(ci) ? 'BLOCKED' : ['in_progress','queued'].includes(ci) ? 'IN_PROGRESS' : 'BACKLOG';

  const activity = !lanReadOnly && sources.local.activity;
  function openActivity() {
    if (!activity) return;
    const {trees, prs, base} = activity;
    const release = bundle.releaseContext;
    const rows = trees.map(tree => {
      const waves = (tree.waves || []).map(w=>'Wave '+w).join('、');
      const changes = [tree.head, tree.ahead ? '领先 '+tree.ahead+' 个提交' : '', tree.dirty ? tree.dirty+' 个文件有改动' : ''].filter(Boolean);
      return `<dl class="ov-kv">
        <dt>开发分支</dt><dd><b>${esc(tree.branch)}</b></dd>
        <dt>工作区</dt><dd>${esc(changes.join(' · '))}</dd>
        ${waves ? `<dt>关联批次</dt><dd>${esc(waves)}</dd>` : ''}
        ${tree.tasks?.length ? `<dt>关联任务</dt><dd>${esc(tree.tasks.join('、'))}</dd>` : ''}
      </dl>`;
    }).join('');
    const pulls = prs?.map(pr => `<div class="ov-document ov-pull">
      ${github('pull/'+Number(pr.number), '#'+pr.number+' · '+pr.title)}
      <small>${esc(pr.branch)}</small></div>`).join('');
    open('当前研发 · 工作区与 PR', `
      <p>${base ? '基于 develop · '+esc(base) : '基于本机快照'}。本地验收记录只将已获批的关联任务标为进行中，合并并核对验收记录后才计入已完成。</p>
      <h3>活跃工作区 · ${trees.length}</h3>${rows || '<p>未检测到活跃工作区。</p>'}
      <h3>待合并 PR${prs ? ' · '+prs.length : ''}</h3>
      ${pulls || (prs ? '<p>暂无待合并 PR。</p>' : '<p>未获取到 PR 列表。</p>')}
      ${release?.version ? `<h3>发布分支</h3><p>release/${esc(release.version)} · ${esc(release.head)} · ${esc(release.date)} 提交</p>` : ''}`);
  }

  function latestActivity() {
    if (lanReadOnly) return '';
    const ctx = bundle.releaseContext || {};
    const labels = {'ling-wave23':'小聆 Wave23','ling-desktop':'小聆桌面','xiaoqi-v2':'小七 V2'};
    const previews = (ctx.designs || []).filter(k=>Object.hasOwn(labels,k))
      .map(k=>link('design-system/meeting-copilot/'+k+'/index.html',labels[k],'',true)).join('');
    const latest = remote?.develop?.recent?.find(r=>r[1]===remote.develop.sha);
    const pr = latest?.[2]?.match(/^Merge pull request #(\d+) /) || latest?.[2]?.match(/\(#(\d+)\)$/);
    const merge = pr ? github('pull/'+pr[1], '#'+pr[1]+' · '+latest[1].slice(0,7)) :
      latest ? github('commit/'+latest[1], latest[1].slice(0,7)) : '';
    const key = scope === 'main' ? 'main' : 'develop';
    const audit = sources[key]?.ledgerReview;
    const review = audit ? `核对更新 ${audit.done} 项（含补登） · 保留 ${Object.keys(audit.held).length} 项`
      : remote?.[key]?.ci !== 'success' ? '等待合并后 CI 通过' : '等待验收核对';
    if (!activity && !ctx.version && !merge && !previews) return '';
    return `<section class="ov-latest" aria-label="最新研发动态">
      ${activity ? `<div><b>研发动态</b>
        <button data-activity>${activity.trees.length} 个活跃工作区 · ${activity.prs ? activity.prs.length+' 个待合并 PR' : 'PR 未同步'} ${icon('right')}</button></div>` :
        ctx.version ? `<div><b>发布分支</b><strong>release/${esc(ctx.version)}</strong><span>${esc(ctx.head)} · ${esc(ctx.date)} 提交</span></div>` : ''}
      ${merge ? `<div><b>develop 最新提交</b>${merge}<a href="?view=develop#wave-board">查看合并后看板</a></div>` : ''}
      ${sources[key] ? `<div><b>${key} 任务台账</b><span>${esc(review)}</span>
        <a href="${esc('../../'+sources[key].snapshotPrefix+'planning/ISSUE_CATALOG.csv')}">查看台账</a></div>` : ''}
      ${previews ? `<div><b>UI 预览</b>${previews}</div>` : ''}
    </section>`;
  }

  function branchPanelHtml() {
    const options = scopeOptions.map(([key,title])=>[key,title,...({local:['monitor','blue'],develop:['layers','indigo'],main:['flag','teal']})[key]]);
    return `<section class="branch-panel" style="--branch-count:${options.length}" aria-label="研发进度视角">
      ${options.map(([key, title, ic, col]) => {
        const snap = sources[key], b = remote?.[key];
        const done = snap?.counts.DONE || 0, total = snap?.tasks.length || 0;
        const ratio = Math.round(100 * done / Math.max(1,total));
        const wave = snap?.waveProgress?.wave;
        const active = key === 'local' && snap.counts.IN_PROGRESS;
        const note = key === 'local'
          ? [wave && 'Wave '+wave, active ? '进行中 '+active+' 项' : (activity?.base ? '基于 develop' : snap.branch)]
          : [key, b?.tag || 'CI ' + (ciText[b?.ci] || '未知')];
        if (snap && !active) note.push(snap.head);
        return `<button class="branch-card source-${key}" data-source="${key}" aria-pressed="${scope === key}" ${snap ? '' : 'disabled'}>
          ${tile(ic,col)}<span><b>${title} <em>${esc(snap?.phase || '')}</em></b>
          <small class="${active ? 'source-active' : ''}">${snap ? esc(note.filter(Boolean).join(' · ')) : '等待首次远端同步'}</small>
          ${snap ? `<span class="source-track"><i style="width:${ratio}%"></i></span>` : ''}</span>
          ${snap ? `<span class="source-count"><strong>${done}</strong> / ${total}<small>已完成 / 登记</small></span>` : ''}
        </button>`;
      }).join('')}
      <div class="branch-meta"><span class="branch-meta-left" id="sync-health">
        <i class="sync-dot local"></i>${lanReadOnly ? "主机生成 " + esc(bundle.time) : "本地每 5 秒检查"} · 远端上次快照 ${esc(remote?.generated || '等待同步')}
      </span>
      <span class="branch-meta-actions">
        ${!lanReadOnly && shareURL ? `<a href="${esc(shareURL)}" target="_blank" rel="noopener noreferrer" title="同网段免密码访问">只读分享 · ${esc(new URL(shareURL).host)}</a>` : ''}
        ${lanReadOnly ? '<span class="ov-tag READY">局域网只读</span>' : `<button class="sync-console-btn" data-sync-console><i class="sync-dot local" id="sync-btn-dot"></i>守护进程控制台</button>`}
      </span></div>
    </section>`;
  }

  function openBranchDetail(key) {
    if (!remote) return;
    const b = remote[key], dev = key === 'develop';
    const missing = (remote.develop.done || []).filter(id => !(remote.main.done || []).includes(id));
    open((dev ? '研发集成版本' : '主分支发布版本') + ' · ' + key, `
      <p><b>${esc(b.tag || sources[key].phase)}</b> · 提交 <code>${esc(b.sha.slice(0, 7))}</code> · 台账日期 ${esc(b.updated || '未知')}<br>
      ${esc(b.phase || '状态未解析')}</p>
      <dl class="ov-kv">
        <dt>任务统计</dt><dd>台账登记 ${b.total} 项 · 完成 ${b.done.length} 项${b.superseded ? ' · 已替代 ' + b.superseded + ' 项' : ''}</dd>
        <dt>对应 CI</dt><dd>${esc(ciText[b.ci] || b.ci)}${b.run ? ' · ' + github('actions/runs/' + b.run, '查看 Run #' + b.run) : '（按当前提交精确匹配）'}</dd>
        <dt>最近 PR</dt><dd>${b.pr ? github('pull/' + b.pr, 'PR #' + b.pr) : (b.prUnavailable ? '无权限或暂未获取' : '未匹配合并 PR')}</dd>
        <dt>标签</dt><dd>${esc(b.tag || '无版本标签指向该提交')}</dd>
      </dl>
      <div class="branch-links">
        ${github('tree/' + key, 'GitHub 分支')}
        ${github('commit/' + b.sha, 'Commit ' + b.sha.slice(0, 7))}
        ${github('compare/main...develop', '分支对比')}
        ${github('blob/' + b.sha + '/WORK_STATE.md', 'WORK_STATE')}
      </div>
      <h3>分支差异提示</h3>
      <p>develop 独有 ${remote.ahead} 个提交，main 独有 ${remote.behind} 个提交（Squash / Cherry-pick 情形下仅凭 SHA 不可判定业务能力缺失，请结合台账与 PR 核对）。</p>
      <p>develop 已 DONE、main 台账尚未确认的任务：<b>${esc(missing.join('、') || '无（两分支台账已对齐）')}</b></p>
      <h3>近期提交（--first-parent）</h3>
      ${(b.recent || []).map(([day, sha, title]) => `<p><small>${esc(day)} · ${esc(sha.slice(0, 7))}</small>${github('commit/' + sha, title)}</p>`).join('')}
      <small>提示：合入 main 不代表已完成代码签名、自动更新源部署或全部真机验收。</small>
    `);
  }

  /* LOCAL_CONTROL_BEGIN */
  const panelToken = (document.querySelector('meta[name="mc-canvas-token"]')?.getAttribute('content') || '').trim();
  const hasLivePanel = Boolean(panelToken);
  const projectRootHint = '.'; // Run commands from the repository root.
  let liveSyncState = null;
  let syncConsoleTimer = 0;
  let syncConsoleMsg = '';
  let syncConsoleErr = false;
  let syncConsoleBusy = false;

  function setDot(dotClass) {
    const btnDot = board.querySelector('#sync-btn-dot');
    if (btnDot) btnDot.className = dotClass;
  }

  function renderSyncConsoleBody() {
    const s = liveSyncState || {};
    const running = Boolean(s.active ?? s.watching);
    const failed = Boolean(s.error);
    const stateText = failed ? `异常（${s.error}）` : (running ? '运行中' : '未运行');
    const devSha = s.heads?.develop ? String(s.heads.develop).slice(0, 7) : (remote?.develop?.sha?.slice(0, 7) || '-');
    const mainSha = s.heads?.main ? String(s.heads.main).slice(0, 7) : (remote?.main?.sha?.slice(0, 7) || '-');
    const cmdPanel = `python "${projectRootHint}\\scripts\\canvas_panel.py"`;
    const cmdStart = `powershell -ExecutionPolicy Bypass -File "${projectRootHint}\\scripts\\Manage-CanvasSync.ps1" -Action start`;
    const cmdStop = `powershell -ExecutionPolicy Bypass -File "${projectRootHint}\\scripts\\Manage-CanvasSync.ps1" -Action stop`;
    const cmdStatus = `powershell -ExecutionPolicy Bypass -File "${projectRootHint}\\scripts\\Manage-CanvasSync.ps1" -Action status`;
    const logs = Array.isArray(s.logs) && s.logs.length ? s.logs.join('\n') : '（暂无日志记录）';
    const msgHtml = syncConsoleMsg
      ? `<p class="sync-console-msg${syncConsoleErr ? ' err' : ''}">${esc(syncConsoleMsg)}</p>`
      : '';

    const controlsHtml = hasLivePanel
      ? `<div class="sync-console-actions">
          <button type="button" class="sync-console-btn-action primary" data-sync-op="start" ${syncConsoleBusy || running ? 'disabled' : ''}>▶ 启动守护</button>
          <button type="button" class="sync-console-btn-action danger" data-sync-op="stop" ${syncConsoleBusy || !running ? 'disabled' : ''}>■ 停止守护</button>
          <button type="button" class="sync-console-btn-action" data-sync-op="once" ${syncConsoleBusy || s.syncOnce?.running ? 'disabled' : ''}>${s.syncOnce?.running ? '同步中…' : '↻ 立即同步一次'}</button>
          <button type="button" class="sync-console-btn-action" data-sync-op="refresh" ${syncConsoleBusy ? 'disabled' : ''}>刷新状态</button>
        </div>
        ${msgHtml}
        <h3>实时日志（sync.log，每 3 秒自动刷新）</h3>
        <pre class="sync-console-log" id="sync-console-log">${esc(logs)}</pre>`
      : `<div class="note">当前通过本地 <code>file://</code> 直接打开 HTML；浏览器安全沙箱禁止网页直接拉起 Windows 进程。如需在页面内一键启停并查看实时日志，请双击运行 <code>scripts\\启动研发全景控制台.bat</code>（仅监听本机 <code>127.0.0.1</code>）。</div>
        <h3>一键复制完整路径命令（任意 PowerShell 目录可用）</h3>
        <div class="sync-cmd-box"><code>${esc(cmdPanel)}</code><button type="button" class="sync-console-btn-action" data-copy-cmd="${esc(cmdPanel)}">复制控制台</button></div>
        <div class="sync-cmd-box"><code>${esc(cmdStart)}</code><button type="button" class="sync-console-btn-action primary" data-copy-cmd="${esc(cmdStart)}">复制启动</button></div>
        <div class="sync-cmd-box"><code>${esc(cmdStatus)}</code><button type="button" class="sync-console-btn-action" data-copy-cmd="${esc(cmdStatus)}">复制状态</button></div>
        <div class="sync-cmd-box"><code>${esc(cmdStop)}</code><button type="button" class="sync-console-btn-action danger" data-copy-cmd="${esc(cmdStop)}">复制停止</button></div>
        ${msgHtml}`;

    return `<div class="sync-console-grid">
      <div><span>运行状态</span><b>${esc(stateText)}</b></div>
      <div><span>PID / 间隔</span><b>${esc(s.pid || '-')} / ${esc(s.interval || cfg.sync?.intervalSeconds || 120)}s</b></div>
      <div><span>本地检查 · 5 秒</span><b>${esc(s.localChecked || '等待中')}</b></div>
      <div><span>远端同步</span><b>${s.syncing ? '正在拉取' : esc(s.remoteError || (s.lastSuccess ? '已有快照' : '等待中'))}</b></div>
      <div><span>远端检查</span><b>${esc(s.checked || '未知')}</b></div>
      <div><span>远端成功</span><b>${esc(s.lastSuccess || '未知')}</b></div>
      <div><span>分支快照</span><b>dev ${esc(devSha)} · main ${esc(mainSha)}</b></div>
      <div><span>开机自启</span><b>${s.loginEnabled === true ? '已启用' : (s.loginEnabled === false ? '未启用' : '未知')}</b></div>
    </div>
    ${controlsHtml}`;
  }

  function updateSyncConsoleIfOpen() {
    if (!dialog.open) return;
    const body = dialog.querySelector('#sync-console-body');
    if (!body) return;
    const logEl = body.querySelector('#sync-console-log');
    const wasNearBottom = logEl ? (logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 30) : true;
    body.innerHTML = renderSyncConsoleBody();
    const nextLog = body.querySelector('#sync-console-log');
    if (nextLog && wasNearBottom) nextLog.scrollTop = nextLog.scrollHeight;
  }

  async function fetchLivePanelStatus() {
    if (!hasLivePanel) return;
    try {
      const res = await fetch('/api/status', {cache: 'no-store'});
      if (!res.ok) { delivery.setPulse({error:true}); return; }

      const info = await res.json();
      liveSyncState = info;
      delivery.setPulse(info);
      const failed = Boolean(info.error);
      const running = Boolean(info.active ?? info.watching);
      const dotClass = failed ? 'sync-dot err' : (running ? 'sync-dot' : 'sync-dot warn');
      setDot(dotClass);
      const output = board.querySelector('#sync-health');
      if (output) {
        const msg = !running ? '后台监听未运行' : info.localError ? '生成失败 · ' + info.localError :
          info.remoteError ? '远端连接失败，保留快照 · 本地继续同步' :
          '本地 5s · 远端 ' + (info.syncing ? '同步中' : (info.interval || 120) + 's');
        const loginNote = info.loginEnabled === true ? ' · 已启用登录自启' : '';
        output.innerHTML = `<i class="${dotClass}"></i><span>${esc(msg)} · 远端成功 ${esc(info.lastSuccess || '等待中')}${loginNote}</span>`;
      }
      updateSyncConsoleIfOpen();

    } catch {
      delivery.setPulse({error:true});
    }
  }

  async function runSyncPanelOp(op) {
    if (!hasLivePanel) return;
    if (op === 'refresh') {
      await fetchLivePanelStatus();
      syncConsoleMsg = '已刷新实时状态';
      syncConsoleErr = false;
      updateSyncConsoleIfOpen();
      return;
    }
    syncConsoleBusy = true;
    syncConsoleMsg = op === 'start' ? '正在启动同步守护进程…' : (op === 'stop' ? '正在发送停止信号…' : '正在触发一次立即同步…');
    syncConsoleErr = false;
    updateSyncConsoleIfOpen();
    try {
      const endpoint = op === 'start' ? '/api/start' : (op === 'stop' ? '/api/stop' : '/api/sync-once');
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-MC-Canvas-Token': panelToken},
        body: '{}',
      });
      const dataRes = await res.json();
      if (dataRes.status) liveSyncState = dataRes.status;
      syncConsoleErr = !dataRes.ok;
      syncConsoleMsg = dataRes.message || (dataRes.ok ? '操作已执行' : '操作失败');
    } catch (err) {
      syncConsoleErr = true;
      syncConsoleMsg = `请求失败：${err.message || err}`;
    } finally {
      syncConsoleBusy = false;
      await fetchLivePanelStatus();
      updateSyncConsoleIfOpen();
    }
  }

  function openSyncConsole() {
    syncConsoleMsg = '';
    syncConsoleErr = false;
    open('同步守护进程控制台', `<div id="sync-console-body">${renderSyncConsoleBody()}</div>`);
    if (hasLivePanel) {
      void fetchLivePanelStatus();
      clearInterval(syncConsoleTimer);
      syncConsoleTimer = setInterval(() => {
        if (!dialog.open || !dialog.querySelector('#sync-console-body')) {
          clearInterval(syncConsoleTimer);
          syncConsoleTimer = 0;
          return;
        }
        void fetchLivePanelStatus();
      }, 3000);
    }
  }

  function observeSync() {
    const output = board.querySelector('#sync-health');
    if (!output) return;
    if (hasLivePanel) {
      void fetchLivePanelStatus();
      setInterval(() => {
        if (!document.hidden) void fetchLivePanelStatus();
      }, 10000);
      return;
    }
    let probe, probeTimer = 0;
    const snapDir = cfg.sync?.snapshotDir || 'tmp/mc-canvas';
    const intervalSec = cfg.sync?.intervalSeconds || 120;
    const staleMs = (cfg.sync?.staleSeconds || 360) * 1000;
    function clearProbe() { clearTimeout(probeTimer); probeTimer = 0; probe?.remove(); probe = null; }
    function check() {
      if (document.hidden || probe) return;
      probe = document.createElement('iframe');
      probe.hidden = true;
      probe.setAttribute('sandbox', 'allow-scripts');
      probe.src = `../../${snapDir}/status.html?check=${Date.now()}`;
      document.body.append(probe);
      probeTimer = setTimeout(() => {clearProbe(); delivery.setPulse(null);}, 4000);
    }
    window.addEventListener('message', event => {
      if (!probe || event.source !== probe.contentWindow || event.data?.kind !== 'mc-sync') return;
      const {checked, lastSuccess, failed, error, watching, loginEnabled} = event.data;
      liveSyncState = Object.assign({}, liveSyncState, {localChecked:event.data.localChecked, checked, lastSuccess, error: failed ? (error || '网络异常') : null, watching, loginEnabled});
      delivery.setPulse(liveSyncState);
      const refTime = lastSuccess || checked;
      const age = refTime ? (Date.now() - Date.parse(String(refTime).replace(' ', 'T') + '+08:00')) : Infinity;
      const stale = Number.isFinite(age) && age > staleMs;
      let dotClass = 'sync-dot', msg = '';
      if (failed) { dotClass = 'sync-dot err'; msg = `同步失败（${error || '网络异常'}），已保留上次成功快照`; }
      else if (!watching) { dotClass = 'sync-dot warn'; msg = '后台监听未运行'; }
      else if (stale) { dotClass = 'sync-dot warn'; msg = '同步延迟，数据可能已过期'; }
      else { msg = `每 ${Math.round(intervalSec / 60)} 分钟同步`; }
      setDot(dotClass);
      const loginNote = loginEnabled === true ? ' · 已启用登录自启' : (loginEnabled === false ? ' · 未启用自启' : '');
      output.innerHTML = `<i class="${dotClass}"></i><span>${esc(msg)} · 上次成功 ${esc(lastSuccess || checked || '未知')}${loginNote}</span>`;
      updateSyncConsoleIfOpen();
      clearProbe();
    });
    check();
    setInterval(check, ((cfg.sync && cfg.sync.heartbeatSeconds) || 30) * 1000);
    document.addEventListener('visibilitychange', check);
  }

  /* LOCAL_CONTROL_END */
  function fileRows(entries) {
    return (entries || []).filter(([, path, note]) => files.has(path) || note === '本地未提交').map(([title, path, note]) => {
      const idx = files.get(path);
      if (lanReadOnly) return `<div class="ov-document"><span><b>${esc(title)}</b><small>${esc(path)}</small></span>
          ${idx !== undefined ? `<button data-relation="${idx}">看关系</button>` : ''}</div>`;
      const localOnly = note === '本地未提交' || (!files.has(path) && path.startsWith('planning/progress/2026-12-22/'));
      return `<div class="ov-document">
        <a href="${url(path, localOnly)}" target="_blank" rel="noopener">${icon('file')}<span>
          <b>${esc(title)} ${icon('out')}${note ? `<span class="ov-doc-group">${esc(note)}</span>` : ''}</b>
          <small>${esc(path)}</small>
        </span></a>
        ${idx !== undefined ? `<button data-relation="${idx}" aria-label="查看${esc(title)}的文件关系">看关系</button>` : ''}
      </div>`;
    }).join('');
  }
  function taskRows(list) {
    return (list || []).map(t => `<button class="ov-task" data-task="${esc(t.id)}">
      <span><small>${esc(t.id)}${t.wave ? ' · W' + esc(t.wave) : ''}</small>${esc(t.t)}</span>
      ${statusTag(t.norm)}${icon('right')}
    </button>`).join('');
  }

  const dialog = document.createElement('dialog');
  dialog.id = 'project-detail';
  dialog.setAttribute('aria-labelledby', 'ov-title');
  document.body.append(dialog);
  let historyStack = [];
  function open(title, content) {
    if (!dialog.open) historyStack = [];
    else historyStack.push({html: dialog.innerHTML, scroll: dialog.scrollTop});
    dialog.innerHTML = `<div class="ov-dialog-head">
      ${historyStack.length ? `<button aria-label="返回" data-back>${icon('back')}</button>` : ''}
      <h2 id="ov-title">${esc(title)}</h2>
      <button aria-label="关闭" data-close>${icon('close')}</button>
    </div><div class="ov-body">${content}</div>`;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
    dialog.querySelector('button')?.focus({preventScroll: true});
  }

  const featureMap = mountFeatureMap({cfg, data, tasks, files, esc, tile, icon, open, taskRows, fileRows});

  const board = document.createElement('main');
  board.id = 'project-home';
  board.hidden = true;
  // Snapshot-bound dates keep the offline page and both remote branches comparable.
  const delivery = createDelivery({data,items,scope,scopeLabel,esc,icon,open,dialog,taskRows,fileRows,github,ciText});
  const stats = data.dashboard;
  const days = stats?.days || [];
  const commits = days.map(day => data.history?.[day] || []);
  const today = [...(commits.at(-1) || [])].reverse().sort((a,b) => b[3].localeCompare(a[3]));
  const acceptance = delivery.openQA;
  const blocked = items.filter(t => t.norm === 'BLOCKED');
  const drift = Object.entries(data.evidenceMeta || {}).filter(([,x]) => x.missing || x.fingerprintChanged);
  const failedCI = ['develop','main'].filter(k => (scope === 'local' || scope === k) &&
    ['failure','timed_out'].includes(remote?.[k]?.ci));
  const riskCount = drift.length + blocked.length + failedCI.length;
  const fmt = n => n == null ? '—' : n.toLocaleString('zh-CN');
  const commitRows = rows => rows.map(([sha,title,,time]) =>
    `<div class="dash-event"><time>${esc(time)}</time><code>${esc(sha)}</code><span title="${esc(title)}">${esc(title)}</span></div>`).join('');
  function trend(kind) {
    const tasksLine = kind === 'done';
    const values = tasksLine ? stats.done : commits.map(rows => rows.length);
    const max = Math.max(1,...values.filter(Number.isFinite));
    const top = Math.ceil(max/4)*4;
    const y = n => 118 - n*108/top;
    const x = i => i*18+9;
    const lines = values.map((n,i) => n == null ? '' : `${values[i-1] == null ? 'M' : 'L'}${x(i)} ${y(n)}`).join(' ');
    const series = tasksLine ? `<defs><linearGradient id="doneFill" x2="0" y2="1"><stop stop-color="#14b8a6" stop-opacity=".22"/><stop offset="1" stop-color="#14b8a6" stop-opacity=".02"/></linearGradient></defs>
      ${values.every(Number.isFinite) ? `<path d="${lines} L531 118 H9 Z" fill="url(#doneFill)"/>` : ''}
      <path d="${lines}" stroke="#0d9488" stroke-width="2.6" stroke-linejoin="round" fill="none"/>
      ${values.map((n,i) => n!=null && (values[i-1]==null || n!==values[i-1] || i===29) ? `<circle cx="${x(i)}" cy="${y(n)}" r="3.2" stroke="white" stroke-width="1.4" fill="#0d9488"/>` : '').join('')}`
      : values.map((n,i) => n ? `<rect x="${x(i)-5.5}" width="11" y="${y(n)}" height="${118-y(n)}" fill="${i===29?'#1d4ed8':'#6895fa'}" rx="3"/>` : '').join('');
    const title = tasksLine ? '已完成任务' : '代码提交';
    return `<article class="dash-chart ${kind}"><div class="dash-chart-title"><b>${title}</b><span>${tasksLine ? '当前 ' + doneCount + ' 项' : '累计 ' + fmt(values.reduce((a,b)=>a+b,0)) + ' 次'}</span></div>
      <div class="dash-plot">
        <svg viewBox="0 0 540 128" preserveAspectRatio="none" aria-hidden="true">
        ${[0,1,2,3,4].map(i=>`<path d="M0 ${10+i*27}h540" stroke="#e4eaf3" stroke-dasharray="4 3"/>`).join('')}${series}</svg>
        ${[0,1,2,3,4].map(i=>`<small style="top:${10+i*27}px">${top*(4-i)/4}</small>`).join('')}
        ${days.map((day,i) => `<button data-dash-day="${i}" aria-label="${day} ${title} ${fmt(values[i])}" style="left:${100*i/30}%"><span>${day.slice(5)} · ${fmt(values[i])}</span></button>`).join('')}
      </div><div class="dash-dates">${[0,6,12,18,24,29].map(i=>`<span>${days[i].slice(5).replace('-','/')}</span>`).join('')}</div></article>`;
  }
  function cockpit() {
    if (!stats) return '';
    const changes = stats.changes;
    const metrics = [
      ['今日提交',fmt(today.length),'次','layers','today','blue'],
      ['修改文件',fmt(changes?.files),'份','fileText','stats','indigo'],
      ['新增代码',changes ? '+'+fmt(changes.added) : '—',changes ? '−'+fmt(changes.removed)+' 行' : '行','code','stats','teal'],
      ['当前风险',riskCount,'项','alert','risk','orange'],
      ['待核验任务',acceptance.length,'项','check','qa','purple']
    ];
    return `<section class="dash" aria-label="研发驾驶舱">
      <div class="dash-metrics">${metrics.map(([title,value,unit,ic,key,col]) =>
        `<button data-dash="${key}">${tile(ic,col)}<span>${title}<b>${value} <small>${unit}</small></b></span></button>`).join('')}</div>
      <section class="ov-panel dash-trend">
        <div class="ov-heading"><h2>近 30 天研发趋势</h2><small>北京时间 · ${days[0]} 至 ${days.at(-1)}</small><button data-dash="stats">统计口径 ${icon('right')}</button></div>
        <div class="dash-pair">${trend('commits')}${trend('done')}</div>
      </section>
      <div class="dash-pair">
        <section class="ov-panel dash-feed"><div class="ov-heading"><h2>今日研发动态</h2><button data-dash="today">查看全部 ${icon('right')}</button></div>
        ${today.length ? commitRows(today.slice(0,4)) : '<p>当前分支今天暂无提交。</p><button data-dash="history">回看最近一次提交 →</button>'}</section>
        <section class="ov-panel dash-feed"><div class="ov-heading"><h2>需要关注</h2><button data-dash="attention">查看明细 ${icon('right')}</button></div>
        ${[[riskCount,'risk','alert','风险核对',`证据 ${drift.length} · 阻塞 ${blocked.length} · CI 失败 ${failedCI.length}`],
          [acceptance.length,'qa','check','待核验',acceptance[0]?.t],
          [data.blocks.length,'decisions','flag','待裁决',data.blocks.map(x=>x[2].split(' · ')[0]).join(' / ')]].filter(row=>row[0]).map(([n,key,ic,name,note])=>
          `<button class="dash-focus" data-dash="${key}">${icon(ic)}<b>${name} · ${n}</b><span>${esc(note)}</span>${icon('right')}</button>`).join('') || '<p>当前未发现以上待办。</p>'}</section>
      </div></section>`;
  }
  function dashDetail(key) {
    if (key==='stats') return open('驾驶舱统计口径', `<p>按北京时间、当前视角的提交时间统计。提交数包含合并提交。文件数按今日非合并提交中涉及的路径去重，含文档、增删和二进制文件。</p>
      <p>增删行汇总今日非合并提交中的 Python、TypeScript、JavaScript、HTML、CSS、SQL 和脚本文件，包含注释和空行。同一行多次编辑会多次计数。未提交的编辑不计入 Git 统计。</p>
      <p>任务趋势取分支第一父链上每日最后一版台账的 DONE 总数，未变更日沿用上次记录，今天取当前视角的台账。本地包含尚未提交的台账修改。缺少数据时显示 —。</p>
      <p>风险为变更或缺失的证据文件、受阻任务和已知失败或超时的 CI 之和。本地视角参考两个远端分支。待核验汇集未完成的 QA、阻塞任务和报告含未执行项的在途任务，实际验收结论请查报告。</p>`);
    if (key==='today' || key==='history') {
      const i = key==='today' ? 29 : commits.findLastIndex(rows=>rows.length);
      return open('研发动态 · '+(days[i]||scopeLabel), commitRows(i<0 ? [] : [...commits[i]].reverse()) || '<p>暂无提交记录。</p>');
    }
    const risk = `<h3>风险核对 · ${riskCount}</h3><p>证据变化需复核原结论。CI 未知或未执行时，不计入失败数。</p>
      ${failedCI.map(k=>`<button data-branch="${k}">${k} CI · ${ciText[remote[k].ci]}</button>`).join('')}
      ${taskRows(blocked)}${drift.map(([p,m])=>`<p>${m.missing?'缺失':'已变更'} · ${esc(p)}</p>`).join('')}`;
    const qa = `<h3>待核验任务 · ${acceptance.length}</h3>${taskRows(acceptance)}`;
    const decisions = `<h3>待裁决 · ${data.blocks.length}</h3>${data.blocks.map(x=>`<p>${esc(x[2])}</p>`).join('')}`;
    open(scopeLabel+' · 需要关注', ({risk,qa,decisions})[key] || risk+qa+decisions);
  }

  const localBannerHtml = (localOverlay && localOverlay.dirtyCount > 0) ? `
    <div class="ov-local-banner" role="status">
      <span><b>本地未提交工作区</b></span>
      <span class="ov-local-text">${esc(localOverlay.headline || '检测到未提交修改')}（共 ${localOverlay.dirtyCount} 个改动/未跟踪文件${localOverlay.deltaTasks?.length ? '，台账新增 ' + localOverlay.deltaTasks.length + ' 项任务' : ''}）。已合并版本和正式版本各自按远端快照统计。</span>
      <button data-local-detail>查看本地差异 ${icon('right')}</button>
    </div>
  ` : '';

  const waveBoard = createWaveBoard({data,items,scope,esc,icon,label,open,fileRows,taskRows,handle,delivery});
  const waveGuide = createWaveGuide({data, scope, esc, icon, link});
  const studio = createStudio({data,items,scope,scopeLabel,esc,icon,open,fileRows,taskRows,handle,delivery,featureMap,github,ciText});
  board.innerHTML = `<div class="ov-wrap">
    <section class="ov-hero">
      <div class="ov-hero-bg" aria-hidden="true"></div>
      <div class="ov-intro">
        <div class="ov-hero-eyebrow">
          <span class="ov-ver-badge">${scope === 'local' ? '最新版本' : scopeLabel} · ${esc(data.phase || '待确认')} · ${esc(data.phaseName || '待确认')}</span>
          <span class="ov-phase-badge">${lanReadOnly ? '局域网只读 · 自动刷新' : 'Windows 桌面端 · 本地优先'}</span>
          ${waveGuide.homeStatus}
        </div>
        <h1>研发驾驶舱</h1>

        <div class="ov-hero-actions">
          <button class="ov-primary" data-rules>${icon('book')}产品说明</button>
          <button data-tab="${WAVE_BOARD}">${icon('layers')}Wave 看板</button>
          <button class="wg-entry" data-tab="${WAVE}">${icon('flag')}${esc(waveGuide.label)}${icon('right')}</button>
          <button data-timeline>${icon('clock')}项目时间轴</button>
          <button data-tab="2">${icon('layers')}任务依赖</button>
          <button data-sync-info>${icon('flag')}同步与快照</button>
        </div>
      </div>
      <div class="ov-art" aria-hidden="true">
        <img src="__HERO_ART__" alt="">
      </div>
    </section>
    ${latestActivity()}
    ${branchPanelHtml()}
    ${delivery.strip()}
    ${studio.shortcuts()}
    ${cockpit()}
    ${(data.warnings || []).map(w => `<p class="ov-warning">${esc(w)}</p>`).join('')}
    ${localBannerHtml}
    ${featureMap.renderHtml()}
    <section class="ov-panel ov-history" aria-label="项目时间轴"></section>
    <div class="ov-grid">
      <section class="ov-panel">
        <div class="ov-heading">
          <h2>任务进度</h2>
          <span class="ov-phase">${esc(data.phase || '—')} · ${scopeLabel}</span>
          <button data-list="all">全部任务 ${icon('right')}</button>
        </div>
        ${ringHtml()}
      </section>
      <section class="ov-panel">
        <div class="ov-heading">
          <h2>下一步重点（${activeNextSteps.length} 项）</h2>
          <button data-tab="2">依赖图 ${icon('right')}</button>
        </div>
        <div class="ov-actions">${renderNextSteps()}</div>
      </section>
    </div>
    <section class="ov-topics">
      <div class="ov-heading">
        <h2>按业务功能找文件</h2>
        <button data-act-clear>全部 ${data.files.length} 份文件 ${icon('right')}</button>
      </div>
      <div class="ov-tiles">
        ${features.map((f, i) => `<button data-topic="${i}">
          ${tile(f.icon, f.color)}
          <span><b>${esc(f.name)}</b><small>${(f.taskIds || []).filter(id => tasks.has(id)).length} 项任务 · ${(f.keyFiles || []).filter(([,p]) => files.has(p)).length} 份文件</small></span>
        </button>`).join('')}
      </div>
    </section>
    <section class="ov-shortcuts">
      <h2>常用资料</h2>
      ${quickSources.map(s => lanReadOnly
        ? (files.has(s.path) ? `<button data-relation="${files.get(s.path)}">${icon(s.icon)} ${esc(s.label)}</button>` : '')
        : link(s.path, icon(s.icon) + esc(s.label))).join('')}
    </section>
    <p class="ov-nongoals"><b>V1 明确不做：</b>${esc((cfg.nonGoals || []).join(' · '))}</p>
    <footer>
      <span>台账日期 ${esc(data.state?.UPDATED_AT || '未知')}</span>
      <span>${esc(data.branch)} · ${esc(data.head)}</span>
      <button data-sync-info>${icon('clock')}${scopeLabel} ${esc((data.time || '').slice(0, 16))}</button>
    </footer>
  </div>`;

  const canvasMain = document.getElementById('canvas-main');
  canvasMain.before(board, waveGuide.el, waveBoard.el, studio.el);
  if (!lanReadOnly) observeSync();

  const nav = document.querySelector('nav');
  nav.setAttribute('aria-label', '项目视图');
  nav.insertAdjacentHTML('afterbegin', `<button data-tab="${home}">项目总览</button><button data-tab="${STUDIO}">研发中心</button><button data-tab="${WAVE_BOARD}">Wave 看板</button><button data-tab="${WAVE}">Wave 进度</button>`);
  const brand = document.querySelector('.brand');
  brand.innerHTML = `<button data-tab="${home}"><span class="mc-logo"><img src="__BRAND_EMBLEM__" alt=""></span><span class="mc-brand-text">${esc(project.brandShort || 'Meeting Copilot · 研发全景')}</span></button>`;
  document.querySelector('#search').placeholder = '搜功能、文件、任务';
  if (window.innerWidth <= 520) document.querySelector('#search').placeholder = '搜功能或任务';
  window.addEventListener('resize', () => {
    const inp = document.querySelector('#search');
    if (inp) inp.placeholder = window.innerWidth <= 520 ? '搜功能或任务' : '搜功能、文件、任务';
  });
  document.querySelector('.search').insertAdjacentHTML('afterbegin', icon('search') + '<kbd>/</kbd>');

  function openTaskDetail(t) {
    const related = features.filter(f => (f.taskIds || []).includes(t.id));
    const downstream = items.filter(x => (x.requires || []).includes(t.id));
    const ownerMap = {frontend:'前端 / 桌面端', backend:'后端 / 本地服务', qa:'测试 / QA', design:'设计', 'backend+frontend':'跨端协同'};
    const depHtml = (t.requires || []).length
      ? (t.requires || []).map(rid => {
          const ref = tasks.get(rid);
          if (ref) return taskRows([ref]);
          const gate = (data.gates || []).find(g => g.id === rid);
          return `<p class="ov-dep">${esc(rid)}${gate ? ' · ' + esc(gate.t) + '（' + esc(gate.desc) + '）' : ' · 前置条件'}</p>`;
        }).join('')
      : '<p>无登记前置条件。</p>';
    const evDocs = (t.ev || []).map(([p]) => [p.startsWith('planning/progress/') ? '验收资料' : '台账/证据依据', p]);
    if (t.localOnly) {
      return `<div class="ov-meta">${statusTag(t.norm)} ${esc(t.id)} · ${esc(ownerMap[t.owner] || t.owner || '')} · 本地未提交</div>
        <p>该任务存在于当前本地工作区未提交的 <code>planning/ISSUE_CATALOG.csv</code> 中，尚未进入远端 <code>origin/develop</code> 快照。</p>
        <h3>前置依赖</h3>${depHtml}
        <h3>来源</h3>${fileRows([['本地任务台账', 'planning/ISSUE_CATALOG.csv', '本地未提交'], ...evDocs])}`;
    }
    return `<div class="ov-meta">${statusTag(t.norm)} ${esc(t.id)} · ${esc(ownerMap[t.owner] || t.owner || '')}${t.wave ? ' · 第 ' + esc(t.wave) + ' 波' : ''}</div>
      ${t.notExecuted ? '<p>引用报告含未执行项，需核对适用版本和后续补测。</p>' : ''}
      ${t.reportMissing ? '<p>本视角未收录所引报告，请核对路径。</p>' : ''}
      ${(t.d || []).map(s => `<p>${esc(s)}</p>`).join('')}
      <div class="ov-links">
        ${t.idx >= 0 ? `<button data-graph="${t.idx}">在依赖图中定位并聚焦 ${icon('arrow')}</button>` : ''}
        ${related.map(f => `<button data-topic="${features.indexOf(f)}">${esc(f.name)} ${icon('right')}</button>`).join('')}
      </div>
      <h3>前置依赖</h3>${depHtml}
      ${downstream.length ? '<h3>后续依赖它的任务</h3>' + taskRows(downstream.slice(0, 12)) : ''}
      <h3>核对依据</h3>${fileRows(evDocs.length ? evDocs : [['任务主台账', 'planning/ISSUE_CATALOG.csv']])}`;
  }

  function openList(filter) {
    const all = filter === 'all';
    const group = items.filter(t => all || t.norm === filter).sort((a, b) => a.id.localeCompare(b.id));
    open(`${all ? '全部登记任务' : (label[filter] || filter)} · ${group.length} 项`, `
      <p>${scopeLabel}共登记 <b>${items.length}</b> 项任务（已去重，排除已替代后分母 ${activeTotal}）。${localOverlay?.deltaTasks?.length ? `本地未提交新增 ${localOverlay.deltaTasks.length} 项另列于下方「本地差异」。` : ''}</p>
      ${filter === 'BACKLOG' ? fileRows([['M17-QA-003 真机验收任务卡', 'planning/issues/wave-17/M17-QA-003.md'], ['待决事项', 'planning/OPEN_DECISIONS.md']]) : ''}
      ${taskRows(group)}
      <h3>台账来源</h3>${fileRows([['任务主台账', 'planning/ISSUE_CATALOG.csv'], ['项目当前状态', 'WORK_STATE.md']])}
    `);
  }

  function openTopic(idx) {
    const f = features[idx]; if (!f) return;
    const fTasks = (f.taskIds || []).map(id => tasks.get(id)).filter(Boolean);
    const groups = [
      ['产品需求 / 契约 / 设计', ['prd','contract','db','docs']],
      ['桌面端 / 前端实现', ['electron','frontend']],
      ['本地后端 / AI 与外部服务', ['backend','ai']],
      ['测试 / 脚本 / 验收证据', ['test','script','evidence']]
    ];
    const docSections = groups.map(([labelText, kinds]) => {
      const list = (f.keyFiles || []).filter(([,,k]) => kinds.includes(k)).map(([t, p, k]) => [t, p, k]);
      return list.length ? `<h3>${labelText}</h3>${fileRows(list)}` : '';
    }).join('');
    open(f.name, `
      <p>${esc(f.summary)}</p>
      <p class="map-note"><b>当前卡点：</b>${esc(f.blocker)}</p>
      <h3>关联任务（${fTasks.length} 项）</h3>
      ${fTasks.length ? taskRows(fTasks) : '<p>暂无关联任务。</p>'}
      ${docSections}
    `);
  }

  function openNextStep(id) {
    const item = activeNextSteps.find(x => x.id === id);
    if (item?.task) return open(item.title, openTaskDetail(tasks.get(id)));
    if (!item) return;
    const relTasks = (item.taskIds || []).map(tid => tasks.get(tid) || localTaskMap.get(tid)).filter(Boolean);
    const docs = (item.docs || []).map(([t, p]) => [t, p, (!files.has(p) && (p.startsWith('planning/progress/2026-12-22/') || p === 'planning/WAVE_21_PLAN.md')) ? '本地未提交' : '']);
    open(item.title, `
      <div class="ov-meta"><span class="ov-tag ${item.statusTag || 'READY'}">${esc(item.statusText || '待推进')}</span></div>
      <dl class="ov-kv">
        <dt>为什么要做</dt><dd>${esc(item.why)}</dd>
        <dt>当前卡点</dt><dd>${esc(item.blocker)}</dd>
        <dt>前置依赖</dt><dd>${esc(item.deps)}</dd>
        <dt>解阻条件</dt><dd>${esc(item.unblock)}</dd>
        <dt>AI 可推进</dt><dd>${esc(item.aiCanDo)}</dd>
        <dt>需人工确认</dt><dd>${esc(item.humanNeed)}</dd>
      </dl>
      ${relTasks.length ? '<h3>对应任务</h3>' + taskRows(relTasks) : ''}
      ${docs.length ? '<h3>相关资料</h3>' + fileRows(docs) : ''}
    `);
  }

  function openLocalDetail() {
    if (!localOverlay) return;
    const delta = localOverlay.deltaTasks || [];
    const docs = (localOverlay.reports || []).map(([t, p]) => [t, p, '本地未提交']);
    open('本地未提交工作区差异', `
      <p><b>${esc(localOverlay.headline || '检测到未提交修改')}</b></p>
      <p>${esc(localOverlay.workSummary || '')}</p>
      <dl class="ov-kv">
        <dt>当前分支</dt><dd>${esc(localOverlay.branch || '未知')}</dd>
        <dt>未提交文件</dt><dd>${localOverlay.dirtyCount} 个（含修改与未跟踪，已排除敏感与临时目录）</dd>
        <dt>台账增量</dt><dd>${delta.length ? '新增 ' + delta.length + ' 项（未计入远端 develop 统计分母）' : '无新增任务'}</dd>
        <dt>远端隔离</dt><dd>本页面不会自动 commit / push / pull 或修改你的开发工作区。</dd>
      </dl>
      ${docs.length ? '<h3>本地验证与返工报告</h3>' + fileRows(docs) : ''}
      ${delta.length ? '<h3>本地新增任务（前 15 项）</h3>' + taskRows(delta.slice(0, 15)) : ''}
    `);
  }

  function handle(e) {
    const button = e.target.closest('button');
    if (!button) return;
    const d = button.dataset;
    if (studio.handle(button) || delivery.handle(button)) return;
    if ('activity' in d) return openActivity();
    if (d.dash) return dashDetail(d.dash);
    if (d.dashDay !== undefined) {
      const i = Number(d.dashDay);
      return open(days[i] + ' · ' + scopeLabel, `<p>提交 ${commits[i].length} 次　已完成任务 ${fmt(stats.done[i])} 项</p>${commitRows([...commits[i]].reverse())}`);
    }
    if (d.source && d.source !== scope) {
      const u = new URL(location.href);
      u.searchParams.set('view', d.source);
      location.assign(u.href);
    }
    else if (d.branch) openBranchDetail(d.branch);

    /* LOCAL_CONTROL_BEGIN */
    else if ('syncConsole' in d) openSyncConsole();
    else if ('syncOp' in d) void runSyncPanelOp(d.syncOp);
    else if ('copyCmd' in d) {
      const cmdText = d.copyCmd || '';
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(cmdText).then(() => {
          syncConsoleMsg = '已复制命令到剪贴板，粘贴到任意 PowerShell 即可执行';
          syncConsoleErr = false;
          updateSyncConsoleIfOpen();
        }).catch(() => {
          syncConsoleMsg = '剪贴板访问被拒绝，请手动选中命令复制';
          syncConsoleErr = true;
          updateSyncConsoleIfOpen();
        });
      } else {
        syncConsoleMsg = '当前环境不支持自动复制，请手动选中命令复制';
        syncConsoleErr = true;
        updateSyncConsoleIfOpen();
      }
    }
    /* LOCAL_CONTROL_END */
    else if ('stage' in d) featureMap.openStage(d.stage);
    else if ('guide' in d) featureMap.openGuide();
    else if ('close' in d) dialog.close();
    else if ('back' in d) {
      const prev = historyStack.pop();
      if (prev) { dialog.innerHTML = prev.html; dialog.scrollTop = prev.scroll; dialog.querySelector('button')?.focus({preventScroll: true}); }
    }
    else if ('rules' in d) open('产品说明与业务边界', `
      <p><b>${esc(project.name || 'Meeting Copilot')}</b>：${esc(project.tagline || '')}</p>
      <p>${esc(project.scenario || '')}</p>
      <h3>核心架构与安全红线</h3>
      <ul>
        <li>后端仅监听 <code>127.0.0.1</code> 随机端口，除 <code>/api/v1/health</code> 外全部校验随机 Token。</li>
        <li>API Key 使用 Electron 原生 <code>safeStorage</code>（Windows DPAPI）加密保存，Python 仅内存持有。</li>
        <li>默认不保存原始音频；知识库无命中必须输出「知识库中未找到相关内容」，严禁编造出处。</li>
      </ul>
      <h3>V1 明确不做</h3>
      <ul>${(cfg.nonGoals || []).map(g => `<li>${esc(g)}</li>`).join('')}</ul>
      <h3>权威依据</h3>
      ${fileRows([['业务基线 SSOT', 'docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md'], ['产品需求 PRD', 'docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md'], ['技术基线', 'docs/02-architecture/01-技术基线-v1.0.md'], ['UI 设计规范 v1.2', 'docs/02-architecture/03-企业级UI设计规范-v1.2.md']])}
    `);
    else if ('syncInfo' in d && lanReadOnly) open('只读快照', `
      <p>当前视角 · ${esc(scopeLabel)}　${esc(data.head)}</p>
      <p>主机生成于 ${esc(bundle.time)}，页面在前台每 4 秒检查更新。打开弹窗时暂缓刷新。</p>
      <p>可查看任务、文件关系和验收摘要。文件原文、同步日志和控制功能仅在主机开放。</p>`);
    /* LOCAL_CONTROL_BEGIN */
    else if ('syncInfo' in d) open('快照与自动同步说明', `
      <dl class="ov-kv">
        <dt>当前数据源</dt><dd>${scopeLabel}</dd>
        <dt>生成时间</dt><dd>北京时间 ${esc(data.time)}</dd>
        <dt>目标分支</dt><dd>${esc(data.branch)} · <code>${esc(data.head)}</code></dd>
        <dt>三个视角</dt><dd>当前研发汇总活跃工作区和 PR。已合并版本跟踪 develop，正式版本跟踪 main，发布状态以 Release 记录为准。</dd>
        <dt>同步策略</dt><dd>本地每 5 秒检查工作区。远端每 ${cfg.sync?.intervalSeconds || 120} 秒检查一次；页面每 ${cfg.sync?.probeSeconds || 4} 秒检测新版本（打开弹窗时暂缓刷新）。</dd>
        <dt>隔离保护</dt><dd>使用独立 bare mirror 与 <code>tmp/mc-canvas/</code> 快照目录，不执行 git pull/checkout/reset，不干扰多 Worktree。</dd>
      </dl>
      <h3>维护命令</h3>
      <p><code>&amp; ./scripts/Manage-CanvasSync.ps1 -Action status|start|stop|install|uninstall</code></p>
      <p><code>python scripts/canvas_panel.py</code> 启动或恢复同步。关闭页面后后台继续运行，可在守护进程控制台手动停止。</p>
      ${fileRows([['项目状态', 'WORK_STATE.md'], ['任务主台账', 'planning/ISSUE_CATALOG.csv']])}
    `);
    /* LOCAL_CONTROL_END */
    else if ('localDetail' in d) openLocalDetail();
    else if ('nextstep' in d) openNextStep(d.nextstep);
    else if ('topic' in d) openTopic(Number(d.topic));
    else if ('list' in d) openList(d.list);
    else if ('task' in d) {
      const t = tasks.get(d.task) || localTaskMap.get(d.task);
      if (t) open(t.t, openTaskDetail(t));
    }
    else if ('relation' in d) { dialog.close(); showFile(+d.relation); }
    else if ('graph' in d) { dialog.close(); showTask(+d.graph); }
    else if ('actClear' in d) { run('clear'); }
    else if ('tab' in d) { switchTo(+d.tab); }
  }

  const timeline = mountHistory({board, cfg, data, tasks, files, taskRows, fileRows, icon, esc});
  board.onclick = handle;
  dialog.onclick = e => {
    if (e.target === dialog) {
      const rect = dialog.getBoundingClientRect();
      if (e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom) dialog.close();
    } else handle(e);
  };
  document.querySelector('.popup').addEventListener('click', e => {
    if (e.target.closest('[data-topic],[data-task]')) {
      document.querySelector('#search').value = '';
      document.querySelector('#search').focus();
      handle(e);
    }
  });

  return {
    hasDialog: () => dialog.open,
    snapshot: () => ({top: board.scrollTop, day: timeline.selected(), wave: waveGuide.snapshot(), board: waveBoard.snapshot(), studio: studio.snapshot()}),
    restore: saved => {
      timeline.restore(saved?.day);
      board.scrollTop = Number(saved?.top ?? 0) || 0;
      waveGuide.restore(saved?.wave);
      waveBoard.restore(saved?.board);
      studio.restore(saved?.studio);
      delivery.refreshHealth();
    },
    navigate(i) {
      if (dialog.open) dialog.close();
      canvasMain.hidden = i === home || i === WAVE || i === WAVE_BOARD || i === STUDIO;
      board.hidden = i !== home;
      waveGuide.el.hidden = i !== WAVE;
      waveBoard.el.hidden = i !== WAVE_BOARD;
      studio.el.hidden = i !== STUDIO;
      if (i === STUDIO) {
        studio.activate();
      } else if (i === WAVE_BOARD) {
        waveBoard.activate();
        delivery.refreshHealth();
      } else if ((i === WAVE) !== (location.hash === '#wave') || location.hash.startsWith('#wave-board') || location.hash.startsWith('#studio')) {
        const url = new URL(location.href);
        url.hash = i === WAVE ? 'wave' : '';
        history.replaceState(history.state, '', url);
      }
      if (i === home) board.scrollTop = 0;
      for (const btn of nav.children) {
        const active = +btn.dataset.tab === i;
        btn.classList.toggle('active', active);
        if (active) { btn.setAttribute('aria-current', 'page'); btn.scrollIntoView({block: 'nearest', inline: 'nearest'}); }
        else btn.removeAttribute('aria-current');
      }
    },
    matches(s) {
      const modHits = features.map((f, i) => (f.name + ' ' + f.summary).toLowerCase().includes(s)
        ? `<button class="row" data-topic="${i}">${esc(f.name)}<small>业务功能 · 任务与关键文件</small></button>` : '').join('');
      const localHits = ((localOverlay && localOverlay.deltaTasks) || [])
        .filter(t => (t.id + ' ' + t.t).toLowerCase().includes(s))
        .slice(0, 12)
        .map(t => `<button class="row" data-task="${esc(t.id)}">${esc(t.id)} · ${esc(t.t)}<small>本地未提交 · ${esc(label[t.norm] || t.status)}</small></button>`).join('');
      return modHits + localHits;
    }
  };
}

const HOME = names.push('项目总览') - 1;
const WAVE = names.push('Wave 进度') - 1;
const WAVE_BOARD = names.push('Wave 看板') - 1;
const STUDIO = names.push('研发中心') - 1;
const overview = createOverview({
  data: D, items: allStatusItems(), esc, home: HOME, showFile, showTask: locateTask
});
function locateTask(i) {
  statusFilter = 'ALL';
  switchTo(2);
  const key = 't' + i;
  pick(key);
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (view !== 2 || selected !== key || !N[key] || !lastFocusIds?.has(key)) return;
    const chosen = N[key], bounds = [...lastFocusIds].map(id => N[id]).filter(Boolean);
    const x = Math.min(...bounds.map(o => o.x)), y = Math.min(...bounds.map(o => o.y));
    const w = Math.max(...bounds.map(o => o.x + o.w)) - x, h = Math.max(...bounds.map(o => o.y + o.h)) - y;
    const scale = Math.min(1.12, (svg.clientWidth - 52) / Math.max(1, w), (svg.clientHeight - 52) / Math.max(1, h));
    tf.k = clamp(scale, Math.min(0.86, (svg.clientWidth - 36) / chosen.w), 1.12);
    tf.x = svg.clientWidth / 2 - (scale < tf.k ? chosen.x + chosen.w / 2 : x + w / 2) * tf.k;
    tf.y = svg.clientHeight / 2 - (scale < tf.k ? chosen.y + chosen.h / 2 : y + h / 2) * tf.k;
    applyTf();
  }));
}
l.hidden = r.hidden = small();
switchTo(location.hash.startsWith('#studio') ? STUDIO : location.hash.startsWith('#wave-board') ? WAVE_BOARD : location.hash === '#wave' ? WAVE : HOME);

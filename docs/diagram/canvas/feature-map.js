function mountFeatureMap({cfg, data, tasks, files, esc, tile, icon, open, taskRows, fileRows}) {
  const stages = cfg.stages || [];
  const stageDesc = cfg.stageDescriptions || {};
  const features = cfg.features || [];
  const evidenceMeta = data.evidenceMeta || {};
  const currentVersion = (data.phase || '').toLowerCase();
  const labelMap = {DONE:'已完成',REVIEW:'评审中',IN_PROGRESS:'进行中',READY:'可开工',BLOCKED:'受阻',BACKLOG:'待排期',CANDIDATE:'候选待排',SUPERSEDED:'已替代'};

  function evaluateCell(feature, cell) {
    const reasons = [];
    const expected = cell.expectedStatus || {};
    for (const tid of (cell.tasks || [])) {
      const t = tasks.get(tid);
      if (!t) {
        reasons.push(`任务 ${tid} 在当前台账中已移除`);
      } else if (expected[tid] && t.norm !== expected[tid]) {
        reasons.push(`任务 ${tid} 状态变更：${labelMap[expected[tid]] || expected[tid]} → ${labelMap[t.norm] || t.norm}`);
      } else if (!expected[tid] && t.norm === 'SUPERSEDED') {
        reasons.push(`任务 ${tid} 已被替代（SUPERSEDED）`);
      }
    }
    let missingCount = 0, driftedCount = 0;
    for (const [, path] of (cell.docs || [])) {
      const meta = evidenceMeta[path];
      if (!files.has(path) && (!meta || meta.missing)) {
        missingCount++;
        reasons.push(`证据文件缺失：${path}`);
      } else if (meta && meta.fingerprintChanged) {
        driftedCount++;
        reasons.push(`证据内容指纹已变化：${path}`);
      }
    }
    const versionMismatch = Boolean(
      cell.verifiedIn && currentVersion && cell.verifiedIn.toLowerCase() !== currentVersion &&
      ['done'].includes(cell.tone) && cell.strictVersion
    );
    if (versionMismatch) {
      reasons.push(`已验证版本 ${cell.verifiedIn} 与当前目标 ${data.phase} 不一致`);
    }
    const needsRecheck = Boolean(missingCount || driftedCount || reasons.some(r => r.includes('状态变更') || r.includes('移除') || r.includes('不一致')));
    const versionNote = (cell.verifiedIn && currentVersion && cell.verifiedIn.toLowerCase() !== currentVersion && cell.tone !== 'na')
      ? `记录于 ${cell.verifiedIn}（当前基线 ${data.phase}）`
      : (cell.verifiedIn ? `记录于 ${cell.verifiedIn}` : '未标注验证版本');
    return {
      tone: needsRecheck ? 'review' : cell.tone,
      text: needsRecheck ? '待复核' : cell.text,
      rawText: cell.text,
      needsRecheck,
      reasons,
      versionNote
    };
  }

  const evaluated = features.map(f => ({
    feature: f,
    cells: (f.cells || []).map(c => evaluateCell(f, c))
  }));
  const recheckTotal = evaluated.reduce((sum, r) => sum + r.cells.filter(c => c.needsRecheck).length, 0);

  function renderHtml() {
    return `<section class="ov-map ov-panel" aria-label="功能完成度地图">
      <div class="ov-heading">
        <h2>功能完成度地图</h2>
        <small>基线 ${esc(data.phase || '—')} · ${esc(data.state?.UPDATED_AT || '待核对')}${recheckTotal ? ' · ' + recheckTotal + ' 项待复核' : ''}</small>
        <button data-guide>判定口径与图例 ${icon('right')}</button>
      </div>
      <div class="map-legend" aria-label="状态颜色说明">
        <span><i class="d"></i>绿：有充分完成或验收依据</span>
        <span><i class="b"></i>蓝：设计/部分实现/局部已通</span>
        <span><i class="p"></i>紫：待目检/待复核/仅合成或Mock</span>
        <span><i class="o"></i>橙：存在明确阻断或缺失外部条件</span>
        <span><i class="g"></i>灰：待实测/待验收/不适用</span>
      </div>
      <div class="map-head">
        <span>业务功能</span>
        ${stages.map(s => `<span title="${esc(stageDesc[s] || '')}">${esc(s)}</span>`).join('')}
        <span>当前卡点</span>
      </div>
      ${evaluated.map(({feature, cells}, i) => {
        const blockerStage = Math.min(cells.length - 1, feature.blockerStage ?? 0);
        return `<div class="map-row">
          <button class="map-name" data-topic="${i}">${tile(feature.icon, feature.color)}<span>${esc(feature.name)}</span></button>
          ${cells.map((ev, j) => `<button class="map-stage" data-stage="${i}-${j}"
            aria-label="${esc(feature.name)} · ${esc(stages[j])} · ${esc(ev.text)}">
            <small>${esc(stages[j])}</small>
            <span class="${ev.tone}">${esc(ev.text)}${ev.needsRecheck ? '<i class="map-recheck-dot" title="触发自动复核"></i>' : ''}</span>
          </button>`).join('')}
          <button class="map-gap" data-stage="${i}-${blockerStage}"><span>${esc(feature.blocker)}</span>${icon('right')}</button>
        </div>`;
      }).join('')}
    </section>`;
  }

  function openStage(key) {
    const [i, j] = key.split('-').map(Number);
    const feature = features[i];
    const cell = feature.cells[j];
    const ev = evaluated[i].cells[j];
    const affected = (cell.tasks || []).map(id => tasks.get(id)).filter(Boolean);
    const upstream = [...new Set(affected.flatMap(t => t.requires || []))];
    const downstream = [...tasks.values()].filter(t => (t.requires || []).some(r => (cell.tasks || []).includes(r))).map(t => t.id);
    const codeDocs = (feature.keyFiles || []).filter(([,,kind]) => ['frontend','electron','backend','ai','db'].includes(kind)).slice(0, 4).map(([t,p]) => [t,p]);
    const prdDocs = (feature.keyFiles || []).filter(([,,kind]) => ['prd','contract','docs'].includes(kind)).map(([t,p]) => [t,p]);
    const docs = [...(cell.docs || [])];
    for (const [t, p] of prdDocs) if (!docs.some(([,dp]) => dp === p)) docs.push([t, p]);
    const evidenceDocs = docs.map(([t, p]) => {
      const m = evidenceMeta[p];
      return [t, p, m?.sha256 ? 'SHA ' + m.sha256.slice(0, 8) : ''];
    });
    open(`${feature.name} · ${stages[j]}`, `
      <div class="ov-meta">
        <span class="ov-tag ${ev.tone === 'done' ? 'DONE' : ev.tone === 'block' ? 'BLOCKED' : ev.tone === 'review' ? 'REVIEW' : ev.tone === 'draft' ? 'READY' : 'BACKLOG'}">${esc(ev.text)}</span>
        <span>${esc(ev.versionNote)}</span>
      </div>
      <p>${esc(cell.note || '')}</p>
      ${ev.needsRecheck ? `<div class="map-recheck-box"><b>⚠ 自动复核提示（原结论：${esc(ev.rawText)}）</b><ul>${ev.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul></div>` : ''}
      <p class="map-note"><b>当前卡点：</b>${esc(feature.blocker)}</p>
      <dl class="ov-kv">
        <dt>已完成</dt><dd>${(cell.done && cell.done.length) ? esc(cell.done.join('；')) : '暂无可核实的完成项'}</dd>
        <dt>未完成</dt><dd>${(cell.todo && cell.todo.length) ? esc(cell.todo.join('；')) : '当前阶段无未结事项'}</dd>
        <dt>上游依赖</dt><dd>${upstream.length ? esc(upstream.join('、')) : '无登记前置'}</dd>
        <dt>下游影响</dt><dd>${downstream.length ? esc([...new Set(downstream)].slice(0, 8).join('、')) : '无直接下游登记'}</dd>
        <dt>验证环境</dt><dd>${esc(ev.versionNote)}（${esc(stages[j])}）</dd>
        <dt>下一步建议</dt><dd>${esc(cell.next || '按计划推进并归档证据')}</dd>
      </dl>
      ${affected.length ? '<h3>对应任务</h3>' + taskRows(affected) : ''}
      ${evidenceDocs.length ? '<h3>需求与验收依据</h3>' + fileRows(evidenceDocs) : ''}
      ${codeDocs.length ? '<h3>核心实现文件</h3>' + fileRows(codeDocs) : ''}
      <div class="ov-links">
        <button data-topic="${i}">查看「${esc(feature.name)}」全部资料 ${icon('right')}</button>
        <button data-guide>判定口径说明 ${icon('right')}</button>
      </div>
    `);
  }

  function openGuide() {
    open('完成度判定口径与自动复核规则', `
      <p>本矩阵严格区分「需求/设计 → 桌面端 → 本地后端 → AI/外部服务 → 真实联调 → 环境/真机验收」六个独立阶段。任意阶段均不得互相替代：</p>
      <ul>
        <li><b>绿（已完成/已合入/已联调/已验收）</b>：仅在该阶段已有明确代码合入、真实联调或真机验收记录时使用。</li>
        <li><b>蓝（已批准/部分已通/基础已通）</b>：需求获批或部分场景跑通，仍欠缺全链路或全部服务商覆盖。</li>
        <li><b>紫（待目检/待复验/仅 Mock/合成验证/待复核）</b>：存在自动化或 Mock 依据，但缺少真实环境或人工核验，或触发了自动复核。</li>
        <li><b>橙（缺外部条件/未签名）</b>：存在明确待人工决策项或外部凭据/证书阻断。</li>
        <li><b>灰（待实测/待验收/不适用）</b>：尚无证据、待排期，或该模块架构上不涉及该阶段。</li>
      </ul>
      <h3>Anti-Fake 铁律</h3>
      <p>Mock 返回成功不代表真实模型可用；CI 全绿不代表真机场景通过；main 已合并不代表已签名或已配置更新源。证据文件缺失或内容指纹变化时，受影响的格子会自动标记为<b>待复核</b>，不影响无关格子。</p>
      ${fileRows([
        ['项目当前状态', 'WORK_STATE.md'],
        ['任务主台账', 'planning/ISSUE_CATALOG.csv'],
        ['待决事项台账', 'planning/OPEN_DECISIONS.md'],
        ['M17-QA-003 真机补充验收', 'planning/issues/wave-17/M17-QA-003.md']
      ])}
    `);
  }

  return {renderHtml, openStage, openGuide, recheckTotal, evaluated};
}

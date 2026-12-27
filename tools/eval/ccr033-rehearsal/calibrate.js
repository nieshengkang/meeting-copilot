/* Current anonymous selection only. No persistent state or external listeners. */
(() => {
  'use strict'
  const labels = {
    object:'对象', issue:'问题', condition:'条件', document:'文档出处', evidence:'证据',
    precondition:'前提', operation:'操作', expected:'预期', value:'决定内容',
    pending:'未决', ordinary:'普通问句', possible:'疑似答复', answered:'已回答',
    not_question:'非问句', positive:'正例', negative:'高相似负例', testable:'可判定',
    incomplete:'信息不全', current:'生效', withdrawn:'已撤回', superseded:'已替代',
    conflict:'冲突', uncertain:'未定', none:'无排除项', action:'动作', scope:'范围',
    unit:'单位', version:'版本', timepoint:'时点', lifecycle:'生命周期', purpose:'目的',
    duplicate:'重复', unclear:'证据不足', resolved:'裁定', unresolved:'未定', excluded:'排除',
    status:'状态', reason:'理由', kind:'类型', semantic:'语义', explicit:'明确追问',
    reply_evidence:'回应证据', accepted:'可接受出处', distractors:'干扰条款',
    exclusion:'排除依据', criteria:'用例要素', related:'关联证据', segments:'证据位置',
    single:'单侧发现', challenged:'待裁决', ambiguous:'多项对应',
    question:'问题', clause:'条款', case:'用例', decision:'决定'
  }
  function append(parent, tag, text) {
    const e = document.createElement(tag)
    if (text != null) e.textContent = String(text)
    parent.append(e)
    return e
  }
  function button(parent, text, run) {
    const b = append(parent, 'button', text)
    b.type = 'button'
    b.onclick = run
    return b
  }
  function choose(parent, name, options) {
    const el = append(append(parent,'label',name), 'select')
    el.setAttribute('aria-label', name)
    el.add(new Option('请选择', ''))
    options.forEach(o => el.add(new Option(labels[o] || o, o)))
    return el
  }
  function input(parent, name) {
    const e = append(append(parent, 'label', name), 'input')
    e.autocomplete = 'off'
    e.setAttribute('aria-label', name)
    return e
  }
  function snippets(sources, value) {
    if (Array.isArray(value)) return value.map(v => snippets(sources,v)).join(' ／ ')
    if (value && typeof value === 'object') {
      if ('key' in value) {
        const part = sources.find(s => s.key === value.key)
        return part.label + ' [' + value.start + ', ' + value.end + ') ' +
          part.text.slice(value.start, value.end)
      }
      return Object.entries(value).map(([k,v]) => (labels[k]||k) + '  ' +
        snippets(sources,v)).join('\n')
    }
    return labels[value] || String(value ?? '')
  }
  function positions(parent, name, sources) {
    const section = append(parent,'fieldset')
    append(section,'legend',name)
    const pick = choose(section, name + '来源', [])
    sources.forEach((s,i) => pick.add(new Option(s.label,String(i))))
    const text = append(section,'textarea')
    text.readOnly = true
    text.setAttribute('aria-label', name + '选区')
    pick.onchange = () => { text.value = pick.value ? sources[Number(pick.value)].text : '' }
    const saved = [], list = append(section,'ol')
    button(section,'记录' + name, () => {
      if (!pick.value || text.selectionStart >= text.selectionEnd) return
      const part = sources[Number(pick.value)]
      // A textarea normalizes CRLF to LF. Convert DOM UTF-16 boundaries
      // back to offsets in the original source before submitting anything.
      const boundaries = [0]
      for (let i=0; i<part.text.length; ) {
        i += part.text.startsWith('\r\n', i) ? 2 : 1
        boundaries.push(i)
      }
      const point = {key:part.key,start:boundaries[text.selectionStart],end:boundaries[text.selectionEnd]}
      saved.push(point)
      append(list,'li',snippets(sources,point))
    })
    button(section,'撤销' + name, () => { saved.pop(); list.lastElementChild?.remove() })
    return () => saved.slice()
  }
  function finish(root, actions, read) {
    const status = append(root, 'p')
    status.setAttribute('role','alert')
    const buttonEl = button(root, '提交本项', () => {
      try {
        const result = read()
        if (!result) throw Error()
        buttonEl.disabled = true
        actions.submit(result)
      } catch { status.textContent = '请检查本项的判断和证据范围。' }
    })
  }
  function compare(root, item) {
    item.proposals.forEach((side,i) => {
      append(root,'h3','匿名记录 ' + (i+1))
      append(root,'pre',snippets(item.sources, side) || '未发现')
    })
    if (item.differences.length) append(root,'p','差异　' + snippets(item.sources,item.differences))
  }
  window.Desk.register('align',(root,{items},actions) => {
    compare(root,items)
    if (!items.differences.length)
      button(root,'语义与位置一致',() => actions.submit({decision:'agree'}))
    button(root,'交由裁决',() => actions.submit({decision:'challenge'}))
    return () => root.replaceChildren()
  })
  window.Desk.register('resolve',(root,{items},actions) => {
    compare(root,items)
    const decision = choose(root,'处理',['resolved','unresolved','excluded'])
    const why = choose(root,'裁决理由',['evidence','scope','conflict','duplicate','unclear'])
    const proof = positions(root,'裁决位置',items.sources)
    const editors = []
    button(root,'添加裁定事件',() => {
      const box = append(root,'section')
      const editor = window.Desk.editor(box,items.sources)
      editors.push(editor)
      button(box,'移除此事件',() => {
        editors.splice(editors.indexOf(editor),1)
        editor.dispose()
        box.remove()
      })
    })
    finish(root,actions,() => decision.value && why.value && proof().length &&
      (decision.value === 'resolved') === !!editors.length &&
      {disposition:decision.value,reason:why.value,positions:proof(),events:editors.map(e=>e.read())})
    return () => { editors.forEach(e=>e.dispose()); root.replaceChildren() }
  })
  window.Desk.register('calibrate',(root,{items},actions) => {
    const {form, sources} = items
    append(root,'h3',labels[form.kind] + '校准')
    append(root,'pre',snippets(sources,{semantic:items.semantic,status:items.status, evidence:items.positions,
      criteria:items.criteria,accepted:items.accepted,distractors:items.distractors,
      exclusion:items.exclusion})).className='source'
    const prompt = input(root,'中性题面'), cap = input(root,'时限（毫秒）')
    const rationale = input(root,'校准理由')
    cap.inputMode = 'numeric'
    const combinations = []
    button(root,'添加完整答案组合',() => {
      const box = append(root,'section')
      const status = choose(box,'判断状态',form.statuses)
      const reason = choose(box,'排除原因',form.reasons)
      const read = form.fields.map(k => [k,positions(box,labels[k],sources.filter(
        s => s.document === (k === 'document')))])
      const build = () => {
        if (!status.value || status.value!==items.status || reason.value!==(items.exclusion||'none') ||
            read.some(([,get]) => !get().length)) throw Error()
        return {status:status.value,reason:reason.value,...Object.fromEntries(read.map(([k,get])=>[k,get()]))}
      }
      combinations.push(build)
      button(box,'删除此组合',() => { combinations.splice(combinations.indexOf(build),1); box.remove() })
    })
    finish(root,actions,() => prompt.value.trim() && rationale.value.trim() &&
      /^[1-9][0-9]*$/.test(cap.value) && Number.isSafeInteger(Number(cap.value)) &&
      combinations.length && {prompt:prompt.value,cap_ms:Number(cap.value),
        rationale:rationale.value,alternatives:combinations.map(f=>f())})
    return () => { combinations.length = 0; root.replaceChildren() }
  })
})()

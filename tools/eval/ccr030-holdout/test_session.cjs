'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const { start } = require('./session.cjs')

function setup() {
  const state = { closed: 0, clock: 0n, live: true, events: [] }
  const config = {
    arm: 'candidate', input: {}, session: 'slot1', cap_ms: 100,
    guard: () => state.live, clock: () => state.clock,
    host: async (arm, input, { beforeOpen }) => {
      state.clock += 2000000000n // artifact extraction is outside task time
      beforeOpen()
      assert.deepEqual(input, {})
      state.clock += 6000000n
      return { close: async () => { state.closed++ } }
    },
    send: async item => {
      state.events.push(item)
      return item.answer === 'reject' ? 'continue' : 'complete'
    },
  }
  return { config, state }
}
test('start before open, correct once, private receipt and no raw responses', async () => {
  const { config, state } = setup()
  const h = await start(config)
  assert.deepEqual(Object.keys(h), ['nonce', 'issue', 'end'])
  await assert.rejects(h.issue('another', 'submit', 'yes'))
  await assert.rejects(h.issue(h.nonce, 'submit', { elapsed_ms: 0 }))
  assert.equal(await h.issue(h.nonce, 'submit', 'reject'), 'continue')
  state.clock = 2100000000n
  assert.equal(await h.issue(h.nonce, 'submit', 'yes'), 'complete')
  await assert.rejects(h.issue(h.nonce, 'submit', 'yes'))
  assert.deepEqual(state.events.map(e => [e.seq, e.elapsed_ms]), [[1,6], [2,100]])
  assert.equal(state.closed, 1)
})
test('revocation, clock reversal and idle closure destroy host', async () => {
  for (const mode of ['stop','clock','idle']) {
    const { config, state } = setup()
    const h = await start(config)
    await h.issue(h.nonce, 'submit', 'reject')
    if (mode === 'clock') state.clock = 5000000n
    else state.live = false
    if (mode === 'idle') await new Promise(resolve => setTimeout(resolve, 220))
    await assert.rejects(h.issue(h.nonce, 'submit', 'yes'))
    assert.equal(state.events.length, 1)
    assert.equal(state.closed, 1)
  }
})
test('load failure is an interruption, idle expiry is terminal', async () => {
  const { config, state } = setup()
  await assert.rejects(start({ ...config, host: async (a, i, { beforeOpen }) => { beforeOpen(); throw Error('hidden') } }), /^Error: INCOMPLETE$/)
  assert.equal(state.events[0].action, 'interrupt')
  const h = await start(config)
  state.clock = 2101000000n
  await new Promise(resolve => setTimeout(resolve, 230))
  assert.equal(state.events[1].action, 'expire')
  await assert.rejects(h.issue(h.nonce, 'submit', 'yes'))
  assert.equal(state.closed, 1)
})

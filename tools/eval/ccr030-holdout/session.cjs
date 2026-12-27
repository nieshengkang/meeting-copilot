'use strict'
// The controller owns this object. No evaluate hooks, rubric, or automatic clicks.
const { randomBytes } = require('node:crypto')
const { syntheticHost } = require('./host.cjs')
const monotonic = () => process.hrtime.bigint()
function check(ok) { if (!ok) throw new Error('DENIED') }
function token(s) { return typeof s === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(s) }

async function start({ arm, input, session, guard, send, cap_ms, clock = monotonic, host = syntheticHost }) {
  check(['baseline', 'candidate'].includes(arm) && token(session))
  check(Number.isSafeInteger(cap_ms) && cap_ms > 0 && cap_ms < 2147483646)
  check(guard() === true)
  const nonce = randomBytes(16).toString('hex')
  let seq = 0, last = 0n, busy = false, done = false, instance, timer
  let begin
  function beforeOpen() {
    check(begin === undefined && guard() === true)
    begin = clock()
    timer = setTimeout(watch, 100)
  }
  async function end() {
    done = true
    clearTimeout(timer)
    if (instance) {
      const old = instance
      instance = undefined
      await old.close()
    }
  }
  async function issue(id, action, answer = null) {
    check(!done && !busy && id === nonce)
    check(['submit', 'finish', 'expire', 'interrupt'].includes(action))
    check(action === 'submit' ? token(answer) : answer === null)
    busy = true
    try {
      const tick = clock() - begin
      check(tick >= last && guard() === true)
      last = tick
      const elapsed_ms = Number(tick / 1000000n)
      check(Number.isSafeInteger(elapsed_ms))
      const reply = await send({ session, seq: ++seq, elapsed_ms, action, answer })
      check(!done && guard() === true)
      check(reply === 'complete' || (reply === 'continue' && action === 'submit' && elapsed_ms <= cap_ms))
      if (reply === 'complete') await end()
      return reply
    } catch {
      await end()
      throw new Error('DENIED')
    } finally { busy = false }
  }
  async function watch() {
    try {
      if (done) return
      if (guard() !== true) return await end()
      const tick = clock() - begin
      if (tick < last) return await end()
      if (!busy && tick / 1000000n > BigInt(cap_ms)) return await issue(nonce, 'expire')
      timer = setTimeout(watch, 100)
    } catch { await end() }
  }
  try {
    instance = await host(arm, input, { beforeOpen })
    check(begin !== undefined && !done && guard() === true)
    return Object.freeze({ nonce, issue, end })
  } catch {
    if (begin !== undefined && !done && !busy && guard() === true) {
      try { await issue(nonce, 'interrupt') } catch { /* controller invalidates the session */ }
    }
    await end()
    throw new Error('INCOMPLETE')
  }
}

module.exports = { start }


// One reader on the inherited private pipe. A deadline can interrupt an idle
// task without racing a second consumer for the judge's acknowledgement.
async function pipe() {
  const { parseWire } = require('./observe.cjs')
  const emit = message => process.stdout.write(JSON.stringify(message) + '\n')
  let receive, pending, host, running, closed = false
  const valid = () => !closed && !process.stdin.destroyed
  const finish = async (bad = false) => {
    closed = true
    if (bad) process.exitCode = 2
    clearTimeout(pending)
    receive?.('invalid')
    receive = undefined
    await host?.end()
    process.stdin.destroy()
  }
  const send = message => new Promise(resolve => {
    check(!receive && valid())
    receive = reply => {
      clearTimeout(pending)
      receive = undefined
      resolve(reply)
    }
    pending = setTimeout(() => finish(true), 5000)
    emit(message)
  })
  let opened = false
  function handle(message) {
    check(valid())
    if (!opened) {
      check(Object.keys(message).sort().join() === 'arm,cap_ms,input,session')
      opened = true
      running = start({ ...message, send, guard: valid }).then(async h => {
        host = h
        if (closed) return h.end()
        if (!receive) emit('ready')
      }).catch(() => finish(true))
    } else if (receive) {
      check(Object.keys(message).join() === 'verdict')
      check(message.verdict === 'continue' || message.verdict === 'complete')
      receive(message.verdict)
      if (message.verdict === 'complete') running.then(() => finish())
    } else {
      check(host && Object.keys(message).sort().join() === 'action,answer')
      check(['submit','finish','interrupt'].includes(message.action))
      running = host.issue(host.nonce, message.action, message.answer).then(reply => {
        if (reply === 'continue') emit('continue')
      }).catch(() => finish(true))
    }
  }
  let buf = Buffer.alloc(0)
  try {
    for await (const block of process.stdin) {
      buf = Buffer.concat([buf, block])
      let lf
      while ((lf = buf.indexOf(10)) !== -1) {
        check(lf <= (opened ? 1024 : 33554432))
        handle(parseWire(buf.subarray(0,lf)))
        buf = buf.subarray(lf+1)
      }
      check(buf.length <= (opened ? 1024 : 33554432))
    }
  } catch {
    if (!closed) process.exitCode = 2
  } finally {
    if (!closed) await finish(true)
  }
}
if (require.main === module) pipe().catch(() => { if (!process.stdin.destroyed) process.exitCode = 2 })

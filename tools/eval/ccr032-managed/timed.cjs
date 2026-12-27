'use strict';

// No automation API is exposed to the task. The host supplies only a trusted
// controller connection, two cold launches and the current approved blank view.
const {DeskQueue} = require('./desk.cjs');
const {verified, buildRefs} = require('./assets.cjs');
const {openRenderer} = require('./renderer.cjs');
const renderResponse = require('./response.js');
const {isDeepStrictEqual} = require('node:util');

const allowed = {
  question:['object issue evidence', 'pending ordinary possible answered not_question'],
  clause:['object condition document evidence', 'positive negative'],
  case:['precondition operation expected evidence', 'testable incomplete'],
  decision:['object value evidence', 'current withdrawn superseded conflict uncertain'],
};
const deny = () => { throw new Error('DENIED'); };
const check = condition => { if (!condition) deny(); };
function publicForm(form) {
  check(form && Object.hasOwn(allowed, form.kind));
  const [fields, statuses] = allowed[form.kind];
  const reasons = form.kind === 'clause' ?
    'none object action scope condition unit version timepoint lifecycle purpose' : 'none';
  const spec = {kind:form.kind, fields:fields.split(' '), statuses:statuses.split(' '),
    reasons:reasons.split(' ')};
  check(isDeepStrictEqual(form, spec));
  return spec;
}

let occupied = false;
async function openTimed(options) {
  check(!occupied && isDeepStrictEqual(Object.keys(options).sort(), ['bundle','control','launch']));
  const {bundle, launch, control} = options;
  verified(bundle);
  occupied = true;
  let session, renderer, desk, deskBrowser, launching, poller, deadline, seq = 0;
  const active = new Set();
  let pending = false, stopped = false, closing = false, ready = false;
  let resolve;
  const closed = new Promise(done => { resolve = done; });
  const authorized = async () => !closing && await control.authorize(session) === true && !closing;
  const cold = async () => {
    check(!closing);
    launching = Promise.resolve(launch()).then(async browser => {
      check(!active.has(browser));
      active.add(browser);
      // The clock can win while the launch handle is still in transit.
      if (closing) await browser.close();
      return browser;
    });
    const browser = await launching;
    check(!closing);
    return browser;
  };
  const close = async normal => {
    if (closing) return closed;
    closing = true;
    clearInterval(poller);
    clearTimeout(deadline);
    const abort = () => {
      if (stopped) return;
      stopped = true;
      try { void Promise.resolve(control.stop(session)).catch(() => {}); } catch { /* deny */ }
    };
    const force = async () => {
      abort();
      await Promise.allSettled([renderer?.close(), desk?.abort(),
        ...[...active].map(browser => browser.close())]);
    };
    if (normal) {
      const verify = async action => {
        let timer;
        try {
          const timedOut = new Promise((_, reject) => {
            timer = setTimeout(() => reject(new Error('DENIED')), 1000);
          });
          check(await Promise.race([action(session), timedOut]) === true);
          return true;
        } finally { clearTimeout(timer); }
      };
      try {
        // No active-slot RPC after a terminal reply. Close both sides in
        // parallel, including raw handles not yet handed to their page hosts.
        const product = renderer ? renderer.close() : null;
        const raw = [...active].filter(b => !renderer || (b === deskBrowser && !desk));
        const receipt = () => verify(s => control.locked(s));
        const [ok] = await Promise.all([
          desk ? desk.finishAnswer(receipt) : receipt(), product,
          ...raw.map(b => b.close()), launching,
        ]);
        check(ok && [...active].every(browser => !browser.isConnected()));
        // Verify clearance only once *both* browser processes are gone.
        await verify(s => control.cleared(s));
      } catch { await force(); }
    } else await force();
    occupied = stopped;
    resolve(!stopped);
  };
  const lost = () => { void close(false); };
  const result = Object.freeze({closed, interrupt:lost});
  try {
    // This consumes an irreversible slot and starts the QPC clock *before*
    // either window is launched. It never sends the capability to a page.
    // A hung RPC must never disarm the independent deadline. The parent
    // watchdog still owns termination if this process itself stops running.
    const pulse = () => {
      clearTimeout(deadline);
      if (!closing) deadline = setTimeout(lost, 1000);
    };
    pulse();
    session = await control.open();
    check(typeof session === 'string' && session.length && await authorized());
    pulse();
    const packet = structuredClone(await control.display(session));
    check(!closing && isDeepStrictEqual(Object.keys(packet).sort(),
      ['arm','buildRef','fieldSpec','input','view']));
    const {arm, buildRef, input, view, fieldSpec} = packet;
    check(view.mode === 'answer' && bundle.arm === arm &&
      buildRef === bundle.buildRef && buildRef === buildRefs[arm]);
    const form = publicForm(fieldSpec);
    let checking;
    const inspect = async () => {
      check(await authorized());
      if (!pending && !closing) {
        const state = await control.poll(session);
        if (state === 'locked') return close(true);
        check(state === 'live');
      }
      pulse();
    };
    const poll = () => {
      if (closing) return closed;
      if (!checking) checking = inspect().finally(() => { checking = null; });
      return checking;
    };
    await poll();
    if (closing) return result;
    poller = setInterval(() => { void poll().catch(lost); }, 250);
    renderer = await openRenderer({bundle, input, launch:cold, authorize:authorized, onLost:lost});
    await poll();
    if (closing) return result;
    deskBrowser = await cold();
    await poll();
    if (closing) return result;
    // Occupancy is enforced above for the entire two-window session.
    // An unopened desk revoked during launch must not poison a later slot.
    desk = await new DeskQueue().open({browser:deskBrowser, view, authorize:authorized, submit:deny, stop:lost,
      cleared:() => !deskBrowser.isConnected()});
    const page = desk.page;
    await page.exposeBinding('sendAttempt', async (source, answer) => {
      try {
        check(!pending && !closing && ready && source.page === page &&
          source.frame === page.mainFrame() && source.frame.url() === 'https://desk.invalid/desk.html');
        pending = true;
        check(await authorized());
        const result = answer === null ? await control.finish(session) :
          await control.submit(session, ++seq, answer);
        check(result === 'locked' || (answer !== null && result === 'continue'));
        if (result === 'locked') void close(true);
        return result;
      } catch { lost(); return 'locked'; }
      finally { pending = false; }
    });
    // The static form runs on desk.invalid only. Never inject a script, click a
    // control or read answers in the product window.
    await page.evaluate(renderResponse, {form, sources:view.sources});
    await poll();
    if (!closing) ready = true;
    return result;
  } catch {
    // A browser torn down during its own initialization rejects the pending
    // navigation. A verified timeout is already a normal terminal event.
    if (closing && await closed) return result;
    await close(false);
    await Promise.allSettled([renderer?.close(), desk?.abort(), deskBrowser?.close()]);
    deny();
  }
}

module.exports = {openTimed};

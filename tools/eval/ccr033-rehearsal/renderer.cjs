'use strict';

// Same navigation for both verified trees. A timed user gets only selection,
// never generation, expansion, pagination, source inspection or answering.
const {verified,reader} = require('./assets.cjs');
const {isolate} = require('./guard.cjs');
const check = value => { if (!value) throw new Error('environment_gap'); };

async function select(page,snapshot,current) {
  const step = async (target,method,...args) => {
    check(await current() === true);
    await target[method](...args);
  };
  const [meeting,...history] = snapshot.meetings;
  await step(page.getByTestId('onboarding-modal'),'waitFor');
  await step(page.getByTestId('nav-item-history'),'click');
  await step(page.getByRole('button',{name:'跳过',exact:true}),'click');
  await step(page.getByTestId('history-meeting-item-' + meeting.id),'click');
  await step(page.getByTestId('history-sidebar-mode-review'),'click');
  await step(page.locator('#review-anchor'),'selectOption',meeting.id);
  await step(page.locator('#review-topic'),'fill',snapshot.topic);
  for (const item of history) await step(page.locator('#review-prior'),'selectOption',item.id);
  if (snapshot.documents.length) {
    await step(page.locator('#review-library'),'selectOption',snapshot.documents[0].kb_id);
    for (const doc of snapshot.documents) {
      await step(page.getByLabel('选择对照文档'),'selectOption',doc.id);
    }
  }
}

async function project(context,bundle,input,current,lost,heartbeat=current) {
  verified(bundle);
  const copy = reader.validate(input);
  const counts = {denied:0,boot:0,read:0,workers:0,ended:0,errors:0};
  check(await current() === true);
  const pages = context.pages();
  check(pages.length === 1 && pages[0].url() === 'about:blank');
  // The approved guard's one page allocation resolves to the previously
  // measured, content-free marker page. No new tab or unmeasured window.
  // The pinned guard calls its single authorization hook synchronously as
  // the first step of onMessage. Consume a one-shot choice in that stack
  // frame only. No pending promise, HTTP request or socket handshake inherits it.
  let message = false;
  const authorize = () => {
    const decide = message ? heartbeat : current;
    message = false;
    return decide();
  };
  const adapter = {
    addInitScript:context.addInitScript.bind(context),
    routeWebSocket:(pattern,accept) => context.routeWebSocket(pattern, socket => accept({
      url:socket.url.bind(socket),close:socket.close.bind(socket),send:socket.send.bind(socket),
      onMessage:read => socket.onMessage(text => {
        message = true;
        try { return read(text); }
        finally { message = false; }
      }),
    })),
    newPage:async () => pages[0],
    on:context.on.bind(context),once:context.once.bind(context),
    route:context.route.bind(context),
  };
  const page = await isolate(adapter,bundle,copy,counts,authorize,lost);
  check(context.pages().length === 1 && page === pages[0]);
  await select(page,copy.snapshot,current);
  check(await current() === true && !counts.denied && !counts.workers &&
    !counts.errors && counts.boot > 0 && counts.read > 0);
  return {page,snapshot:copy,copy,counts};
}

module.exports = {project};

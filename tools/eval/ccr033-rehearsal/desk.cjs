'use strict';

const fs = require('node:fs');
const path = require('node:path');
const used = new WeakSet();
const scriptsByKind = Object.freeze({
  align:'calibrate.js', resolve:'calibrate.js', calibrate:'calibrate.js',
  marks:'marks.js', blind:'blind.js',
});
const checkTrue = ok => { if (!ok) throw new Error('DENIED'); };
const source = name => fs.readFileSync(path.join(__dirname, name), 'utf8');
const exact = (obj,names) => checkTrue(obj && typeof obj==='object' && !Array.isArray(obj) &&
  Object.keys(obj).sort().join(' ')===names);
const code = key => typeof key==='string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(key);

function verifyProjection(p) {
  exact(p,'items kind view');
  checkTrue(code(p.view) && code(p.kind));
  if (!['admit','discover','inspect'].includes(p.kind)) return;
  checkTrue(Array.isArray(p.items) && p.items.length>0);
  const keys=new Set();
  function unique(key) {
    checkTrue(code(key) && !keys.has(key));
    keys.add(key);
  }
  for (const row of p.items) {
    unique(row.key);
    if (p.kind==='inspect') {
      exact(row,'count key version');
      checkTrue(Number.isSafeInteger(row.count) && row.count>0 && code(row.version));
      continue;
    }
    if (p.kind==='admit') {
      exact(row,'key reserve sources timepoint topic version');
      checkTrue(typeof row.reserve==='boolean' && code(row.version));
    } else exact(row,'key sources timepoint topic');
    checkTrue(typeof row.topic==='string' && Number.isSafeInteger(row.timepoint) &&
      row.timepoint>=0 && Array.isArray(row.sources) && row.sources.length>0);
    for (const part of row.sources) {
      exact(part,'document key label text');
      unique(part.key);
      checkTrue(typeof part.document==='boolean' && typeof part.text==='string' &&
        typeof part.label==='string');
    }
  }
}

// The host supplies one isolated page, one verified projection and no general
// bridge. The external lease holder owns window containment and process exit.
async function open(page, projection, {scripts=[], submit, check}) {
  const ctx = page.context();
  checkTrue(!used.has(ctx) && page.url()==='about:blank' && ctx.pages().length === 1);
  used.add(ctx);
  let closed=false, sent=false, monitor, checking=false;
  let closing;
  function dispose() {
    closed=true;
    clearInterval(monitor);
    // Never wait for the renderer to acknowledge an input or visibility cut.
    return closing ??= ctx.close();
  }
  try {
    checkTrue(typeof submit==='function' && await check()===true);
    verifyProjection(projection);
    const {kind, view} = projection;
    const script = Object.hasOwn(scriptsByKind, kind) ? scriptsByKind[kind] : null;
    checkTrue(script ? scripts.length===1 && scripts[0]===script :
      ['admit','discover','inspect'].includes(kind) && !scripts.length);
    const nonce=globalThis.crypto.randomUUID().replaceAll('-','');
    const tags=['desk.js', ...scripts].map(file =>
      '<script nonce="' + nonce + '">' + source(file) + '</script>').join('\n');
    const html=source('desk.html').replaceAll('__nonce__',nonce)
      .replace('__style__',()=>source('desk.css')).replace('__scripts__',()=>tags);
    await page.exposeBinding('deskMessage',async (caller,message) => {
      checkTrue(!sent && !closed && caller.page===page && caller.frame===page.mainFrame());
      sent=true;
      clearInterval(monitor);
      try {
        checkTrue(message && Object.keys(message).sort().join(',')==='answer,view' &&
          message.view===view && await check()===true && !closed);
        const reply=await submit(message);
        if (reply!==true) {
          exact(reply,'next receipt status');
          checkTrue(reply.status==='OK' && code(reply.receipt) &&
            (reply.next===null || code(reply.next)));
        }
        return true;
      } catch {
        throw new Error('DENIED');
      }
    });
    await page.setContent(html,{waitUntil:'load'});
    checkTrue(await check()===true);
    await page.evaluate(data => window.Desk.open(data),projection);
    checkTrue(await check()===true);
    // The external supervisor enforces the deadline even if this loop hangs.
    monitor=setInterval(async()=>{
      if (closed || sent || checking) return;
      checking=true;
      try {
        checkTrue(!page.isClosed() && await check()===true);
      } catch {
        await dispose().catch(()=>{});
      } finally { checking=false; }
    },250);
    return {dispose};
  } catch {
    await dispose();
    throw new Error('DENIED');
  }
}
module.exports={open};

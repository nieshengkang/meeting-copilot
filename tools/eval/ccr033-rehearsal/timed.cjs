'use strict';

// The managed host starts ONE of these workers in each separate process.
// No generic automation or first-observation module is reachable here.
if (require.main === module) {
  process.exitCode = 1;
  process.stdout.write('{"status":"REJECTED","code":"DENIED"}\n');
  return;
}
const {createHash} = require('node:crypto');
const {managedPage,timedProduct} = require('./launch.cjs');
const check = ok => { if (!ok) throw new Error('DENIED'); };
const ref = v => typeof v === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(v);

function projection({control,raw},request) {
  check(Buffer.isBuffer(raw) && raw.length > 0 && raw.length <= 32*1024*1024);
  check(Object.keys(control).sort().join(' ')==='payload_ref request schema seq view_ref' &&
    ref(request) && control.schema==='ccr032/1' && control.request===request &&
    control.seq===1 && typeof control.view_ref==='string' && /^[a-f0-9]{32}$/.test(control.view_ref));
  check(createHash('sha256').update(raw).digest('hex')===control.payload_ref);
  // Both projections are the controller's wire.encode output. Duplicate keys,
  // noncanonical numbers, BOM and invalid UTF-8 cannot survive this comparison.
  const data = JSON.parse(raw.toString('utf8'));
  check(Buffer.from(JSON.stringify(data)).equals(raw));
  return {data,view:control.view_ref,digest:control.payload_ref};
}

function attempts(view, transfer) {
  let seq = 1, pending = false, ended = false;
  return async answer=>{
    check(!pending && !ended);
    pending = true;
    const bytes = Buffer.from(JSON.stringify({view,seq,answer}));
    check(bytes.length<=32*1024*1024);
    const reply = await transfer(bytes);
    if (reply.status==='REJECTED') {
      check(reply.code==='INVALID' && Object.keys(reply).length===2);
      pending = false;
      return 'continue';
    }
    check(reply.status==='OK' && ref(reply.receipt) && Object.keys(reply).length===3 &&
      ['continue','locked'].includes(reply.next));
    ++seq;
    pending = false;
    ended = reply.next==='locked';
    return reply.next;
  };
}

async function start(managed) {
  let worker, packet, launch;
  const lost = ()=>{ void Promise.resolve().then(()=>managed.stop('timed')).catch(()=>{}); };
  const authorized = ()=>managed.lease()===true;
  try {
    const ticket = await managed.ticket();
    const kind = ticket.kind;
    launch = ticket.launch;
    check(['renderer','answer'].includes(kind) && authorized());
    const read = async id=>{
      check(id===launch && !packet && authorized());
      packet = projection(await managed.projection(id),ticket.request);
      check(authorized());
      return packet.data;
    };
    // Consume the worker ticket only once. No page or arbitrary method is
    // ever transferred back to the answer window or controller.
    const bridge = {projection:read, ticket:async()=>ticket,
      chromium:managed.chromium,playwrightVersion:managed.playwrightVersion};
    for (const method of ['prepare','inspect','confirm','watch','retire','stop']) {
      bridge[method] = managed[method].bind(managed);
    }
    if (kind==='renderer') {
      bridge.delivery = managed.delivery.bind(managed);
      worker = await timedProduct(bridge,ticket.arm,authorized,lost);
    } else {
      worker = await managedPage(bridge,'answer',lost);
      check(worker.launch===launch && await worker.current());
      const data = await read(launch);
      const send = attempts(packet.view, bytes=>{
        check(authorized());
        return managed.attempt(launch,bytes);
      });
      await require('./answer.cjs').open(worker,data,send);
    }
    check(authorized() && await worker.current());
    const confirmation = await managed.present(launch,packet.digest);
    check(confirmation.launch===launch && confirmation.sha256===packet.digest &&
      ref(confirmation.receipt) && authorized());
    return Object.freeze({close:worker.close});
  } catch {
    lost();
    if (worker) await worker.close().catch(()=>{});
    throw new Error('DENIED');
  }
}

module.exports = {start,projection,attempts};

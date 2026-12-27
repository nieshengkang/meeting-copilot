'use strict';
// E only. The communication below is between two synthetic test drivers.
// All rendering and capture is performed by the frozen renderer and collector.
const assert = require('node:assert/strict');
const {createInterface} = require('node:readline');
const {exercise} = require('./test_observe.cjs');

async function drive(lines, write) {
  async function read() {
    const {done,value} = await lines.next();
    assert.equal(done,false);
    return JSON.parse(value);
  }
  const {domain,input,arm} = await read();
  const rpc = async (op, value) => {
    write(JSON.stringify({op,value})+'\n');
    return read();
  };
  const pair = await exercise(arm,input,{domain,
    consume:key=>rpc('consume',key),
    recheck:(key,phase)=>rpc(phase==='consume'?'prepare':phase,key),
    seal:pair=>rpc('save',pair)});
  write(JSON.stringify({op:'end',value:pair.seen.task})+'\n');
}

if (require.main===module && process.argv[2]==='--synthetic') {
  const stream = createInterface({input:process.stdin, terminal:false});
  drive(stream[Symbol.asyncIterator](),data=>process.stdout.write(data))
    .catch(err=>{console.error(err);process.exitCode=1;})
    .finally(()=>stream.close());
} else if (require.main===module) {
  require('node:test')('E driver rejects a truncated observation request', async ()=>{
    await assert.rejects(drive({next:async()=>({done:true})},assert.fail));
  });
}

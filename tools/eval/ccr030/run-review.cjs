// Explicit synthetic input only. The worker never receives a ballot, a gold ID
// or a task answer. Return anonymous positions, not quotations or review text.
const { Worker, isMainThread, parentPort, workerData } = require('node:worker_threads');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

function keys(obj, names) {
  assert.deepEqual(Object.keys(obj).sort(), names.split(' ').sort());
}
function code(value) {
  assert(typeof value === 'string' && /^[A-Za-z][A-Za-z0-9_-]{0,47}$/.test(value));
  return value;
}
function unique(values) { assert.equal(new Set(values).size, values.length); }

function parseInput(text) {
  const data = JSON.parse(text);
  // JSON.parse silently takes the last duplicate. Scan the validated tokens
  // and compare decoded field names, including unicode escape spellings.
  const objects = [];
  for (const match of text.matchAll(/"(?:[^"\\]+|\\.)*"\s*:?|[{}]/g)) {
    const token=match[0];
    if (token==='{') objects.push(new Set());
    else if (token==='}') objects.pop();
    else if (token.endsWith(':')) {
      const name=JSON.parse(token.slice(0,-1));
      assert(!objects.at(-1).has(name));
      objects.at(-1).add(name);
    }
  }
  return data;
}

function snapshot(task) {
  keys(task, 'id group topic meetings documents');
  code(task.id);
  code(task.group);
  assert(typeof task.topic === 'string' && task.topic.length <= 60);
  assert(Array.isArray(task.meetings) && task.meetings.length >= 1 && task.meetings.length <= 8);
  assert(task.meetings.length === 1 || task.topic.trim());
  assert(Array.isArray(task.documents) && task.documents.length <= 3);
  const speeches = [], baseline = [];
  const [current, ...prior] = task.meetings.map(m => {
    keys(m, 'id startedAt rows');
    const id = code(m.id);
    assert(typeof m.startedAt==='string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(m.startedAt));
    assert(new Date(m.startedAt.slice(0,10)).toISOString().startsWith(m.startedAt.slice(0,10)+'T'));
    assert(Date.parse(m.startedAt)<=Date.now() && Array.isArray(m.rows) && m.rows.length);
    for (const row of m.rows) {
      keys(row, 'id startMs text');
      assert(typeof row.text === 'string' && Number.isSafeInteger(row.startMs) && row.startMs >= 0);
      speeches.push({ ...row,id:code(row.id),utteranceId:row.id,meetingId:id,meetingTitle:id,
        speaker:'synthetic',startedAt:m.startedAt });
    }
    return {id,started_at:m.startedAt};
  });
  unique(task.meetings.map(m=>m.id));
  assert(prior.every(m=>Date.parse(m.started_at)<Date.parse(current.started_at)));
  const documents = task.documents.map(d=>{
    keys(d,'id version chunks');
    const docId=code(d.id), version=code(d.version);
    assert(Array.isArray(d.chunks) && d.chunks.length);
    d.chunks.forEach((row,chunkIndex)=>{
      keys(row,'id heading text');
      assert(typeof row.heading==='string' && typeof row.text==='string');
      baseline.push({...row,id:code(row.id),chunkId:row.id,chunkIndex,docId,kbId:'kb',filename:docId,version});
    });
    return {id:docId,version};
  });
  unique(documents.map(d=>d.id));
  unique([...speeches,...baseline].map(item=>item.id));
  const chars = rows=>rows.reduce((n,r)=>n+r.text.length,0);
  if (speeches.length>6000 || chars(speeches)>240000 || baseline.length>400 ||
      chars(speeches)+chars(baseline)>600000) return null;
  return {scope:{current,prior,topic:task.topic,documents}, speeches, baseline};
}

function summarize(input, report) {
  const {decisions,review}=report;
  const documents = new Map(input.baseline.map(d=>[d.id,d]));
  const refs = r=>r.sourceIds;
  const locations = new Map(input.speeches.map(row=>[row.id,row.text]));
  function question(row) {
    const quote=row.before || row.detail;
    const matches=[];
    for (const id of row.sourceIds) {
      const text=locations.get(id);
      if(!text || !quote) continue;
      const start=text.indexOf(quote);
      if(start>=0 && start===text.lastIndexOf(quote)) matches.push({id,start,end:start+quote.length});
    }
    return {refs:refs(row),matches,unverified:!matches.length};
  }
  const positions = r=>refs(r).filter(id=>documents.has(id)).map(id=>({
    id, version:documents.get(id).version, index:documents.get(id).chunkIndex,
  }));
  const visible = [];
  for (const change of review.changes) {
    const query = refs(change).filter(id=>!documents.has(id));
    if (change.before) visible.push({query,kind:'direct',positions:positions(change)});
    for (const lead of change.weak || []) visible.push({query,kind:'weak',positions:positions(lead)});
  }
  return {
    timeline:decisions.timeline.map(e=>({id:e.atId,offset:e.offset,length:e.detail.length,kind:e.kind,state:e.state})),
    high:decisions.open.filter(q=>!q.questionOnly).map(question),
    ordinary:decisions.open.filter(q=>q.questionOnly && !q.possible).map(question),
    possible:decisions.possible.map(question), answered:decisions.resolved.map(question), brief:decisions.brief.map(refs),
    visible, cases:review.cases.map(c=>({sources:refs(c),testable:c.testable===true,kind:c.kind})),
  };
}

// Bundle the actual product Worker and the direct entry into the same clean
// process. No eval of task content. No fixture keys are surfaced on errors.
if (!isMainThread) {
  const bundle = require('node:vm');
  const context = bundle.createContext({self:{}});
  const source = new bundle.Script(workerData);
  source.runInContext(context);
  parentPort.on('message', input=>{
    try {
      let fromWorker;
      context.self.postMessage = value=>{fromWorker=value;};
      context.self.onmessage({data:structuredClone(input)});
      let direct = null;
      try { direct = context.runner.analyze(input); } catch { /* expect identical rejection */ }
      const parity = JSON.stringify(direct) === JSON.stringify(fromWorker);
      parentPort.postMessage({state:direct && parity?'ok':'error', parity,
        ...(parity && direct ? summarize(input,direct) : {})});
    } catch { parentPort.postMessage({state:'error',parity:false}); }
  });
} else if (require.main===module) {
  main().catch(()=>{console.error('Synthetic review rejected. Check schema and task scope.');process.exitCode=2;});
}

async function main() {
  const file=process.argv[2];
  assert(process.argv.length===3 && !/^[\\/]{2}/.test(file) && file.endsWith('.json'));
  const data=parseInput(readFileSync(file,'utf8').replace(/^\uFEFF/,''));
  keys(data,'schema mode run_id tasks task_count');
  assert(data.mode==='synthetic' && data.schema==='ccr030/1' && Array.isArray(data.tasks));
  code(data.run_id);
  assert(data.task_count===data.tasks.length && data.tasks.length>0);
  unique(data.tasks.map(t=>t.id));
  const frontend=path.resolve(__dirname,'../../../frontend');
  const {buildSync}=require(path.join(frontend,'node_modules/esbuild'));
  const bundled=buildSync({stdin:{contents:"import './engine.worker.ts'; export {analyze} from './report.ts';",
    resolveDir:path.join(frontend,'src/review')},platform:'browser',write:false,bundle:true,format:'iife',
    globalName:'runner',logLevel:'silent'}).outputFiles[0].text;
  const tasks=[];
  for(const task of data.tasks) {
    const input=snapshot(task);
    let result={state:'error',reason:'limit'};
    if(input) {
      const worker=new Worker(__filename,{workerData:bundled});
      try {
        result=await new Promise(resolve=>{
          const alarm=setTimeout(()=>resolve({state:'timeout'}),30000);
          worker.once('message',data=>{clearTimeout(alarm);resolve(data);});
          worker.once('error',()=>{clearTimeout(alarm);resolve({state:'error',parity:false});});
          worker.postMessage(input);
        });
      } finally { await worker.terminate(); }
    }
    tasks.push({id:task.id,group:task.group,...result});
  }
  process.stdout.write(JSON.stringify({...data,tasks}));
}

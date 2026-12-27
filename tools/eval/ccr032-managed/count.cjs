'use strict';

// Merge proof is isolated from the renderer. Only the fixed count record is sent
// back. No source tree, dependency lookup, or path comes from the role client.
const {createHash} = require('node:crypto');
const {fork} = require('node:child_process');
const vm = require('node:vm');

const PIN = Object.freeze({
  source: '8f546f5a030ab07180ef42e82f56162226c018a4bab3ed3546c3d00d4327cd82',
  worker: '9dbc8579b3ed5f33f4fcaa1c20b9d22c0e80d0059cda48648ce4531e16d7bbba',
  typescript: '3ae902c92cc44dace175c0e69e13a4b0899f6983c6121d76b9ab8dd5795e7675',
});

const digest = text => createHash('sha256').update(text, 'utf8').digest('hex');
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
function demand(ok) {
  if (!ok) throw new Error('probe');
}

function instrument(ts, source) {
  demand(ts.version === '5.9.3');
  const tree = ts.createSourceFile('requirements.ts', source, ts.ScriptTarget.ES2022, true);
  demand(tree.parseDiagnostics.length === 0);
  const points = [];
  function visit(node) {
    if (ts.isCallExpression(node) && node.expression.getText(tree) === 'incorporate' &&
        node.arguments[0]?.getText(tree) === 'report.cases') points.push(node);
    ts.forEachChild(node, visit);
  }
  visit(tree);
  const [site] = points;
  demand(points.length === 1 && ts.isExpressionStatement(site.parent) &&
    ts.isBlock(site.parent.parent) && site.getText(tree) ===
    "incorporate(report.cases, review.cases, 'draft', identity)");
  const start = site.getStart(tree);
  return source.slice(0, start) + '__recordCCR32(review.cases.length);\n' + source.slice(start);
}

function compile(ts, sources, counts) {
  const compiled = new Map();
  const self = {};
  const context = vm.createContext({self, __recordCCR32: n => counts.push(n)});
  function link(id) {
    demand(/^\.\/[a-zA-Z.]+$/.test(id));
    if (compiled.has(id)) return compiled.get(id);
    const filename = id.slice(2) + '.ts';
    demand(Object.hasOwn(sources, filename));
    const result = ts.transpileModule(sources[filename], {
      fileName: filename, reportDiagnostics: true,
      compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022},
    });
    demand(result.diagnostics.length === 0);
    const exports = {};
    compiled.set(id, exports);
    const fn = vm.runInContext('(function(exports,require){\n' + result.outputText + '\n})', context);
    fn(exports, link);
    return exports;
  }
  link('./engine.worker');
  return self;
}

function invoke(worker, input) {
  const messages = [];
  worker.postMessage = message => messages.push(message);
  worker.onmessage({data: structuredClone(input)});
  demand(messages.length === 1 && messages[0] !== undefined);
  return messages[0];
}

function failure(difference, equivalent = null) {
  return {before_merge: null, after_merge: null, testable: null, equivalent, difference};
}

function compare(original, plain, counted, counts, visible) {
  if (!same(original, plain) || !same(plain, counted)) return failure('report', false);
  if (original === null) return failure('worker');
  if (visible.failed) return failure('display', false);
  const {changes, cases} = original.review;
  if (counts.length !== changes.length || counts.some(n => !Number.isSafeInteger(n) || n <= 0)) {
    return failure('probe');
  }
  if (!visible.complete || visible.drafts.some(d => d.sourceIds.includes(null))) {
    return failure('incomplete');
  }
  // Match in the candidate's actual panel order, including every attribution.
  const expected = [false, true].flatMap(ready => cases.filter(c => c.testable === ready))
    .map(c => ({kind: c.kind, title: c.title, given: c.given, when: c.when, then: c.then,
      testable: c.testable, missing: c.missing?.length ? '缺少' + c.missing.join('、') + '，仅供检查。' : null,
      sourceIds: c.sourceIds}));
  if (!same(expected, visible.drafts)) return failure('display', false);
  const before = counts.reduce((sum, n) => sum + n, 0);
  if (before < cases.length) return failure('probe');
  return {before_merge: before, after_merge: cases.length, testable: cases.filter(c => c.testable).length,
    equivalent: true, difference: null};
}

function evaluate({material, input, visible}) {
  const {typescript, worker, sources} = material;
  demand(typeof worker === 'string' && digest(worker) === PIN.worker);
  demand(typeof typescript === 'string' && digest(typescript) === PIN.typescript);
  const tree = Object.fromEntries(Object.keys(sources).sort().map(k => [k, digest(sources[k])]));
  demand(digest(JSON.stringify(tree)) === PIN.source);
  const compiler = vm.createContext({});
  vm.runInContext(typescript, compiler);
  const {ts} = compiler;
  const revised = {...sources, 'requirements.ts': instrument(ts, sources['requirements.ts'])};
  const packaged = {};
  vm.runInNewContext(worker, {self: packaged});
  const counters = [];
  return compare(invoke(packaged, input), invoke(compile(ts, sources, []), input),
    invoke(compile(ts, revised, counters), input), counters, visible);
}

if (require.main === module && process.send) {
  process.once('message', request => {
    let result;
    try { result = evaluate(request); }
    catch { result = failure('probe'); }
    process.send(result, () => process.disconnect());
  });
}

async function countAudit(material, input, visible, signal) {
  if (signal?.aborted) return failure('probe');
  return new Promise(resolve => {
    const child = fork(__filename, [], {
      execArgv: [], serialization: 'advanced', env: {SystemRoot: process.env.SystemRoot},
      windowsHide: true, stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
    });
    let received = null;
    const cancel = () => child.kill();
    const timer = setTimeout(cancel, 30000);
    signal?.addEventListener('abort', cancel, {once: true});
    const finish = code => {
      clearTimeout(timer);
      signal?.removeEventListener('abort', cancel);
      resolve(code === 0 && received && !signal?.aborted ? received : failure('probe'));
    };
    child.once('message', result => { received = result; });
    child.once('error', () => finish(null));
    child.once('exit', finish);
    child.send({material, input, visible}, err => { if (err) cancel(); });
  }).catch(() => failure('probe'));
}

module.exports = {countAudit, compare, instrument};

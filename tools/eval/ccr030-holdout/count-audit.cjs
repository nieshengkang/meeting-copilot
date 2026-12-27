'use strict';

// T31-5. This process has no renderer handle. Never reuse its output as an
// observation, or as a source of displayed values. Only return aggregate counts.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { fork } = require('node:child_process');
const { createHash } = require('node:crypto');
const { workerInput } = require('./reader.cjs');
const { renderer } = require('./host.cjs');
const frontend = path.resolve(__dirname, '../../../frontend');
const sourceRef = '8f546f5a030ab07180ef42e82f56162226c018a4bab3ed3546c3d00d4327cd82';
const sha = s => createHash('sha256').update(s).digest('hex');
function check(ok) {
  if (!ok) throw new Error('probe_unavailable');
}

function sourceFiles() {
  const base = path.join(frontend, 'src/review');
  const entries = fs.readdirSync(base).filter(name => name.endsWith('.ts')).sort().map(name => {
    const file = path.join(base, name);
    check(fs.lstatSync(file).isFile());
    return [name, fs.readFileSync(file, 'utf8').replaceAll('\r\n', '\n')];
  });
  check(sha(JSON.stringify(Object.fromEntries(entries.map(([file, source]) => [file, sha(source)])))) === sourceRef);
  return new Map(entries);
}

function instrument(source) {
  const ts = require(path.join(frontend, 'node_modules/typescript'));
  check(ts.version === '5.9.3');
  const ast = ts.createSourceFile('requirements.ts', source, ts.ScriptTarget.ES2022, true);
  check(!ast.parseDiagnostics.length);
  const sites = [];
  function walk(node) {
    if (ts.isCallExpression(node) && node.expression.getText(ast) === 'incorporate' &&
        node.arguments[0]?.getText(ast) === 'report.cases') sites.push(node);
    ts.forEachChild(node, walk);
  }
  walk(ast);
  check(sites.length === 1 && ts.isExpressionStatement(sites[0].parent) &&
    ts.isBlock(sites[0].parent.parent) &&
    sites[0].getText(ast) === "incorporate(report.cases, review.cases, 'draft', identity)");
  const offset = sites[0].getStart(ast);
  return source.slice(0, offset) + '__countDrafts(review.cases.length);\n' + source.slice(offset);
}

// Transpile only the verified in-memory tree. Resolution is restricted to the
// same directory. A third, packaged Vite Worker is the independent reference.
function sourceWorker(files, probes) {
  const ts = require(path.join(frontend, 'node_modules/typescript'));
  check(ts.version === '5.9.3');
  const self = {};
  const modules = new Map();
  const context = vm.createContext({ self, __countDrafts: n => probes.push(n) });
  function load(id) {
    if (modules.has(id)) return modules.get(id);
    check(/^\.\/[a-zA-Z.]+$/.test(id));
    const file = id.slice(2) + '.ts';
    const source = files.get(file);
    check(typeof source === 'string');
    const out = ts.transpileModule(source, { fileName: file, reportDiagnostics: true,
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } });
    check(!out.diagnostics.length);
    const exports = {};
    modules.set(id, exports);
    vm.runInContext('(function(require,exports){' + out.outputText + '\n})', context)(load, exports);
    return exports;
  }
  load('./engine.worker');
  return self;
}

function run(self, data) {
  const responses = [];
  self.postMessage = value => responses.push(value);
  self.onmessage({ data: structuredClone(data) });
  check(responses.length === 1 && responses[0] !== undefined);
  return responses[0];
}

function packagedWorker() {
  const self = {};
  const { files } = renderer('candidate');
  vm.runInNewContext(files.get('/assets/engine.worker-X4UGaeex.js').toString('utf8'), { self });
  return self;
}

function failed(difference, equivalent = null) {
  return { before_merge: null, after_merge: null, testable: null, equivalent, difference };
}

function compare(reference, plain, counted, probes, visible) {
  if (JSON.stringify(reference) !== JSON.stringify(plain) || JSON.stringify(plain) !== JSON.stringify(counted)) {
    return failed('report', false);
  }
  if (!reference) return failed('worker');
  if (visible?.failed) return failed('display', false);
  const { cases, changes } = reference.review;
  if (probes.length !== changes.length || probes.some(n => !Number.isSafeInteger(n) || n < 1)) {
    return failed('probe');
  }
  if (!visible?.complete || visible.drafts.some(item => item.sourceIds.includes(null))) return failed('incomplete');
  const expected = [...cases.filter(c => !c.testable), ...cases.filter(c => c.testable)].map(c => ({
    kind: c.kind, title: c.title, given: c.given, when: c.when, then: c.then, testable: c.testable,
    missing: c.missing?.length ? '缺少' + c.missing.join('、') + '，仅供检查。' : null, sourceIds: c.sourceIds,
  }));
  if (JSON.stringify(visible.drafts) !== JSON.stringify(expected)) return failed('display', false);
  const before_merge = probes.reduce((a, b) => a + b, 0);
  if (before_merge < cases.length) return failed('probe');
  return { before_merge, after_merge: cases.length, testable: cases.filter(c => c.testable).length,
    equivalent: true, difference: null };
}

function evaluate(input, visible) {
  const data = workerInput(input);
  const files = sourceFiles();
  const probes = [];
  const reference = run(packagedWorker(), data);
  const plain = run(sourceWorker(files, []), data);
  files.set('requirements.ts', instrument(files.get('requirements.ts')));
  const counted = run(sourceWorker(files, probes), data);
  return compare(reference, plain, counted, probes, visible);
}

if (require.main === module && process.send) {
  process.once('message', packet => {
    let result;
    try { result = evaluate(packet.input, packet.visible); }
    catch { result = failed('probe'); }
    process.send(result, () => process.disconnect());
  });
}

function countAudit(input, visible) {
  return new Promise(resolve => {
    const child = fork(__filename, [], {
      execArgv: [], env: { SystemRoot: process.env.SystemRoot }, windowsHide: true,
      stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
    });
    let result;
    const timer = setTimeout(() => child.kill(), 30000);
    child.once('message', message => { result = message; });
    child.once('error', () => { clearTimeout(timer); resolve(failed('probe')); });
    child.once('exit', code => {
      clearTimeout(timer);
      resolve(code === 0 && result ? result : failed('probe'));
    });
    child.send({ input, visible }, err => { if (err) child.kill(); });
  }).catch(() => failed('probe'));
}

module.exports = { countAudit, compare, instrument, sourceFiles, packagedWorker, run };

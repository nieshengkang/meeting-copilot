'use strict';

// Two verified renderer *trees* delivered as bytes. No installer, profile,
// builder or path from a handoff is ever opened by this module.
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {compileFunction} = require('node:vm');
const digest = data => createHash('sha256').update(data).digest('hex');
const buildRefs = Object.freeze({
  baseline: '23dd87800a284fab535d01bc8eef5c3e66bad44d7390c3467afbc620dbc44d3a',
  candidate: 'f61cf24d60b069c228637caf85d42b25344b7e968f2104624766267bed742c1c',
});
const source = Object.freeze({baseline:'v1.15.0-beta.1',candidate:'27dfc95'});
const bundles = new WeakSet();

function check(ok) {
  if (!ok) throw new Error('environment_gap');
}

// Match bundle.py FROZEN at 5214d79. Compile the exact verified bytes, never
// resolve the reader through an ambient search path or a pre-populated cache.
function loadReader() {
  let fd;
  try {
    const name = path.resolve(__dirname, '../ccr030-holdout/reader.cjs');
    check(fs.realpathSync.native(name) === name);
    const before = fs.lstatSync(name);
    check(before.isFile() && before.nlink === 1 && before.size === 7165);
    fd = fs.openSync(name,'r');
    const opened = fs.fstatSync(fd);
    const bytes = Buffer.alloc(7166);
    check(before.dev === opened.dev && before.ino === opened.ino &&
      fs.readSync(fd,bytes) === before.size && fs.fstatSync(fd).size === before.size);
    const data = bytes.subarray(0,before.size);
    check(digest(data) === '5a87f77aa36d635507b4fb8bb0a067107ec0e6ed9d8977122f911c9ba0dc0e15');
    const target = {};
    compileFunction(data.toString('utf8'), ['module'], {filename:'approved-reader'})(target);
    return Object.freeze(target.exports);
  } catch { throw new Error('environment_gap'); }
  finally { if (fd !== undefined) fs.closeSync(fd); }
}

const approved = loadReader();
function validate(input) {
  const copy = approved.validate(input);
  if (copy.snapshot.documents.some(doc => doc.chunks.some((r,i) => r.chunk_index !== i))) {
    throw new Error('invalid_input');
  }
  return copy;
}
const reader = Object.freeze({
  validate,
  makeReader: (input, origin, token) => approved.makeReader(validate(input), origin, token),
  workerInput: input => approved.workerInput(validate(input)),
});

function verify(arm, files, manifest, proof) {
  try {
    check(typeof arm === 'string' && Object.hasOwn(buildRefs,arm));
    check(files instanceof Map && files.size === 11 && Object.getPrototypeOf(manifest) === Object.prototype);
    check(proof && proof.source === source[arm] && proof.layout === 'review' &&
      proof.sent === buildRefs[arm] && proof.received === buildRefs[arm] &&
      typeof proof.sender === 'string' && typeof proof.receiver === 'string' &&
      proof.sender && proof.receiver && proof.sender !== proof.receiver);
    const names = Reflect.ownKeys(manifest).sort();
    check(names.length === 11 && names.every(n => typeof n === 'string' && files.has(n)));
    check(Array.isArray(proof.inventory) && proof.inventory.length === names.length);
    const tree = new Map();
    const entries = names.map((name,i) => {
      const f = files.get(name);
      check(Buffer.isBuffer(f) && f.length > 0 && f.length < 2_000_000);
      const bytes = Buffer.from(f);
      const hash = digest(bytes);
      const row = proof.inventory[i];
      check(manifest[name] === hash && row.name === name && row.length === bytes.length && row.sha256 === hash);
      tree.set(name,bytes);
      return [name,hash];
    });
    check(digest(JSON.stringify(Object.fromEntries(entries))) === buildRefs[arm]);
    const workers = names.filter(n => /^\/assets\/engine\.worker-[\w-]+\.js$/.test(n));
    check(tree.has('/index.html') && workers.length === 1);
    const bundle = Object.freeze({
      arm, buildRef:buildRefs[arm],
      worker: () => tree.get(workers[0]).toString('utf8'),
      read: key => tree.has(key) ? Buffer.from(tree.get(key)) : null,
    });
    bundles.add(bundle);
    return bundle;
  } catch { throw new Error('environment_gap'); }
}

function verified(bundle) {
  check(bundles.has(bundle));
  return bundle;
}

module.exports = {verify, verified, buildRefs, reader};

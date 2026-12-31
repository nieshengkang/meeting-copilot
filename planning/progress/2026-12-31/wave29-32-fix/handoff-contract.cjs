// Run from the repository root with the project's Node and Python dependencies.
// node planning/progress/2026-12-31/wave29-32-fix/handoff-contract.cjs
// Only synthetic fixtures. The companion process runs the ASGI app in memory.
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const esbuild = require(path.resolve('frontend/node_modules/esbuild'));

const bundle = esbuild.buildSync({
  stdin: {
    contents: `
      export { buildHandoffDraft, reconcileEditedHandoffDraft, toHandoffCandidates } from './review/agent/handoffDraft';
      export { computeHandoffCanonicalDigest } from './agent/HandoffPreview';
      export { computePreviewDigest } from './agent/copyGuard';
      export { validateCreated, validateSubmitted, validateStatus, validateHandoffResumed, extractValidatedCandidateSlots } from './agent/api';
    `,
    resolveDir: path.resolve('frontend/src'),
    loader: 'ts',
  },
  define: { 'import.meta.env.BASE_URL': '"./"' },
  jsx: 'automatic', write: false, bundle: true, platform: 'node', format: 'cjs', target: 'es2022',
});
const frontend = { exports: {} };
new Function('require', 'module', bundle.outputFiles[0].text)(require, frontend);
const api = frontend.exports;
const { documents, meeting } = JSON.parse(fs.readFileSync('e2e/fixtures/w29/materials.json', 'utf8'));
const utterances = fs.readFileSync('e2e/fixtures/w29/transcript.jsonl', 'utf8')
  .trim().split(/\r?\n/).map((line) => JSON.parse(line));

async function probe(version) {
  // Hold the material and selected draft fixed. Only vary the KB version metadata.
  const oldDoc = documents.v1;
  const newDoc = { ...documents.v4, version };
  const draftVersion = 'v4';
  const draft = api.buildHandoffDraft({ oldDoc, newDoc, draftVersion, meetingUtterances: utterances });
  const reviewed = api.reconcileEditedHandoffDraft(draft, draft.plainText);
  assert.equal(reviewed.ok, true);
  const items = api.toHandoffCandidates(reviewed.reconciledDraft);
  assert.equal(items.length, reviewed.reconciledDraft.items.length);
  assert.equal(items.some((item) => item.user_edited), false);
  const mismatch = ['V2.1', 'V3'].includes(version);
  assert.equal(items.some((item) => item.gap_codes.includes('version_mismatch_no_cross_borrow')), mismatch);
  if (mismatch) assert.equal(items.some((item) => item.verified), false);
  api.extractValidatedCandidateSlots('handoff', items);
  const { snapshot } = await api.computeHandoffCanonicalDigest({
    kb_id: oldDoc.kb_id, old_doc: oldDoc, new_doc: newDoc, meeting, utterances, draft_version: draftVersion,
  });
  const project = ({ doc_id, version }) => ({ doc_id, version });
  const scope = {
    kb_id: oldDoc.kb_id, old_doc: project(oldDoc), new_doc: project(newDoc),
    meeting: { meeting_id: meeting.meeting_id, offset: meeting.offset }, draft_version: draftVersion,
  };
  return {
    create: { scope, generation: 1, snapshot, kind: 'handoff', request_id: '1'.repeat(32) },
    candidates: { generation: 1, snapshot, preview_digest: await api.computePreviewDigest(reviewed.reviewedPlainText), items },
  };
}

async function main() {
  const requests = await Promise.all(['', 'V2.1', 'V3', 'V4', 'V4.2'].map(probe));
  const response = spawnSync('python', ['-B', path.join(__dirname, 'handoff-asgi.py')], {
    input: JSON.stringify(requests), encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1' },
  });
  if (response.error) throw response.error;
  if (response.status !== 0) throw Error(response.stderr);
  const replies = JSON.parse(response.stdout);
  assert.equal(replies.length, requests.length);
  const cases = replies.map(([create, submit, status, resume], index) => {
    const { scope, snapshot } = requests[index].create;
    const { items, preview_digest } = requests[index].candidates;
    const created = api.validateCreated(create);
    const submitted = api.validateSubmitted(submit);
    const waiting = api.validateStatus(status, 'handoff');
    const done = api.validateHandoffResumed(resume);
    assert.equal(created.snapshot, snapshot);
    for (const r of [created, submitted, waiting, done]) {
      assert.equal(r.task_id, created.task_id);
      assert.equal(r.generation, 1);
    }
    const states = [created.state, submitted.state, waiting.state, done.state];
    assert.deepEqual(states, ['RUNNING', 'WAITING_INPUT', 'WAITING_INPUT', 'DONE']);
    assert.deepEqual(waiting.slots, items.map((item) => item.slot));
    assert.equal(done.copy_permit.preview_digest, preview_digest);
    assert.equal(done.copy_permit.expires_in_sec, 10);
    return { new_doc_version: scope.new_doc.version, states, slots: items.length, ttl_seconds: 10 };
  });
  // Never include request bodies, receipts, IDs, paths or source text in the report.
  console.log(JSON.stringify({
    fixture: 'w29 synthetic', draft_version: 'v4', transport: 'in-memory ASGI + LangGraph',
    system_clipboard: false, real_data: false, passed: cases.length, cases,
  }, null, 2));
}
main().catch((error) => { console.error(error); process.exitCode = 1; });

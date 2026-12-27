'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const {chromium} = require('playwright');
const {DeskQueue} = require('./desk.cjs');

function py(code) {
  const r = spawnSync('python', ['-B', '-X', 'utf8', '-c', code],
    {cwd:__dirname, encoding:'utf8', timeout:15000});
  assert.equal(r.status, 0, r.stderr);
  return JSON.parse(r.stdout);
}

const prefix = String.raw`
from projections import Assignment, VIEWS, comparison_rows
from test_registry import record, registry, binding, connection, issue, parts
from registry import ALLOWED
from wire import Rejected
import json

def setup(stage, role, data, members=None, *, cols=None):
    action = next(a for a, roles in ALLOWED[stage].items() if role in roles)
    keys = cols if cols else VIEWS[stage, role][1].split()
    d = record(role, stage, action, keys)
    if members:
        d["groups"]["g1"]["sources"] = members
        d["grants"] = [dict(d["grants"][0], source_set=members)]
    peer = binding(lambda: connection(role), role)
    h = issue(registry(d), peer, role=role, stage=stage, action=action, fields=keys)
    p, _ = h.consume(*parts(action=action))
    return Assignment(p, data, recheck=h.recheck), p, d

def denied(fn):
    try:
        fn()
    except Rejected as exc:
        assert str(exc) == 'DENIED'
        return
    raise AssertionError('accepted')

snapshot = dict(topic="test", timepoint=1000, documents=[], meetings=[
    dict(id="src1",started_at=0,ended_at=100,status="ended",source_mode="live",
         rows=[dict(id="u1",text="重复😀重复<script>window.BAD=1</script>",speaker="s1",start_ms=1),
               dict(id="u2",text="=1+1\r\n组合é",speaker="s2",start_ms=2)])])
base = dict(group="g1",copy_version="v1",source_set=["src1","src2"],snapshot=snapshot,
            snapshot_ref="snapOriginal", rules="只标选区", prompt="请独立核对", balance="balanced",
            version="v1", count=3, inventory=6, proof="ok", secret="DO_NOT_SEND",
            rows=[dict(id="secretId",label="review",detail="detail")])
`;

test("32-05-E1 all roles, invalid scope, hidden nested data and stale drafts", () => {
  const result = py(prefix + `
seen = set()
for stage,role in VIEWS:
    a,p,d = setup(stage,role,base)
    v = a.view()
    seen.add(role)
    blob = json.dumps(v)
    assert all(x not in blob for x in ("DO_NOT_SEND", "secretId", "snapOriginal", "person", '"u1"'))
    if role in "ABXY":
        assert not v["items"]
    d["grants"][0]["status"] = "revoked"
    denied(a.view)
assert seen == set("DABCXYQV")
for changed in (dict(group='g2'),dict(copy_version='v2'),dict(source_set=['src1']),
                dict(rules={'private':'forbidden'}),dict(snapshot=dict(snapshot,answers=['private']))):
    denied(lambda: setup("A14","A",dict(base,**changed)))
denied(lambda: setup("A14","A",base,cols=["snapshot","rules","ledger"]))
for blind_input in [base, dict(base,rows=[dict(base["rows"][0],arm="private")])]:
    denied(lambda: setup("A20","Q",blind_input,cols=["snapshot","rows"]))
denied(lambda: setup("A19","X",base,cols=["snapshot","prompt","answers"]))
a,p,_ = setup("A14","A",base)
b,q,_ = setup("A14","B",base)
assert a.view()["sources"][0]["source"] != b.view()["sources"][0]["source"]
denied(lambda:a.restore(q,dict(snapshot_ref=a.view()["snapshot_ref"],events=[])))
print(json.dumps(a.view()))
`);
  assert.equal(result.mode,'discover');
});

const sample = () => py(prefix + 'print(json.dumps(setup("A14","A",base)[0].view()))');

// The old shell runs only this synthetic DOM test. No real browser enrollment.
async function browser() {
  assert.ok(process.env.QA_CHROMIUM);
  return chromium.launch({headless:true, chromiumSandbox:true, executablePath:process.env.QA_CHROMIUM,
    args:['--disable-background-networking','--disable-component-update','--no-first-run']});
}

async function desk(t, queue, overrides={}) {
  const app = await browser();
  t.after(() => app.close());
  const events = {stops:0,rows:[]};
  const options = {browser:app,view:sample(),authorize:() => true,
    submit:value => {events.rows.push(value);return {receipt:'local1'};},
    stop:() => {events.stops++;}, cleared:() => true, ...overrides};
  return {...await queue.open(options),events};
}

async function lock(page) {
  await page.check('#confirm');
  await page.click('#lock');
  await page.getByText('已锁定，回执 local1').waitFor({timeout:2500});
}

test("32-05-E2 keyboard spans, exact repeated text, emoji, readback and immutable lock", async t => {
  const queue = new DeskQueue();
  const {page,events,close} = await desk(t,queue);
  const logs = [];
  page.on("console",message => logs.push(message.text()));
  page.setDefaultTimeout(3000);
  assert.equal(await page.evaluate(() => window.BAD),undefined);
  const text = page.locator('#passage');
  await text.focus();
  await text.press('Control+Home');
  await text.press('ArrowRight');
  await text.press('ArrowRight');
  await text.press('Shift+ArrowRight');
  await page.click('#add');
  assert.match(await page.innerText('#spans'), /😀/);
  await text.focus();
  await text.press('ArrowRight');
  await text.press('Shift+ArrowRight');
  await text.press('Shift+ArrowRight');
  for (const key of ['evidence','object','action','scope','purpose','lifecycle']) {
    await page.selectOption('#field',key);
    await page.click('#add');
  }
  await page.click('#save');
  assert.equal(await page.locator('#events li').count(),1);
  await page.getByText('修改',{exact:true}).click();
  await page.selectOption('#state','ordinary');
  await page.click('#save');
  await page.selectOption('#source','1');
  assert.match(await text.inputValue(),/^=1\+1/);
  await lock(page);
  const event = events.rows[0].events[0];
  assert.equal(event.status,'ordinary');
  assert.deepEqual(event.evidence.map(p => [p.start,p.end]),[[2,3],[3,5]]);
  assert.equal(await page.locator('#events').count(),0);
  assert.equal(await page.locator('main').count(),0);
  assert.ok(!logs.some(m => m.includes("重复") || m.includes("window.BAD")));
  assert.equal(await close(),true);
  assert.equal(events.stops,0);
});

test("32-05-E3 clean handover, no draft inheritance, interruption blocks batch", async t => {
  const queue = new DeskQueue();
  const first = await desk(t,queue);
  await first.page.check('#empty');
  await lock(first.page);
  assert.deepEqual(first.events.rows[0].events,[]);
  assert.equal(await first.close(),true);
  const next = await desk(t,queue);
  assert.equal(await next.page.isChecked('#empty'),false);
  assert.equal(await next.close(),false);
  assert.equal(next.events.stops,1);
  assert.equal(next.page.isClosed(),true);
  await assert.rejects(queue.open({}),/DENIED/);
});

test("32-05-E3 stale handles, uncleared cache or active connection prohibit next handover", async t => {
  const queue = new DeskQueue();
  const first = await desk(t,queue,{cleared:() => false});
  await assert.rejects(queue.open({}),/DENIED/);
  await first.page.check('#empty');
  await lock(first.page);
  assert.equal(await first.close(),false);
  await assert.rejects(queue.open({}),/DENIED/);
  assert.equal(first.events.stops,1);
});

test("32-05-E1 timed retry rechecks identity, slot and exact evidence", () => {
  assert.equal(py(prefix + `
a,p,d = setup("A19","X",base)
b,q,_ = setup("A19","X",base)
other,r,_ = setup("A14","B",base)
payload = dict(parts=[dict(source=a.view()["sources"][0]["source"],version=None,start=2,end=3)])
for _ in range(2):
    result = a.restore_attempt(p, payload)
    assert result["parts"][0]["source"] == "u1"
denied(lambda: a.restore_attempt(q, payload))
denied(lambda: b.restore_attempt(q, payload))
denied(lambda: other.restore_attempt(r,payload))
denied(lambda: a.restore_attempt(p, dict(parts=[dict(payload["parts"][0],end=999)])))
d["grants"][1]["status"] = "revoked"
denied(lambda: a.restore_attempt(p,payload))
b.close()
denied(b.view)
denied(lambda:b.restore_attempt(q, payload))
print('true')
`),true);
});

test("32-05-E1 independently re-key Q/C rows and reverse C evidence for Discovery", () => {
  assert.equal(py(prefix + `
from test_discovery import intake, sample
from discovery import Discovery
row, events = sample(0)
snap, ref = row["input"], row["snapshot_ref"]
members = [owner["id"] for owner in snap["meetings"]+snap["documents"]]
discovery = Discovery(intake([row]),lambda role:"person" + role)
a = discovery.lock("A",[dict(snapshot_ref=ref,events=events[:2])])
b = discovery.lock("B",[dict(snapshot_ref=ref,events=events[:1])])
common = dict(base,source_set=members,snapshot=snap)
cmp = discovery.compare()
groups = comparison_rows(cmp,a,b,ref,snap)
q,p,_ = setup("A15","Q",dict(common,rows=groups),members)
locked = q.view()
assert len(locked["items"]) == 2
assert not any(x["id"] in {"L0","L1"} for x in locked["items"])
reply = q.restore(p,dict(confirmed=[r["id"] for r in locked["items"] if r["label"] == "待确认"]))
alignment = discovery.align(reply["confirmed"])
assert alignment["disputes"] == 1
denied(q.view)
rows = comparison_rows(alignment,a,b,ref,snap,disputes_only=True)
c,permit,_ = setup("A15","C",dict(common,rows=rows),members)
view = c.view()
assert set(s["source"] for s in locked["sources"]).isdisjoint(s["source"] for s in view["sources"])
position = events[1]["evidence"][0]
src = next(s for s in view["sources"] if s["text"] == snap["meetings"][0]["rows"][1]["text"])
ruling = dict(id=view["items"][0]["id"],disposition="excluded",reason="unrelated",
              events=[],positions=[dict(position,source=src["source"])])
decision = discovery.resolve(c.restore(permit,dict(rulings=[ruling]))["rulings"])
assert decision["rulings"][0]["positions"] == [position]
assert not decision["unresolved"]
print('true')
`),true);
});


test("32-05-E1/E2 proof check requires explicit disposition and reason in both layers", async t => {
  // A07–A12 only acknowledge external proof metadata. No directory, originals,
  // enrollment or actual stage approval are opened by this exercise.
  const view = py(prefix + `
for stage,role in VIEWS:
    if VIEWS[stage,role][0] != 'check': continue
    a,p,_ = setup(stage,role,base)
    assert a.view()['items']
    denied(lambda: a.restore(p,dict(reviewed=[])))
    for choice,why in [('verified','ok'),('blocked','mismatch'),('unknown','ok'),('verified','')]:
        a,p,_ = setup(stage,role,base)
        item = dict(id=a.view()['items'][0]['id'],decision=choice,reason=why,positions=[])
        if why and choice != 'unknown':
            assert a.restore(p,dict(reviewed=[item]))['reviewed'][0]['decision'] == choice
        else:
            denied(lambda: a.restore(p,dict(reviewed=[item])))
print(json.dumps(setup('A13','D',base)[0].view()))
`);
  const {page,events,close} = await desk(t,new DeskQueue(),{view});
  assert.equal(await page.isVisible('#tasks'),true);
  for (const choice of ['', 'blocked']) {
    if (choice) await page.selectOption('#decision',choice);
    await page.check('#confirm');
    await page.click('#lock');
    assert.equal(events.rows.length,0);
    assert.equal(await page.isChecked('#confirm'),false);
  }
  await page.fill('#reason','mismatch');
  await lock(page);
  assert.deepEqual(events.rows,[{reviewed:[{
    id:view.items[0].id,decision:'blocked',reason:'mismatch',positions:[]
  }]}]);
  assert.equal(await close(),true);
});

test('32-11-E2 A20 desk enforces local aliases, no metadata, no whole snapshot', () => {
  const {validate} = require('./desk.cjs');
  const view = py(`
import json
from test_blind import make_book, series, desk
book = make_book()
print(json.dumps(desk(book,*series(book),book.actor).desk()))
`);
  validate(view);
  for (const f of [v => v.notes.push({name:'时间', value:'never'}),
    v => {v.sources[0].version='candidate';}, v => {v.sources[0].label='doc1';},
    v => {v.items[0].id='stable';}]) {
    const changed = structuredClone(view);
    f(changed);
    assert.throws(() => validate(changed), /DENIED/);
  }
});

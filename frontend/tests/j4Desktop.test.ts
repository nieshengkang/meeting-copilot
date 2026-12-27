// @vitest-environment node
import { PassThrough } from 'node:stream';
import { EventEmitter } from 'node:events';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { ChildProcess } from 'node:child_process';
import { it, expect, vi } from 'vitest';
import { BackendManager, type SpawnLike } from '../electron/backendManager';
import { DecisionHost, type TrustedDialogs } from '../electron/decisionMemoryHost';
import { allowed } from '../electron/decisionMemoryTypes';
import { digestOf, type Wire } from '../electron/decisionMemoryWire';
import { candidates, codePoints, utf16, linked } from '../src/review/memory/evidence';
import { traceDecisions } from '../src/review/decisions';

const speech = {
  id: 'a', meetingId: 'a', utteranceId: 'utt_a', speaker: 'A', startMs: 20, meetingTitle: 'A',
  startedAt: '2025-01-05T12:00:00Z', text: '决定新用户首单退款上限为100元。',
};
const list = { selection: { meeting_ids: ['a'], topic: '' }, view: 'history' as const };
const record = { decision_id: 'b'.repeat(32), revision: 1, state: 'current' as const, epoch: '0' };

it('never offers a request for verification as a confirmed memory', () => {
  for (const text of [
    '确认一下退款条件。', '我先确认一下，确认后再调整。', '确 定 一 下，确认额度为100元。',
    '确认下退款期限吧。', '嗯，确认订单后发货。', '确认退款上限是多少。', '确认退款失败最多重试几次。',
    '确认下退款期限。', '确定下发货时间。', '确认后发通知。', '确认订单后发货。',
    '我们确认付款成功后，系统通知用户。', '确定 下 发货 时间，确认后再发通知。', '确认下退款期限，确认后发货。',
  ]) {
    const rows = [{ ...speech, text }];
    expect(traceDecisions(rows, '').timeline.some(e => e.state === 'current'), text).toBe(false);
    expect(candidates(rows, '', speech.meetingId), text).toEqual([]);
  }
});

it('retains concrete schedules, assignments and decisions about confirmation workflows', () => {
  for (const text of [
    '确定下周五上线。', '确认下单状态为已支付。', '决定确认订单后发货。', '确定退款审核周期为7天。',
    '确认后台管理权限为只读。', '确认下周发货时间为周五。', '确定下周末停用。',
  ]) {
    const rows = [{ ...speech, text }];
    expect(traceDecisions(rows, '').timeline.map(e => e.state), text).toEqual(['current']);
    expect(candidates(rows, '', speech.meetingId).map(c => c.detail), text).toEqual([text.slice(0, -1)]);
  }
});

it('converts Unicode offsets in both directions without truncation', () => {
  const text = '🚀上线A，不上线B。';
  for (const [a,b] of [[1,4],[5,9]]) {
    expect(codePoints(text,a+1,b+1)).toEqual({start_cp:a,end_cp:b});
    expect(utf16(text,a,b)).toEqual([a+1,b+1]);
  }
  expect(codePoints('e\u0301',0,1)).toBeUndefined();
  expect(codePoints('e\u0301',0,2)).toBeDefined();
  expect(codePoints('\ud800',0,1)).toBeUndefined();
  expect(codePoints('a'.repeat(600),0,240)).toBeDefined();
  expect(codePoints('a'.repeat(601),0,240)).toBeUndefined();
  expect(codePoints('a'.repeat(600),0,241)).toBeUndefined();
});
it('accepts independent decisions, denies partial, duplicate and disputed statements', () => {
  const select = (text:string) => candidates([{ ...speech,text }],'','a');
  expect(select('决定甲为100元；决定乙为200元。').map(c => c.source.start_cp)).toEqual([0,9]);
  for (const text of ['提议甲为100元。','甲为100元。','决定甲为100元，尚未获批。','决定甲为100元。决定甲为200元。',
    '决定甲为100元。决定甲为100元。','决定甲为100元，决定乙为200元。']) expect(select(text)).toEqual([]);
  for (const pending of ['等待老板签字','待领导同意']) {
    expect(select('决定新用户首单退款上限为100元，' + pending + '。')).toEqual([]);
  }
  for (const qualifier of ['此决定作废。','仅限北京。','但最终没获准。','预算通过后才生效。','上述决定撤销。']) {
    expect(select(speech.text + qualifier)).toEqual([]);
  }
  expect(select('决定甲为100元；甲从100元改为200元。').map(c => c.detail)).toEqual(['甲从100元改为200元']);
});
it('requires the selected predecessor to match the object, audience and quoted prior value', () => {
  const original = candidates([speech], '', 'a')[0];
  const previous = {
    ...record, action: 'confirm' as const, confirmed_at:'', state_at:'', state_seq:'1',
    labels: { object_label:'退款', metric:'上限', scope:'新用户' },
    evidence: { ...original.source, start_ms:20, valid:true, text:speech.text },
  };
  const attempt = (text: string) => {
    const next = { ...speech, id:'b', meetingId:'b', utteranceId:'utt_b', startMs:200, text };
    const all = [speech, next];
    const source = candidates(all, '', 'b')[0].source;
    return linked(all, '', source, previous);
  };
  expect(attempt('新用户首单退款上限从100元改为200元。')).toBe(true);
  expect(attempt('撤回新用户首单退款上限。')).toBe(true);
  expect(attempt('决定老用户首单退款上限为100元。')).toBe(false);
  expect(attempt('决定新用户首单运费上限为100元。')).toBe(false);
  expect(attempt('决定新用户首单退款上限为100元，仅限周末。')).toBe(false);
});
it('rejects invented routes, mixed cleanup selections and forged inputs', () => {
  expect(allowed('list',list)).toBe(true);
  expect(allowed('list',{ ...list, url:'https://example.invalid' })).toBe(false);
  expect(allowed('list',{ ...list, selection:{mode:'cleanup'} })).toBe(false);
  expect(allowed('list',{ ...list, selection:{meeting_ids:['../a'],topic:''} })).toBe(false);
  expect(allowed('requestChange',{page_generation:'a'.repeat(32),action:'forget',target:record,operation_id:'a'})).toBe(false);
});
it('digest is stable across ties and changes on speaker, text, time or ID change', () => {
  const m = {id:'a',title:'A',started_at:speech.startedAt,ended_at:'2025-01-05T13:00:00Z',utterance_count:2,status:'ended',source_mode:'live'};
  const a = {meeting_id:'a',utterance_id:'a',start_ms:20,end_ms:200,speaker_id:'a',speaker_name:'A',channel:'loopback',text:speech.text};
  const b = {...a,utterance_id:'b'};
  const digest = digestOf('',[[m,[a,b]]]);
  expect(digestOf('',[[m,[b,a]]])).toBe(digest);
  for (const change of [{text:'变更'}, {utterance_id:'z'}, {end_ms:201}, {speaker_id:'b'}]) {
    expect(digestOf('',[[m,[{...a,...change},b]]])).not.toBe(digest);
  }
});

function hostFixture() {
  const calls: string[] = [];
  const post = vi.fn(async (route: string) => {
    calls.push(route);
    if (route === 'list') return { items:[record],epoch:'0',next_cursor:null };
    if (route === 'prepare') return { operation_id:'1'.repeat(32), preview_id:'2'.repeat(32),
      preview:{ action:'forget' }, epoch:'0', expires_in_s:120 };
    if (route === 'commit') throw Error();
    return { cancelled:true };
  });
  const dialogs: TrustedDialogs = {
    review: async () => true, authorize: async () => false, choose: async () => 'cancel', close: vi.fn(),
  };
  return { calls,dialogs, host:new DecisionHost({post} as unknown as Wire,dialogs,()=>true) };
}
it('denied cleanup is network silent, unknown commit never repeats', async () => {
  const {host,calls}=hostFixture();
  expect(await host.openCleanup()).toBe('closed');
  expect(calls).toEqual([]);
  const {page_generation}=await host.list(list);
  expect(await host.requestChange({page_generation,action:'forget',target:record})).toBe('unknown');
  expect(await host.checkResult({page_generation})).toBe('unknown');
  expect(calls).toEqual(['list','prepare','commit']);
});
it('pending authorization cannot commit after cancel, expiry, or failed dialog',async () => {
  for (const mode of ['cancel','expiry','failure']) {
    const {host,dialogs,calls}=hostFixture();
    const {page_generation}=await host.list(list);
    dialogs.review=async (_,deadline)=>{
      if(mode==='cancel') await host.cancel({page_generation});
      if(mode==='expiry') vi.spyOn(performance,'now').mockReturnValue(deadline);
      if(mode==='failure') throw Error();
      return true;
    };
    await host.requestChange({page_generation,action:'forget',target:record}).catch(()=>{});
    expect(calls).not.toContain('commit');
    expect(calls).toContain('cancel');
    vi.restoreAllMocks();
  }
});
it('rejects late page responses and never opens a cleanup page after reset or disconnect',async()=>{
  for(const disconnect of [true,false]) {
    let live=true;
    let resolve!: (v:unknown)=>void;
    const response=new Promise<unknown>(done=>{resolve=done;});
    const post=vi.fn(async(route:string)=>route==='list'?response:{cancelled:true});
    const dialogs:TrustedDialogs={
      review:vi.fn(),authorize:async()=>true,choose:vi.fn(),close:vi.fn(),
    };
    const host=new DecisionHost({post} as unknown as Wire,dialogs,()=>live);
    const pending=host.openCleanup();
    await Promise.resolve();
    if(disconnect) live=false;
    else host.reset();
    resolve({epoch:'0',items:[record],next_cursor:null});
    await expect(pending).rejects.toThrow();
    expect(dialogs.choose).not.toHaveBeenCalled();
    expect(dialogs.review).not.toHaveBeenCalled();
  }
  const {host}=hostFixture();
  const late=host.list(list);
  host.reset();
  await expect(late).rejects.toThrow();
  const page=await host.list(list);
  await host.cancel({page_generation:page.page_generation});
  await expect(host.requestChange({page_generation:page.page_generation,action:'forget',target:record})).rejects.toThrow();
});
it('managed launch transmits one private frame per start, rotates and fails closed on version mismatch',async()=>{
  const dataDir=mkdtempSync(join(tmpdir(),'mc-j4-'));
  const executable=process.execPath;
  const frames:string[]=[];
  const publicData:string[]=[];
  let version='1.14.1';
  const spawnFn:SpawnLike=(_cmd,args,opts)=>{
    publicData.push(JSON.stringify([args,opts.env]));
    const child=Object.assign(new EventEmitter(),{
      stdin:new PassThrough(),stdout:new PassThrough(),stderr:new PassThrough(),exitCode:null,
      kill:()=>{queueMicrotask(()=>child.emit('exit',0));return true;},
    });
    child.stdin.on('data',chunk=>frames.push(chunk.toString()));
    setTimeout(()=>child.stdout.write(JSON.stringify({event:'server.ready',host:'127.0.0.1',port:41111,version})+'\n'),10);
    return child as unknown as ChildProcess;
  };
  const candidate={dataDir,executable,enabled:true};
  const manager=new BackendManager({
    dataDir,spawnFn,packagedExecutable:executable,backendArgs:['--j4-candidate'],candidate,runtimeProfile:'production',
    fetchFn:async()=>Response.json({status:'ok',version}),
  });
  try {
    publicData.push(JSON.stringify(await manager.start()));
    expect(manager.memoryWire).toBeDefined();
    publicData.push(JSON.stringify(await manager.restart()));
    expect(manager.memoryWire).toBeDefined();
    version='0.1.0';
    await manager.restart();
    expect(manager.memoryWire).toBeUndefined();
    candidate.enabled=false;
    await manager.restart();
    expect(manager.memoryWire).toBeUndefined();
    expect(new Set(frames).size).toBe(3);
    for(const frame of frames) {
      expect(/^J4\/1 [a-f0-9]{64}\n$/.test(frame)).toBe(true);
      expect(publicData.join('').includes(frame.slice(5,-1))).toBe(false);
    }
  } finally { await manager.stop(); rmSync(dataDir,{recursive:true,force:true}); }
});

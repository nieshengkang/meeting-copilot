# 原反例、规模对照和复现方法

2026-12-26 · [原 22 项](../wave-23-27-delivery-review/REVIEW.md) · [原反例](../wave-23-27-delivery-review/PROBES.md) · [复审](REVIEW.md) · [完整门禁](GATES.md)

## 同一组用例放回旧代码

从原交付树 `f2ee67f` 和退修后组合树 `223bb65` 分别导出被测路径，装入完全相同的四份新测试文件，按名称选取不依赖新增内部接口的 170 项。两次均能收集和执行，零加载错误。旧树 130 败、40 通过，修复树 170 通过。只统计这组可直接对跑的断言，不能推定每条新增用例在旧版均失败。

| 业务行为 | 旧树失败 | 修复树失败 |
|---|---:|---:|
| B01 未定状态禁止备用 | 16 | 0 |
| B03 金额档及解释、选择文本条件 | 11 | 0 |
| H01 引用尾注前不得发出问题事实 | 24 | 0 |
| H02 无依据的出处不能进入纪要 | 60 | 0 |
| H03 改动动词不能改变异版冲突 | 14 | 0 |
| H13 同帧报告的合法用量应保留 | 1 | 0 |
| M01 方向矛盾不能挂证明标识 | 4 | 0 |
| 合计 | 130 | 0 |

单独追加的 29 个英文与混排测试使用不同函数名，在全量内计数。保留模板标题、正常任务与合法出处，按四模板各验单窗和分窗。表格中无法隔离的可疑陈述整次拒收。没有将专门构造的反例当作随机样本或线上准确率。

## H10 对照规模

第 i 条发言是产品 i 的新上限，旧文每 40 句为一片，旧文产品总数为发言数的 4 倍。比较结果的每一个 before 必须只包含自己的完整旧句。每次在同一 Node 进程里递增规模，两版分开启动。时长来自 performance.now，峰值来自 process.resourceUsage().maxRSS，包含运行时及前一档水位。

| 变更条数 | 输入字符 | 旧版错配 → 修复后 | 旧值合计字符 | 规则运行 ms | 进程峰值 KiB |
|---:|---:|---:|---:|---:|---:|
| 100 | 8,480 | 100 → 0 | 708,900 → 1,590 | 209 → 113 | 84,848 → 77,888 |
| 200 | 17,180 | 200 → 0 | 2,857,800 → 3,290 | 559 → 131 | 115,276 → 82,220 |
| 400 | 35,880 | 400 → 0 | 11,995,600 → 6,690 | 1,922 → 242 | 140,652 → 85,596 |

另用已安装的无头 Chromium 运行现有 Worker 和评审结果组件。固定 400 条，同一页连续三次，Worker 返回分别用 509、278、220 ms。从已有资料快照发起到首个 article 存在且再经两帧分别为 **695、330、258 ms**。三次均产出 400 条、错配 0，首卡含正确旧值，单独立即取消得到 AbortError。只测合成输入后的组件渲染，未加载应用样式、未计网络与资料读取，未测 Electron 全链路。该时段其他回归也在运行。不能据此承诺耗时或估计生产分位数。

## 复查命令

以下为本次实际脚本。运行前在独立工作副本用以前的合包与本次两份补丁分别还原两棵树，保留两个 Git 树对象。树对象没有引用时可能被 Git 清理，需要时按 [说明](GUIDE.md) 重新生成。把新树放进该副本的工作区以取得最新测试，使用既有依赖，先创建空的 `tools/eval/out/w23-27-repair` 结果目录。不要在有待保留报告的原目录重复写入。全程使用合成文本。

第一段在仓库根用 `backend/.venv/Scripts/python.exe -B -X utf8 -` 读取 UTF-8 标准输入，输出的旧树 XML 预期有失败项。测试筛选中的 `lignment_in_explanation` 是子串匹配。

~~~python
from pathlib import Path
import zipfile, io, os, sys, subprocess as sp, tempfile, json, shutil
from collections import Counter
import xml.etree.ElementTree as ET
root=Path.cwd()
out=root/"tools/eval/out/w23-27-repair"
trees=["f2ee67fae4d75895477ddd979db77e5de05ff76e","223bb653f45bcdb74c1e7ea13266881153c2a98a"]
for tree in trees:
    with tempfile.TemporaryDirectory(prefix="w23-holdout-") as d:
        code=Path(d)
        with zipfile.ZipFile(io.BytesIO(sp.check_output(["git","archive","--format=zip",tree,"backend/app","backend/tests","frontend/src/review"]))) as z:
            z.extractall(code)
        probe=r"""const {buildSync}=require(process.env.ESBUILD_PATH);
const code = buildSync({entryPoints:['frontend/src/review/report.ts'], bundle:true, format:'cjs', platform:'node',write:false}).outputFiles[0].text;
const m={exports:{}};
new Function("module","exports","require",code)(m,m.exports,require);
const {analyze}=m.exports;
for(const n of [100,200,400]){
 const speeches=Array.from({length:n},(_,i)=>({id:'s'+i,meetingId:'B',meetingTitle:'B',startedAt:'2026-01-02T00:00:00Z',startMs:i*1000,speaker:'甲',text:'产品'+i+'单笔退款上限调整为'+(i+200)+'元。'}));
 const baseline=Array.from({length:n/10},(_,c)=>({id:'d'+c,kbId:'k',docId:'doc',version:'V1',filename:'合成.md',heading:'',text:Array.from({length:40},(_,j)=>'产品'+(c*40+j)+'单笔退款上限为'+(c*40+j+100)+'元。').join('')}));
 const start=performance.now();
 const changes=analyze({scope:{current:{id:'B'},topic:''}, speeches, baseline}).review.changes;
 const wrong=changes.filter((c,i)=> c.before!=='产品'+i+'单笔退款上限为'+(i+100)+'元。').length;
 console.log('mismatches',wrong,'maxRSS KiB',process.resourceUsage().maxRSS);
 const len=items=>items.reduce((s,item)=>s+item.length,0);
 console.log(n, Math.round(performance.now()-start),len([...speeches,...baseline].map(x=>x.text)),len(changes.map(x=>x.before||'')),changes[0].before?.slice(0,50),changes[0].before?.slice(-38));
}"""
        env={k:v for k,v in os.environ.items() if not k.startswith(("MC_","OPENAI_","DASHSCOPE_","VOLC_","TENCENT_"))}
        env.update(PYTHONPATH=str(code/"backend"),ESBUILD_PATH=str(root/"frontend/node_modules/esbuild"),PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1")
        print(tree,sp.check_output(['node','-'],cwd=code,input=probe.encode(),env=env).decode(),flush=True)
        tests=["test_wave23_"+s+".py" for s in ("statement_boundaries","grounding_regressions","task_lifecycle","protocol_regressions")]
        for t in tests:
            path=Path("backend/tests")/t
            assert sp.check_output(["git","show",trees[-1]+":"+path.as_posix()]).replace(b'\r\n',b'\n')== (root/path).read_bytes().replace(b'\r\n',b'\n')
            shutil.copy2(root/path,code/path)
        xml=out/(tree[:7]+".xml")
        proc=sp.run([sys.executable,"-m","pytest",*["backend/tests/"+t for t in tests],"--tb=no","-q","-p","no:cacheprovider","--junitxml="+str(xml),"-k","arbitrary_attribution or lignment_in_explanation or direction_is_not or unsupported_sources_in_map or change_verb or unconfirmed_result or rejected_frame_preserves or order_bands"],cwd=code,env=env,capture_output=True)
        if not xml.exists():print(proc.stdout.decode()[-400:]);sys.exit(1)
        result=ET.parse(xml)
        print(proc.returncode,len(result.findall(".//testcase")),len(result.findall(".//error")),Counter(c.get('name').split('[')[0] for c in result.findall('.//testcase') if c.find('failure') is not None),flush=True)
        assert not result.findall('.//error')
        if tree==trees[-1]:assert not proc.returncode
~~~

第二段用 `node -` 从标准输入读取。Playwright 与 Chromium 路径同[门禁](GATES.md)。页面路径完全拦截，仅提供内存脚本，没有监听端口或发送网络请求。

~~~javascript
const {chromium}=require("playwright");
const {buildSync}=require("./frontend/node_modules/esbuild");
const assert=require("node:assert/strict");
const origin='http://127.0.0.1:43467';
function bundle(contents) {
 return buildSync({
  stdin:{contents,loader:"tsx",resolveDir:process.cwd()+"/frontend/src"},
  bundle:true,write:false,platform:"browser",format:"esm",jsx:"automatic",
  loader:{'.svg':'dataurl','.png':'dataurl','.jpg':'dataurl','.css':'empty'},
  define:{'import.meta.env':JSON.stringify({MODE:'review'}),'process.env.NODE_ENV':'"production"'}
 }).outputFiles[0].text;
}
const app=bundle(`
import {createRoot} from "react-dom/client";
import {runAnalysis} from "./review/run";
import {ReviewResults} from "./review/ReviewResults";
const n=400;
const speeches=Array.from({length:n},(_,i)=>({id:'s'+i,meetingId:'B',meetingTitle:'B',startedAt:'2026-01-02T00:00:00Z',startMs:i*1000,speaker:'甲',text:'产品'+i+'单笔退款上限调整为'+(i+200)+'元。'}));
const baseline=Array.from({length:n/10},(_,c)=>({id:'d'+c,chunkId:'d'+c,kbId:'k',docId:'doc',version:'V1',filename:'合成.md',heading:'',text:Array.from({length:40},(_,j)=>'产品'+(c*40+j)+'单笔退款上限为'+(c*40+j+100)+'元。').join('')}));
const snapshot={speeches,baseline,scope:{current:{id:'B',title:'合成'},topic:'',prior:[],documents:[{}]}};
const sources=new Map([...speeches,...baseline].map(x=>[x.id,x]));
const tick=()=>new Promise(r=>requestAnimationFrame(r));
window.bench=async()=>{
 const controller=new AbortController();
 const t0=performance.now();
 const report=await runAnalysis(snapshot,controller.signal);
 const t1=performance.now();
 const root=createRoot(document.body.appendChild(document.createElement('main')));
 root.render(<ReviewResults result={{...report,snapshot,sources}} inspect={()=>{}} copy={async()=>false}/>);
 for(let i=0;i<200 && !document.querySelector("article");i++) await tick();
 await tick(); await tick();
 const t2=performance.now();
 const text=document.querySelector("article").textContent;
 const rows=report.review.changes;
 const wrong=rows.filter((x,i)=>x.before!=='产品'+i+'单笔退款上限为'+(i+100)+'元。').length;
 root.unmount();
 return {count:rows.length,wrong,first:text.includes('产品0单笔退款上限为100元。'),worker:Math.round(t1-t0),visible:Math.round(t2-t0)};
};
window.cancel=async()=>{
 const controller=new AbortController();
 const p=runAnalysis(snapshot,controller.signal);controller.abort();
 try{await p;return false}catch(e){return e.name==='AbortError'}
};
`);
const worker=bundle("import './review/engine.worker'");
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.QA_CHROMIUM});
 try{
  const page=await browser.newPage();const urls=[],errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  await page.context().route("**/*",route=>{
    const u=new URL(route.request().url());
    if(u.origin!==origin) {urls.push(u.origin);return route.abort();}
    if(u.pathname==='/')return route.fulfill({contentType:'text/html',body:'<!DOCTYPE html><body><script type="module" src="/main.js"></script>'});
    if(u.pathname==='/main.js'||u.pathname.endsWith('/engine.worker.ts'))return route.fulfill({contentType:'text/javascript',body:u.pathname==='/main.js'?app:worker});
    return route.abort();
  });
  await page.goto(origin);
  for(let i=0;i<3;i++){
    const r=await page.evaluate(()=>window.bench());console.log(r);
    assert.equal(r.count,400);assert.equal(r.wrong,0);assert(r.first);
  }
  assert(await page.evaluate(()=>window.cancel()));
  assert.deepEqual(errors,[]);assert.deepEqual(urls,[]);
  console.log('Worker cancellation PASS');
 }finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1});
~~~

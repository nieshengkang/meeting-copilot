'use strict';

// One neutral form. It never receives a product page, a judge, a deadline or the other arm.
if (require.main === module) {
  process.exitCode = 1;
  process.stdout.write('{"status":"REJECTED","code":"DENIED"}\n');
  return;
}
const response = require('./response.js');
const check = ok => { if (!ok) throw new Error('DENIED'); };
const keys = (obj, names) => check(obj && Object.getPrototypeOf(obj) === Object.prototype &&
  Object.keys(obj).sort().join(' ') === names.split(' ').sort().join(' '));
const formats = {
  question:['object issue evidence','pending ordinary possible answered not_question'],
  clause:['object condition document evidence','positive negative'],
  case:['precondition operation expected evidence','testable incomplete'],
  decision:['object value evidence','current withdrawn superseded conflict uncertain'],
};
const reasons = 'none object action scope condition unit version timepoint lifecycle purpose';

function neutral(data) {
  keys(data,'prompt field_spec sources');
  check(typeof data.prompt === 'string' && data.prompt.trim());
  const form = data.field_spec;
  keys(form,'kind fields statuses reasons');
  check(Object.hasOwn(formats, form.kind));
  const [fields,statuses] = formats[form.kind];
  for (const [key,expected] of Object.entries({fields,statuses,
    reasons:form.kind === 'clause' ? reasons : 'none'})) {
    check(JSON.stringify(form[key]) === JSON.stringify(expected.split(' ')));
  }
  const aliases = new Set();
  check(Array.isArray(data.sources) && data.sources.length && data.sources.length <= 10000);
  for (const item of data.sources) {
    keys(item,'source version label text');
    check(typeof item.source === 'string' && /^[0-9a-f]{32}$/.test(item.source) &&
      !aliases.has(item.source) && [null,'document'].includes(item.version));
    aliases.add(item.source);
    check([item.label,item.text].every(x=>typeof x === 'string' && x.trim()));
  }
}

const html = `<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>核查任务</title><style>
body{font:17px/1.6 "Microsoft YaHei",sans-serif;margin:0;color:#152d45;background:#f7f9fb}
main{max-width:1160px;margin:36px auto;padding:24px 40px;background:white}
h1{font-size:24px}label,button{display:inline-block;margin:8px 16px 8px 0}
button,select,textarea{font:inherit;color:inherit;border:1px solid #65819a;border-radius:5px;padding:6px 12px}
select{margin-left:8px;max-width:900px}textarea{display:block;width:96%;height:190px}
button{background:#f5f9ff;cursor:pointer}.primary{background:#155194;color:white}
li{overflow-wrap:anywhere}#status{margin:12px 40px;font-weight:bold}
</style><main><h1 id="prompt"></h1>
<p id="hint" hidden>请在另一窗口自行生成并查证，再选择原文填入每个答项。</p>
<div id="picker" hidden><label>来源<select id="source"></select></label>
<textarea aria-label="原文" id="passage" readonly></textarea>
<label>答项<select id="field"></select></label><button id="add">加入选段</button>
<ul id="spans"></ul></div><section id="response"></section></main>
<p role="status" id="status"></p></html>`;

function mount({prompt,sources}) {
  const el = id=>document.getElementById(id);
  for (const name of ['paste','copy','cut','dragstart','drop','contextmenu']) {
    window.addEventListener(name, event=>event.preventDefault(), {capture:true});
  }
  Object.defineProperty(navigator,'clipboard',{value:undefined});
  Object.defineProperty(window,'open',{value:()=>null});
  el('prompt').textContent = prompt;
  const source = el('source');
  sources.forEach((item,i)=>source.append(new Option(item.label, String(i))));
  source.onchange = ()=>{ el('passage').value = sources[source.selectedIndex].text; };
  source.onchange();
}

async function open(view, data, send) {
  neutral(data);
  const {page,current,context,lost} = view;
  check(page.url()==='about:blank' && await current());
  const deny = event=>{ lost(); void event.abort().catch(()=>{}); };
  await context.route('**/*',deny);
  await context.routeWebSocket('**/*',socket=>{ lost(); void socket.close().catch(()=>{}); });
  page.on('framenavigated',lost);
  page.on('pageerror',lost);
  await page.setContent(html);
  let pending = false, ended = false;
  await page.exposeBinding('sendAttempt',async (source, answer)=>{
    try {
      check(!pending && !ended && source.page===page && source.frame===page.mainFrame());
      pending = true;
      check(await current());
      const result = await send(answer);
      check(result==='locked' || (result==='continue' && await current()));
      ended = result==='locked';
      pending = false;
      return result;
    } catch {
      ended = true;
      lost();
      throw new Error('DENIED');
    }
  });
  check(await current());
  await page.evaluate(mount,{prompt:data.prompt,sources:data.sources});
  await page.evaluate(response,{form:data.field_spec,sources:data.sources});
  check(await current('ready'));
}

module.exports = {open,neutral};

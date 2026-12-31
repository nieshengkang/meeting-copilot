// Run from the repair checkout root, with the installed Electron binary and synthetic fixtures only.
const fs=require("node:fs"),os=require("node:os"),path=require("node:path"),cp=require("node:child_process");
const es=require(path.resolve("frontend/node_modules/esbuild"));
const exe=path.resolve("frontend/node_modules/electron/dist/electron.exe");
const root=path.resolve("frontend");
const out=fs.mkdtempSync(path.join(os.tmpdir(),"mc-w31-local-"));
console.log("isolated",out);
const entry=s=>path.join(root,"electron",s);
const common={bundle:true,platform:"node",target:"node20",format:"cjs",external:["electron"],treeShaking:true,minifySyntax:true};
for(const mode of ["w31","combined"]){
 const combined=mode==="combined";
 es.buildSync({...common,entryPoints:[entry("preload.ts")],outfile:path.join(out,mode+".js"),
  define:{J4_BUILD_ENABLED:"false",W28_WATCH_RELAY_BUILD:String(combined),W31_LOCAL_FILES_BUILD:"true"},
  inject:[...(combined?[entry("w28WatchBridge.ts")]:[]),entry("w31MaterialBridge.ts")]});
}
es.buildSync({...common,entryPoints:[entry("agentMaterial.ts")],outfile:path.join(out,"agentMaterial.js")});
const host=fs.readFileSync(entry("main.ts"),"utf8").match(/function revokeMainWindowMaterials\(\): void \{[\s\S]*?\r?\n\}/)[0];
const main=String.raw`
const {app,BrowserWindow,ipcMain,session}=require("electron");
const path=require("node:path");
const fs=require("node:fs");
const agentMaterialDesktop=require("./agentMaterial.js");
const ch=agentMaterialDesktop.MATERIAL_IPC_CHANNELS;
let mainWindow,hostRevocations=0,rendererRevocations=0;
const agentMaterialHost={revokeAll(){hostRevocations++}};
HOST_IMPLEMENTATION
app.disableHardwareAcceleration();
app.commandLine.appendSwitch("disable-background-networking");
app.commandLine.appendSwitch("disable-component-update");
for (const key of ["userData","sessionData","logs","crashDumps"]) {
  const dir=path.join(__dirname,key); fs.mkdirSync(dir,{recursive:true});app.setPath(key,dir);
}
app.on("window-all-closed",()=>{});
const meta={displayName:"orderClose.ts",ext:".ts",lineCount:24,sizeBytes:512};
const materialRef="ref_order_close_ts_01",grantId="g1";
ipcMain.handle(ch.PICK,()=>({ok:true,pickToken:"t1",expiresInMs:60000,files:[{...meta,previewId:"prev"}],rejected:[]}));
ipcMain.handle(ch.AUTHORIZE,(_e,{scopeSnapshot})=>({ok:true,grantId,scopeSnapshot,files:[{...meta,materialRef,contentSha256:"f".repeat(64)}],rejected:[]}));
ipcMain.handle(ch.MATCH,()=>({ok:true,grantId,files:[{materialRef,displayName:meta.displayName,matches:[{category:"timeout_constant",lineNumber:14,startLine:14,endLine:14,snippet:"export const SECKILL_ORDER_TIMEOUT_MINUTES = 15;",inCommentOrString:false}]}]}));
ipcMain.handle(ch.REVOKE,()=>{rendererRevocations++;return {ok:true}});
const waitFor=async value=>{
  for(let i=0;i<230;i++) {
    const current=await mainWindow.webContents.executeJavaScript("document.body.dataset.test||''");
    if(current.startsWith("error:"))throw Error(current);
    if(current===value)return;
    await new Promise(resolve=>setTimeout(resolve,35));
  }
  throw Error("timeout on "+value);
};
app.whenReady().then(async()=>{
  const results=[];
  for(const mode of ["w31","combined"]){
    const isolated=session.fromPartition("temp-"+mode,{cache:false});
    isolated.webRequest.onBeforeRequest((details,cb)=>cb({cancel:!details.url.startsWith("file:")}));
    mainWindow=new BrowserWindow({show:false,skipTaskbar:true,focusable:false,paintWhenInitiallyHidden:false,webPreferences:{nodeIntegration:false,sandbox:true,contextIsolation:true,backgroundThrottling:false,session:isolated,preload:path.join(__dirname,mode+".js")}});
    mainWindow.webContents.on("preload-error",(_e,_path,error)=>console.error("preload error",error.message));
    mainWindow.webContents.on("console-message",(_e,level,line)=>{if(level>1)console.error("renderer",line.slice(0,140))});
    await mainWindow.loadFile(path.join(__dirname,"index.html"));
    await waitFor("before");
    const before=rendererRevocations;
    if(mainWindow.isVisible()||mainWindow.isFocused())throw Error("visibility");
    revokeMainWindowMaterials();
    await waitFor("after");
    if(rendererRevocations<=before)throw Error("expected renderer to revoke");
    results.push({mode,hidden:!mainWindow.isVisible(),focused:mainWindow.isFocused(),codeVisibleBefore:true,codeClearedAfter:true,filenameCleared:true,lineCleared:true,businessEvidenceRetained:true});
    mainWindow.destroy();
  }
  fs.writeFileSync(path.join(__dirname,"result.json"),JSON.stringify({electron:process.versions.electron,hostRevocations,rendererRevocations,results}));
  app.exit(0);
}).catch(error=>{fs.writeFileSync(path.join(__dirname,"result.json"),JSON.stringify({error:error.message}));app.exit(1)});
`.replace("HOST_IMPLEMENTATION",host);
fs.writeFileSync(path.join(out,"main.cjs"),es.transformSync(main,{loader:"ts",target:"node20"}).code);
const mat=JSON.parse(fs.readFileSync("e2e/fixtures/w29/materials.json","utf8"));
const rows=fs.readFileSync("e2e/fixtures/w29/transcript.jsonl","utf8").trim().split(/\r?\n/).map(l=>JSON.parse(l));
const fixture={kbId:"kb_order_01",oldDoc:mat.documents.v1,newDoc:mat.documents.v4,meetingUtterances:rows,initialSnapshotKey:mat.comparisons.v1_vs_v4.snapshot_sha256};
const contents=String.raw`
import {createRoot} from "react-dom/client";
import {ValidationFlow} from "./src/agent/ValidationFlow.tsx";
const materials=INJECTED_FIXTURE;
let invalidationCount=0;
window.addEventListener("w31-materials-revoked",()=>{invalidationCount++});
const get = name=>document.querySelector('[data-testid="'+name+'"]');
const waitFor = async (name, test) => {
  for(let t=0;t<150;t++) { if(test())return; await new Promise(resolve=>setTimeout(resolve,25)); }
  throw Error("timed out at "+name+" with bridge="+!!window.copilotBridge?.agentMaterial+" invalidation="+invalidationCount);
};
const run = async()=>{
  createRoot(document.getElementById("root")).render(<ValidationFlow initialMaterials={materials} initialStage="materials" agentBuildEnabled auditBuildEnabled lineageBuildEnabled validationBuildEnabled localFilesBuildEnabled />);
  await waitFor("pick",()=>get("w31-material-pick-btn"));
  get("w31-material-pick-btn").click();
  await waitFor("authorize",()=>get("w31-material-authorize-btn"));
  get("w31-material-authorize-btn").click();
  const snippet="SECKILL_ORDER_TIMEOUT_MINUTES";
  const body=()=>document.getElementById("root").textContent;
  await waitFor("matched",()=>get("w31-impact-match-line-0") && body().includes(snippet) && body().includes("orderClose.ts"));
  document.body.dataset.test="before";
  await waitFor("revoke",()=>invalidationCount===1 && get("w31-validation-flow").dataset.materialStatus==="revoked");
  const current=body();
  if(current.includes(snippet)||current.includes("orderClose.ts")||get("w31-impact-match-line-0")||!get("w31-impact-no-code")||!get("w31-impact-col-rule-basis").textContent.includes("15"))throw Error("purge failed");
  document.body.dataset.test="after";
};
run().catch(e=>{ document.body.dataset.test="error:"+e.message; });
`.replace("INJECTED_FIXTURE",JSON.stringify(fixture));
es.buildSync({stdin:{contents,loader:"tsx",resolveDir:root},bundle:true,platform:"browser",format:"iife",target:"chrome126",jsx:"automatic",outfile:path.join(out,"render.js"),define:{"import.meta.env.MODE":'"review"',"process.env.NODE_ENV":'"production"'}});
fs.writeFileSync(path.join(out,"index.html"),'<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'self\'; style-src \'self\' \'unsafe-inline\'; connect-src \'none\'"></head><body><div id="root"></div><script src="./render.js"></script></body></html>');
const env={...process.env,APPDATA:out,LOCALAPPDATA:out,MC_DATA_DIR:out};
delete env.ELECTRON_RUN_AS_NODE;
const r=cp.spawnSync(exe,["--user-data-dir="+path.join(out,"userData"),path.join(out,"main.cjs")],{env,cwd:out,timeout:30000,windowsHide:true,encoding:"utf8"});
console.log("exit",r.status,"error",r.error?.message,"stderr",r.stderr.slice(-900));
if(fs.existsSync(path.join(out,"result.json")))console.log(fs.readFileSync(path.join(out,"result.json"),"utf8"));
process.exitCode=r.status??1;

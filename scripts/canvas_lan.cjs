"use strict";
// Separate static viewer. No proxy to the Python panel, no general file routes.
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const net = require("node:net");
const http = require("node:http");
const zlib = require("node:zlib");

const pagePath = path.join(__dirname, "../docs/diagram/MeetingCopilot_AI研发文件全景.html");

function addressPolicy(address, interfaces = os.networkInterfaces()) {
  if (!net.isIPv4(address)) throw new Error("IPv4 required");
  const [a, b] = address.split(".").map(Number);
  if (!(a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168)))
    throw new Error("Only an assigned private IPv4 address is supported");
  const nic = Object.values(interfaces).flat().find(n => n && !n.internal && n.address === address);
  if (!nic || !nic.cidr) throw new Error("Selected address is not assigned");
  // Never widen access beyond a /24, even if the attached network is larger.
  const bits = Math.max(24, Number(nic.cidr.split("/")[1]));
  if (!Number.isInteger(bits) || bits > 30) throw new Error("Unsupported subnet");
  const mask = (255 << (32 - bits)) & 255;
  const parts = address.split(".");
  const prefix = parts.slice(0, 3).join(".") + ".";
  const start = Number(parts[3]) & mask;
  return {
    cidr: prefix + start + "/" + bits,
    accepts(ip) {
      if (!net.isIPv4(ip) || !ip.startsWith(prefix)) return false;
      const last = Number(ip.split(".")[3]);
      return last > start && last < start + 255 - mask;
    }
  };
}

function pick(obj, keys) {
  return Object.fromEntries(keys.split(" ").filter(k => Object.hasOwn(obj, k)).map(k => [k, obj[k]]));
}
const evidence = ([name, line]) => [name, line, "仅供定位"];
function publicView(v) {
  const out = pick(v, "phase phaseName phaseTail blocksLabel counts openGates summary statusMeta statusOrder statusAlias ciEdges warnings current head branch time title alias view rev");
  const stats = v.dashboard;
  if (stats?.days?.length === 30 && stats.done?.length === 30) {
    const count = x => Number.isSafeInteger(x) && x >= 0 ? x : null;
    out.dashboard = {
      days: stats.days.map(d => /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : ""),
      done: stats.done.map(count),
      changes: stats.changes && {files:count(stats.changes.files), added:count(stats.changes.added), removed:count(stats.changes.removed)}
    };
  }
  out.state = pick(v.state, "UPDATED_AT");
  if (v.audit) {
    const a = v.audit;
    const version = x => /^V\d+\.\d+\.\d+$/.test(x) ? x : "";
    const publicPaths = new Set(v.files.map(f => f.path));
    const delta = a.ledgerDelta;
    out.audit = {
      package: version(a.package), projectVersion: version(a.projectVersion),
      missingFields: a.missingFields.filter(k => ["PROJECT","CURRENT_PHASE","CURRENT_STATUS","NEXT_PHASE","UPDATED_AT"].includes(k)),
      orphanCards: a.orphanCards.filter(p => publicPaths.has(p)),
      ledgerDelta: delta && Object.fromEntries(["added","edited","removed"].map(key =>
        [key,delta[key].filter(id => /^M\d+-[A-Z0-9-]+-\d+$/.test(id))]))
    };
  }
  // Only public position and handoff codes. Never send handbook or work state text.
  out.waveAttention = ["intake","auto","review","scope","product","technical","final","human","start","closed"]
    .includes(v.waveAttention) ? v.waveAttention : "unknown";
  const {wave, step, basis} = v.waveProgress || {};
  out.waveProgress = {
    wave: Number.isFinite(wave) && wave > 0 ? wave : null,
    step: Number.isInteger(step) && step >= 1 && step <= 14 ? step : null,
    basis: ["phase", "closed", "ledger", "review", "ready", "approved"].includes(basis) ? basis : "unknown"
  };
  out.status = v.summary;
  out.candidates = [];
  out.blocks = v.blocks.map(([file, line, value]) => [file, line, value.split(" · OPEN")[0]]);
  out.config = pick(v.config, "project stages stageDescriptions features quickSources nonGoals milestones phaseFilters nextStepsConfig");
  out.config.project = pick(v.config.project, "name tagline scenario positioningNote");
  out.tasks = v.tasks.map(t => ({
    ...pick(t, "id t owner deps requires status label wave priority"),
    notExecuted: t.notExecuted === true, reportMissing: t.reportMissing === true,
    ev: t.ev.map(evidence), d: [t.label]
  }));
  // No source excerpts, arbitrary file descriptions, raw ledger notes or full work state.
  out.files = v.files.map(f => ({
    ...pick(f, "path i k size local modified"), t: path.posix.basename(f.path),
    d: f.k, ev: evidence(f.ev)
  }));
  out.links = v.links.map(([a,b,label,ev]) => [a,b,label,evidence(ev)]);
  out.st = v.st.map(s => ({...pick(s,"t d why g s phaseState ids"), ev:s.ev.map(evidence)}));
  out.gates = v.gates.map(g => ({...pick(g,"id t desc open"), ev:g.ev.map(evidence)}));
  out.ci = v.ci.map(c => ({...pick(c,"t d on"), ev:c.ev.map(evidence)}));
  out.evidenceMeta = Object.fromEntries(Object.entries(v.evidenceMeta).map(([k,x]) =>
    [k, pick(x,"missing fingerprintChanged")]));
  out.history = Object.fromEntries(Object.entries(v.history).map(([date, commits]) =>
    [date, commits.map(([sha,,full,clock,merge,pr]) => [sha, pr ? "PR #" + pr : "提交 " + sha, full, clock, merge, pr])]));
  out.archivesByDay = v.archivesByDay;
  if (v.remote) {
    out.remote = pick(v.remote, "generated ahead behind");
    for (const b of ["develop","main"]) {
      out.remote[b] = {...pick(v.remote[b], "sha phase updated tag done superseded total ci pr run"), recent:[]};
      if (["published","prerelease"].includes(v.remote[b].release)) out.remote[b].release = v.remote[b].release;
    }
  }
  // Only identifiers, public inventory paths and controlled labels. No report or decision text.
  if (v.studio) {
    const s = v.studio;
    const known = new Set(out.files.map(f => f.path));
    const keepPaths = ps => (ps || []).filter(p => known.has(p));
    const categories = new Set(["单测","集成","E2E","模拟","真机","实云","未执行"]);
    const validDate = d => /^\d{4}-\d{2}-\d{2}$/.test(d);
    out.studio = {
      tests: keepPaths(s.tests),
      related: Object.fromEntries(out.config.features.map(f => [f.id,keepPaths(s.related?.[f.id])])),
      reports: Object.fromEntries(Object.entries(s.reports || {}).filter(([p]) => known.has(p))
        .map(([p,tags]) => [p,tags.filter(t => categories.has(t))])),
      decisions: (s.decisions || []).filter(x => /^(?:OD-\d+|[QD]\d+)$/.test(x.id)).map(x => ({
        id:x.id, date:validDate(x.date)?x.date:"",
        line:Number.isInteger(x.line)?x.line:0, refs:keepPaths(x.refs),
        status:["OPEN","PARTIAL","CLOSED","RESOLVED","DEFERRED"].includes(x.status)?x.status:"UNKNOWN"
      })),
      versions: s.versions && s.versions.filter(([tag,d,sha]) => /^v?\d+\.\d+\.\d+$/.test(tag)
        && validDate(d) && /^[a-f0-9]{7,12}$/.test(sha)).map(([tag,d,sha]) => [tag,d,sha])
    };
  }
  return out;
}

function project(html) {
  const open = '<script type="application/json" id="data">';
  const start = html.indexOf(open), end = html.indexOf("</script>", start);
  if (start < 0 || end < 0 || !html.includes("const lanReadOnly = bundle.lanReadOnly"))
    throw new Error("Waiting for compatible dashboard");
  const original = JSON.parse(html.slice(start + open.length, end));
  const data = publicView(original);
  data.lanReadOnly = true;
  data.views = {};
  for (const b of ["workspace","develop","main"]) if (original.views?.[b]) data.views[b] = publicView(original.views[b]);
  const shell = html.slice(end).replace(/\/\* LOCAL_CONTROL_BEGIN \*\/[\s\S]*?\/\* LOCAL_CONTROL_END \*\//g, "");
  const payload = JSON.stringify(data, (key, val) => typeof val !== "string" ? val : val
    .replace(/\b[a-z]:[\\/][^\s，。；]*/ig, "[本机路径]")
    .replace(/\b(?:sk-|gh[pousr]_|github_pat_|AKID)[a-zA-Z0-9_-]{10,}/gi, "[已隐藏]")
    .replace(/\b(?:bearer\s+|(?:password|api[_-]?key|token|secret)\s*[:=]\s*)[^\s,;]+/ig, "[已隐藏]"))
    .replaceAll("<", "\\u003c");
  const page = html.slice(0, start) + open + payload + shell;
  if (!/^[a-f0-9]{16,64}$/.test(data.rev) || /mc-canvas-token|X-MC-Canvas-Token|\/api\/(?:status|start|stop|sync-once)/i.test(page))
    throw new Error("Unexpected panel content");
  return {page, rev: data.rev};
}

function serve(ip, port) {
  const policy = addressPolicy(ip);
  const host = ip + ":" + port;
  let cached;
  function current() {
    const stat = fs.lstatSync(pagePath);
    if (!stat.isFile() || stat.size > 32 * 1024 * 1024) throw new Error("Invalid snapshot");
    const key = stat.mtimeMs + "/" + stat.size;
    if (cached?.key !== key) {
      const {page, rev} = project(fs.readFileSync(pagePath, "utf8"));
      cached = {key, page, rev, gzip:zlib.gzipSync(page, {level: 3})};
    }
    return cached;
  }

  const server = http.createServer({headersTimeout:5000, requestTimeout:10000}, (req, res) => {
    res.setHeader("Cache-Control", "no-store");
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("Content-Security-Policy", "default-src 'none'; connect-src 'self'; img-src data: blob:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");
    function reply(code, content, mime="text/plain") {
      res.writeHead(code, {"Content-Type": mime+"; charset=utf-8"});
      res.end(req.method === "HEAD" ? undefined : content);
    }
    if (req.headers.host !== host || !policy.accepts(req.socket.remoteAddress)) return reply(403, "Forbidden");
    if (!["GET","HEAD"].includes(req.method)) return reply(405, "Read only");
    const route = req.url.split("?")[0];
    if (!["/","/index.html","/revision.json"].includes(route)) return reply(404, "Not found");
    try {
      const view = current();
      if (route === "/revision.json") return reply(200, JSON.stringify({rev:view.rev}), "application/json");
      const gzip = /\bgzip\b/.test(req.headers["accept-encoding"] || "");
      if (gzip) res.setHeader("Content-Encoding", "gzip");
      return reply(200, gzip ? view.gzip : view.page, "text/html");
    } catch {
      res.setHeader("Refresh", "5");
      return reply(503, "只读快照暂不可用，稍后自动重试。");
    }
  });
  server.maxConnections = 48;
  server.keepAliveTimeout = 3000;
  server.on("error", e => { console.log("ERROR " + e.code); process.exit(1); });
  server.listen({host:ip, port, exclusive:true}, () => console.log("READY " + policy.cidr));
  // A departed host panel must not leave an unattended passwordless listener.
  process.stdin.on("end", () => process.exit(0));
  process.stdin.resume();
}
module.exports = {addressPolicy, project};
if (require.main === module) serve(process.argv[2], Number(process.argv[3]));

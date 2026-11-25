const { app, safeStorage, session } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const repoRoot = path.resolve(__dirname, '..', '..');
const pythonBin = process.env.MC_PYTHON_BIN || path.join(repoRoot, 'backend', '.venv', 'Scripts', 'python.exe');
const runner = path.join(repoRoot, 'scripts', 'acceptance', 'network_policy_real.py');
const secretsFile =
  process.env.MC_SECRETS_FILE ||
  path.join(process.env.APPDATA || '', 'Meeting Copilot', 'secrets.enc');
const dbPath =
  process.env.MC_DATA_DB ||
  path.join(process.env.APPDATA || '', 'Meeting Copilot', 'data', 'meeting_copilot.db');
const proxyArg = process.argv.find((arg) => arg.startsWith('--acceptance-proxy='));
const outArg = process.argv.find((arg) => arg.startsWith('--acceptance-out='));
const outFile =
  outArg?.slice('--acceptance-out='.length) ||
  process.env.MC_ACCEPTANCE_OUT ||
  path.join(
    repoRoot,
    'planning',
    'progress',
    '2026-11-25',
    'network-policy',
    'real-network-evidence.json',
  );
const userDataDir =
  process.env.MC_ACCEPTANCE_USER_DATA ||
  path.join(process.env.APPDATA || '', 'Meeting Copilot');
const customProxyUrl =
  proxyArg?.slice('--acceptance-proxy='.length) ||
  process.env.MC_ACCEPTANCE_CUSTOM_PROXY ||
  null;

app.setName('Meeting Copilot');
app.setPath('userData', userDataDir);
if (proxyArg) {
  app.commandLine.appendSwitch(
    'proxy-server',
    proxyArg.slice('--acceptance-proxy='.length),
  );
}

function writeResult(payload) {
  fs.mkdirSync(path.dirname(outFile), { recursive: true });
  fs.writeFileSync(outFile, JSON.stringify(payload, null, 2), 'utf8');
}

function parseProxyRules(raw) {
  const text = String(raw || '').trim();
  if (!text) {
    return { state: 'unavailable', proxyUrl: null };
  }
  let sawDirect = false;
  for (const part of text.split(';')) {
    const token = part.trim();
    if (!token) continue;
    const [kindRaw, ...rest] = token.split(/\s+/);
    const kind = kindRaw.toUpperCase();
    if (kind === 'DIRECT') {
      sawDirect = true;
      continue;
    }
    if (kind === 'PROXY' || kind === 'HTTPS' || kind === 'SOCKS' || kind === 'SOCKS5') {
      const scheme =
        kind === 'SOCKS' || kind === 'SOCKS5' ? 'socks5' : kind === 'HTTPS' ? 'https' : 'http';
      try {
        const parsed = new URL(`${scheme}://${rest.join(' ')}`);
        if (parsed.hostname && !parsed.username && !parsed.password) {
          return { state: 'proxy', proxyUrl: `${parsed.protocol}//${parsed.host}`, raw: text };
        }
      } catch {
        // continue
      }
    }
  }
  return { state: sawDirect ? 'direct' : 'unavailable', proxyUrl: null, raw: text };
}

function decryptSecrets() {
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error('safeStorage unavailable');
  }
  const envelope = JSON.parse(fs.readFileSync(secretsFile, 'utf8'));
  if (envelope.algorithm !== 'electron-safeStorage' || typeof envelope.ciphertext !== 'string') {
    throw new Error('unrecognized secrets envelope');
  }
  return JSON.parse(safeStorage.decryptString(Buffer.from(envelope.ciphertext, 'base64')));
}

function runPython(payload, { poisonProxyEnv = false } = {}) {
  const proxyEnv = poisonProxyEnv
    ? {
        HTTP_PROXY: 'http://127.0.0.1:1',
        HTTPS_PROXY: 'http://127.0.0.1:1',
        ALL_PROXY: 'http://127.0.0.1:1',
        http_proxy: 'http://127.0.0.1:1',
        https_proxy: 'http://127.0.0.1:1',
        all_proxy: 'http://127.0.0.1:1',
      }
    : {
        HTTP_PROXY: '',
        HTTPS_PROXY: '',
        ALL_PROXY: '',
        http_proxy: '',
        https_proxy: '',
        all_proxy: '',
      };
  return new Promise((resolve, reject) => {
    const child = spawn(pythonBin, [runner], {
      cwd: path.join(repoRoot, 'backend'),
      env: {
        ...process.env,
        ...proxyEnv,
        PYTHONPATH: '.',
        PYTHONUTF8: '1',
        PYTHONIOENCODING: 'utf-8',
      },
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });
    child.once('error', reject);
    child.once('exit', (code) => {
      if (code !== 0) {
        reject(new Error(`python runner failed: ${stderr.slice(-1000)}`));
        return;
      }
      resolve(stdout);
    });
    child.stdin.write(JSON.stringify(payload));
    child.stdin.end();
  });
}

app.whenReady().then(async () => {
  try {
    const rawProxy = await session.defaultSession.resolveProxy('https://dashscope.aliyuncs.com');
    const systemProxy = parseProxyRules(rawProxy);
    const secrets = decryptSecrets();
    const secretSummary = {
      has_asr: Boolean(secrets.asr?.secret_key),
      llm_key_count: Object.keys(secrets.llm_keys || {}).length,
      has_embedding: Boolean(secrets.embedding_api_key),
      has_proxy_password: Boolean(secrets.proxy_password),
    };
    const output = await runPython({
      db_path: dbPath,
      secrets,
      system_proxy_state: systemProxy.state,
      system_proxy_url: systemProxy.proxyUrl,
      custom_proxy_url: customProxyUrl,
      modes: ['direct', 'auto', 'system', 'custom'],
    });
    const poisonedEnvOutput = await runPython(
      {
        db_path: dbPath,
        secrets,
        system_proxy_state: systemProxy.state,
        system_proxy_url: systemProxy.proxyUrl,
        custom_proxy_url: customProxyUrl,
        modes: ['direct', 'auto'],
      },
      { poisonProxyEnv: true },
    );
    const result = {
      electron_proxy_raw: rawProxy,
      electron_proxy: systemProxy,
      custom_proxy_url: customProxyUrl,
      secret_summary: secretSummary,
      python_result: JSON.parse(output),
      poisoned_env_proxy_result: JSON.parse(poisonedEnvOutput),
    };
    writeResult(result);
    process.stdout.write(JSON.stringify(result, null, 2) + '\n');
    app.exit(0);
  } catch (err) {
    const message = err instanceof Error ? err.stack || err.message : String(err);
    writeResult({ error: message });
    process.stderr.write(`${message}\n`);
    app.exit(1);
  }
});

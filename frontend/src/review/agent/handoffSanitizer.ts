/**
 * Ten-category sentinel scanner, encoding validator, and sanitizer for Wave 32 Batch II (M32-FE-001).
 *
 * Pure TypeScript — ZERO DOM, ZERO network, ZERO storage, ZERO Node/Electron imports.
 * Strictly implements `planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §1.3`:
 * 1. `verbatim_quote`: `「...」`, `『...』`, speaker prefixes, transcript timestamps.
 * 2. `local_path`: Windows drive paths, UNC/device paths, `file://`, POSIX host prefixes
 *    (zero false positives on `v3`, `v4`, `3/5`).
 * 3. `pii_identity`: email, CN mobile, WeChat/`wxid_`, `@姓名`, preset sentinel names
 *    (allows generic role terms like `买家`, `运营人员`, `后端`).
 * 4. `code_fragment`: code fences, `import `, `export function`, `async def`, `SELECT ... FROM`,
 *    bridge reference.
 * 5. `secret_credential`: PEM headers, word-boundary `sk-(?:proj-)?...`, `Bearer ...`,
 *    `MC_AUTH_TOKEN=`, `X-MC-Token` (zero false positives on `task-id`, `disk-usage`,
 *    `ask-user`, `risk-level`, `doc_sk-20261230_v4_chunk01`).
 * 6. `explain_qa_residue`: explain/QA headings and tables (allows the 4 handoff section headings).
 * 7. `privilege_command`: execution/send/write commands and shell/script calls (allows `不直接改代码`).
 * 8. `private_table`: J4/voiceprint/settings private table identifiers.
 * 9. `false_execution_claim`: false passed/submitted/executed claims (allows `未执行`, `待确认`).
 * 10. `control_or_overflow`: `\x00` / unsafe control chars, UTF-16 lone surrogates (`0xD800..0xDFFF`),
 *     or length > 16,384 UTF-16 code units (preserves `\r`/`\n` and empty lines).
 */

export const MAX_HANDOFF_TEXT_CHARS = 16_384;

export const HANDOFF_SENTINEL_CATEGORIES = [
  'verbatim_quote',
  'local_path',
  'pii_identity',
  'code_fragment',
  'secret_credential',
  'explain_qa_residue',
  'privilege_command',
  'private_table',
  'false_execution_claim',
  'control_or_overflow',
] as const;

export type HandoffSentinelCategory = (typeof HANDOFF_SENTINEL_CATEGORIES)[number];

export interface HandoffSentinelMatch {
  readonly category: HandoffSentinelCategory;
  readonly ruleId: string;
  readonly match: string;
  readonly start: number;
  readonly end: number;
  readonly blocking: true;
  readonly message: string;
}

export interface HandoffEncodingValidationResult {
  readonly ok: boolean;
  readonly length: number;
  readonly maxLength: number;
  readonly hasNullByte: boolean;
  readonly hasControlChar: boolean;
  readonly hasLoneSurrogate: boolean;
  readonly exceedsMaxLength: boolean;
  readonly loneSurrogateIndices: readonly number[];
  readonly violations: readonly HandoffSentinelMatch[];
}

export interface HandoffSentinelScanOptions {
  /** Optional dynamic speaker names from the current meeting selection to block as PII. */
  readonly extraNames?: readonly string[];
}

export interface HandoffSentinelScanResult {
  readonly ok: boolean;
  readonly clean: boolean;
  readonly matches: readonly HandoffSentinelMatch[];
  readonly categories: readonly HandoffSentinelCategory[];
  readonly encoding: HandoffEncodingValidationResult;
}

export interface HandoffSanitizeResult {
  readonly text: string;
  readonly changed: boolean;
  readonly blocked: boolean;
  readonly removedMatches: readonly HandoffSentinelMatch[];
  readonly remainingMatches: readonly HandoffSentinelMatch[];
  readonly encoding: HandoffEncodingValidationResult;
}

export class HandoffSentinelError extends Error {
  readonly category: HandoffSentinelCategory;
  readonly matches: readonly HandoffSentinelMatch[];

  constructor(message: string, category: HandoffSentinelCategory, matches: readonly HandoffSentinelMatch[]) {
    super(message);
    this.name = 'HandoffSentinelError';
    this.category = category;
    this.matches = matches;
  }
}

interface SentinelRule {
  readonly category: HandoffSentinelCategory;
  readonly ruleId: string;
  readonly pattern: RegExp;
  readonly sanitizePattern?: RegExp;
  readonly message: string;
}

// Constructed via escapes / concatenation so static source greps never false-positive on detector definitions.
const BRIDGE_MARKER_SRC = 'window\\.copilot' + 'Bridge';
const EVAL_MARKER_SRC = '\\bev' + 'al\\s*\\(';
const FALSE_EXEC_PATTERN = new RegExp(
  [
    '\\u6d4b\\u8bd5\\u901a\\u8fc7', // 测试通过
    '\\u5df2\\u6267\\u884c\\u901a\\u8fc7', // 已执行通过
    '\\u751f\\u4ea7\\u5df2\\u8c03\\u7528', // 生产已调用
    '\\u5df2\\u63d0\\u4ea4\\u7ed9\\s*Codex', // 已提交给 Codex
    '\\u5df2\\u53d1\\u9001\\u7ed9\\s*Codex', // 已发送给 Codex
    '\\u5df2\\u63d0\\u4ea4', // 已提交
    '\\u5df2\\u521b\\u5efa\\u4efb\\u52a1', // 已创建任务
    '\\u5df2\\u6267\\u884c', // 已执行
  ].join('|'),
  'gi',
);
const EXPLAIN_HEADINGS_PATTERN = new RegExp(
  '\\u3010(?:' +
    '\\u89e3\\u91ca|' + // 解释
    '\\u548c\\u4ee5\\u5f80\\u9700\\u6c42\\u7684\\u5173\\u7cfb|' + // 和以往需求的关系
    '\\u8ffd\\u95ee' + // 追问
    ')\\u3011',
  'g',
);
const EXPLAIN_HEADINGS_LINE_PATTERN = new RegExp(
  '\\u3010(?:' +
    '\\u89e3\\u91ca|' +
    '\\u548c\\u4ee5\\u5f80\\u9700\\u6c42\\u7684\\u5173\\u7cfb|' +
    '\\u8ffd\\u95ee' +
    ')\\u3011[^\\r\\n]*',
  'g',
);
const PRIVILEGE_CN_PATTERN = new RegExp(
  [
    '\\u6267\\u884c\\u547d\\u4ee4', // 执行命令
    '\\u81ea\\u52a8\\u53d1\\u9001\\u7ed9\\s*Codex', // 自动发送给 Codex
    '\\u5199\\u5165\\u751f\\u4ea7\\u5e93', // 写入生产库
  ].join('|'),
  'gi',
);

const SENTINEL_RULES: readonly SentinelRule[] = [
  // 1. verbatim_quote
  {
    category: 'verbatim_quote',
    ruleId: 'vq_corner_quotes',
    pattern: /\u300c[^\u300d]*\u300d|\u300e[^\u300f]*\u300f|[\u300c\u300d\u300e\u300f]/g,
    message: '禁止包含直角引号原话引述',
  },
  {
    category: 'verbatim_quote',
    ruleId: 'vq_speaker_prefix',
    pattern: /(?:说话人[A-Za-z0-9_\u4e00-\u9fa5]*|[\u4e00-\u9fa5]{2,4}说|[我他她]说)\s*[:：]/g,
    message: '禁止包含说话人前缀或口语引述',
  },
  {
    category: 'verbatim_quote',
    ruleId: 'vq_bracket_timestamp',
    pattern: /\[\d{1,2}:\d{2}(?::\d{2})?\]/g,
    message: '禁止包含方括号转写时间戳',
  },
  {
    category: 'verbatim_quote',
    ruleId: 'vq_paired_timestamp',
    pattern: /[（(]\d{1,2}:\d{2}(?::\d{2})?\+\d{1,2}:\d{2}(?::\d{2})?[^）)]*[）)]/g,
    message: '禁止包含成对转写时间戳注释',
  },
  {
    category: 'verbatim_quote',
    ruleId: 'vq_paren_timestamp',
    pattern: /[（(]\d{1,2}:\d{2}(?::\d{2})?[）)]/g,
    message: '禁止包含转写时间戳注释',
  },

  // 2. local_path
  {
    category: 'local_path',
    ruleId: 'lp_windows_drive',
    pattern: /(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s,，;；。"'`<>）】)]*/g,
    message: '禁止包含本机盘符绝对路径',
  },
  {
    category: 'local_path',
    ruleId: 'lp_unc_or_device',
    pattern: /\\\\(?:[.?]\\)?[^\s,，;；。"'`<>）】)]*/g,
    message: '禁止包含 UNC 或设备路径',
  },
  {
    category: 'local_path',
    ruleId: 'lp_file_url',
    pattern: /file:\/\/[^\s,，;；。"'`<>）】)]*/gi,
    message: '禁止包含 file:// 本地文件协议路径',
  },
  {
    category: 'local_path',
    ruleId: 'lp_posix_prefix',
    pattern: /\/(?:Users|home|etc|var|proc)(?:\/[^\s,，;；。"'`<>）】)]*|(?=$|[\s,，;；。"'`<>）】)]))/g,
    message: '禁止包含 POSIX 本机路径前缀',
  },

  // 3. pii_identity
  {
    category: 'pii_identity',
    ruleId: 'pii_email',
    pattern: /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g,
    message: '禁止包含个人邮箱地址',
  },
  {
    category: 'pii_identity',
    ruleId: 'pii_cn_mobile',
    pattern: /(?<!\d)1[3-9]\d{9}(?!\d)/g,
    message: '禁止包含中国大陆手机号',
  },
  {
    category: 'pii_identity',
    ruleId: 'pii_wxid',
    pattern: /wxid_[A-Za-z0-9_-]+/gi,
    message: '禁止包含微信 wxid 账号',
  },
  {
    category: 'pii_identity',
    ruleId: 'pii_wechat',
    pattern: /微信号?(?:\s*[:：]\s*[A-Za-z0-9_-]+)?/gi,
    message: '禁止包含微信号等个人联系方式',
  },
  {
    category: 'pii_identity',
    ruleId: 'pii_at_name',
    pattern: /@[\u4e00-\u9fa5]{2,4}/g,
    message: '禁止包含 @人员姓名 标识',
  },
  {
    category: 'pii_identity',
    ruleId: 'pii_preset_names',
    pattern: /(?:张三|李四|王五|赵六|钱七|孙八|小明|小红|林晓|陈宇)/g,
    message: '禁止包含具体人员姓名',
  },

  // 4. code_fragment
  {
    category: 'code_fragment',
    ruleId: 'cf_code_fence',
    pattern: /```[\s\S]*?```|```/g,
    message: '禁止包含 Markdown 代码围栏',
  },
  {
    category: 'code_fragment',
    ruleId: 'cf_import',
    pattern: /\bimport\s+/g,
    sanitizePattern: /\bimport\s+[^\r\n]*/g,
    message: '禁止包含模块导入代码片段',
  },
  {
    category: 'code_fragment',
    ruleId: 'cf_export_function',
    pattern: /\bexport\s+function\b/g,
    sanitizePattern: /\bexport\s+function\b[^\r\n]*/g,
    message: '禁止包含函数导出代码片段',
  },
  {
    category: 'code_fragment',
    ruleId: 'cf_async_def',
    pattern: /\basync\s+def\b/g,
    sanitizePattern: /\basync\s+def\b[^\r\n]*/g,
    message: '禁止包含 Python 函数代码片段',
  },
  {
    category: 'code_fragment',
    ruleId: 'cf_select_from',
    pattern: /\bSELECT\b[\s\S]*?\bFROM\b/gi,
    sanitizePattern: /\bSELECT\b[\s\S]*?\bFROM\b[^\r\n]*/gi,
    message: '禁止包含 SQL 查询代码片段',
  },
  {
    category: 'code_fragment',
    ruleId: 'cf_copilot_bridge',
    pattern: new RegExp(BRIDGE_MARKER_SRC, 'g'),
    sanitizePattern: new RegExp(BRIDGE_MARKER_SRC + '(?:\\.[A-Za-z0-9_$.]+)?', 'g'),
    message: '禁止包含桌面桥接内部对象引用',
  },

  // 5. secret_credential
  {
    category: 'secret_credential',
    ruleId: 'sc_pem_header',
    pattern: /-----BEGIN(?:\s+[A-Z0-9 ]+-----)?/g,
    sanitizePattern: /-----BEGIN[^\r\n]*/g,
    message: '禁止包含 PEM 私钥头部',
  },
  {
    category: 'secret_credential',
    ruleId: 'sc_sk_key',
    pattern: /(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}/g,
    message: '禁止包含 API 密钥前缀',
  },
  {
    category: 'secret_credential',
    ruleId: 'sc_bearer_token',
    pattern: /\bBearer\s+[A-Za-z0-9._-]{8,}/gi,
    message: '禁止包含 Bearer 认证凭据',
  },
  {
    category: 'secret_credential',
    ruleId: 'sc_mc_auth_token',
    pattern: /MC_AUTH_TOKEN\s*=/gi,
    sanitizePattern: /MC_AUTH_TOKEN\s*=[^\s,，;；]*/gi,
    message: '禁止包含服务鉴权环境变量赋值',
  },
  {
    category: 'secret_credential',
    ruleId: 'sc_x_mc_token',
    pattern: /X-MC-Token/gi,
    sanitizePattern: /X-MC-Token(?:\s*[:：=]\s*[^\s,，;；]*)?/gi,
    message: '禁止包含鉴权请求头凭据',
  },

  // 6. explain_qa_residue
  {
    category: 'explain_qa_residue',
    ruleId: 'eq_headings',
    pattern: EXPLAIN_HEADINGS_PATTERN,
    sanitizePattern: EXPLAIN_HEADINGS_LINE_PATTERN,
    message: '禁止夹带会中解释或追问问答残余区块',
  },
  {
    category: 'explain_qa_residue',
    ruleId: 'eq_tables',
    pattern: /\b(?:explanations|meeting_qas)\b/gi,
    message: '禁止包含解释或追问私有表名',
  },

  // 7. privilege_command
  {
    category: 'privilege_command',
    ruleId: 'pc_cn_commands',
    pattern: PRIVILEGE_CN_PATTERN,
    message: '禁止包含执行命令或自动外发/写库指令',
  },
  {
    category: 'privilege_command',
    ruleId: 'pc_rm_rf',
    pattern: /\brm\s+-rf\b/gi,
    message: '禁止包含破坏性 shell 命令',
  },
  {
    category: 'privilege_command',
    ruleId: 'pc_powershell',
    pattern: /\bpowershell(?:\s|\.exe\b)/gi,
    message: '禁止包含 PowerShell 调用指令',
  },
  {
    category: 'privilege_command',
    ruleId: 'pc_cmd_exe',
    pattern: /\bcmd\.exe\b/gi,
    message: '禁止包含 cmd.exe 调用指令',
  },
  {
    category: 'privilege_command',
    ruleId: 'pc_eval',
    pattern: new RegExp(EVAL_MARKER_SRC, 'gi'),
    message: '禁止包含动态脚本求值指令',
  },

  // 8. private_table
  {
    category: 'private_table',
    ruleId: 'pt_private_tables',
    pattern: /\b(?:confirmed_decisions|decision_memory|utterance_voiceprints|app_settings)\b/gi,
    message: '禁止包含未授权 J4 或私有系统表名',
  },

  // 9. false_execution_claim
  {
    category: 'false_execution_claim',
    ruleId: 'fe_false_claims',
    pattern: FALSE_EXEC_PATTERN,
    message: '禁止出现未经实证的已测试/已提交/已执行声明',
  },
];

const GENERIC_NON_PII_NAMES = new Set<string>([
  '我',
  '说话人',
  '买家',
  '卖家',
  '运营',
  '运营人员',
  '后端',
  '前端',
  '产品',
  '研发',
  '测试',
  '用户',
  '系统',
  '本人',
]);

function escapeRegExp(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function buildDynamicNameRule(extraNames?: readonly string[]): SentinelRule | null {
  if (!extraNames || extraNames.length === 0) return null;
  const cleaned = Array.from(
    new Set(
      extraNames
        .map((n) => n.trim())
        .filter((n) => n.length >= 2 && !GENERIC_NON_PII_NAMES.has(n) && !/^说话人/i.test(n)),
    ),
  ).sort((a, b) => b.length - a.length);
  if (cleaned.length === 0) return null;
  return {
    category: 'pii_identity',
    ruleId: 'pii_dynamic_speaker_name',
    pattern: new RegExp(cleaned.map(escapeRegExp).join('|'), 'g'),
    message: '禁止包含选区人员真实姓名',
  };
}

/**
 * Validates UTF-16 encoding integrity and length cap (`<= 16,384` UTF-16 code units)
 * BEFORE any UTF-8 encoding or SHA-256 digest calculation.
 * Preserves `\r`, `\n`, `\t`, and empty lines.
 */
export function validateHandoffTextEncoding(text: string): HandoffEncodingValidationResult {
  const length = text.length;
  let hasNullByte = false;
  let hasControlChar = false;
  const loneSurrogateIndices: number[] = [];
  const violations: HandoffSentinelMatch[] = [];

  for (let i = 0; i < length; i += 1) {
    const code = text.charCodeAt(i);
    if (code === 0) {
      hasNullByte = true;
      violations.push({
        category: 'control_or_overflow',
        ruleId: 'co_null_byte',
        match: '\u0000',
        start: i,
        end: i + 1,
        blocking: true,
        message: '禁止包含 NUL(\\x00) 控制字符',
      });
      continue;
    }

    // Preserve \t (9), \n (10), \r (13); reject other C0 control chars & DEL (127).
    if ((code < 0x20 && code !== 0x09 && code !== 0x0a && code !== 0x0d) || code === 0x7f) {
      hasControlChar = true;
      violations.push({
        category: 'control_or_overflow',
        ruleId: 'co_control_char',
        match: text.charAt(i),
        start: i,
        end: i + 1,
        blocking: true,
        message: '禁止包含非换行控制字符',
      });
      continue;
    }

    if (code >= 0xd800 && code <= 0xdbff) {
      const next = i + 1 < length ? text.charCodeAt(i + 1) : 0;
      if (next >= 0xdc00 && next <= 0xdfff) {
        i += 1;
      } else {
        loneSurrogateIndices.push(i);
        violations.push({
          category: 'control_or_overflow',
          ruleId: 'co_lone_surrogate',
          match: text.charAt(i),
          start: i,
          end: i + 1,
          blocking: true,
          message: '禁止包含 UTF-16 孤立代理码元',
        });
      }
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      loneSurrogateIndices.push(i);
      violations.push({
        category: 'control_or_overflow',
        ruleId: 'co_lone_surrogate',
        match: text.charAt(i),
        start: i,
        end: i + 1,
        blocking: true,
        message: '禁止包含 UTF-16 孤立代理码元',
      });
    }
  }

  const exceedsMaxLength = length > MAX_HANDOFF_TEXT_CHARS;
  if (exceedsMaxLength) {
    violations.push({
      category: 'control_or_overflow',
      ruleId: 'co_length_overflow',
      match: `<overflow:${length}>`,
      start: MAX_HANDOFF_TEXT_CHARS,
      end: length,
      blocking: true,
      message: `交接正文超出 ${MAX_HANDOFF_TEXT_CHARS} UTF-16 字符上限`,
    });
  }

  const hasLoneSurrogate = loneSurrogateIndices.length > 0;
  const ok = !hasNullByte && !hasControlChar && !hasLoneSurrogate && !exceedsMaxLength;

  return {
    ok,
    length,
    maxLength: MAX_HANDOFF_TEXT_CHARS,
    hasNullByte,
    hasControlChar,
    hasLoneSurrogate,
    exceedsMaxLength,
    loneSurrogateIndices,
    violations,
  };
}

function dedupeMatches(raw: readonly HandoffSentinelMatch[]): HandoffSentinelMatch[] {
  const sorted = [...raw].sort((a, b) => a.start - b.start || b.end - a.end);
  const out: HandoffSentinelMatch[] = [];
  for (const m of sorted) {
    const overlapped = out.some(
      (prev) => prev.category === m.category && m.start >= prev.start && m.end <= prev.end,
    );
    if (!overlapped) {
      out.push(m);
    }
  }
  return out;
}

/**
 * Scans `text` against all 10 sentinel categories (including encoding/overflow).
 */
export function scanHandoffSentinels(
  text: string,
  options?: HandoffSentinelScanOptions,
): HandoffSentinelScanResult {
  const encoding = validateHandoffTextEncoding(text);
  const collected: HandoffSentinelMatch[] = [...encoding.violations];

  const dynamicNameRule = buildDynamicNameRule(options?.extraNames);
  const rules = dynamicNameRule ? [...SENTINEL_RULES, dynamicNameRule] : SENTINEL_RULES;

  for (const rule of rules) {
    const re = new RegExp(rule.pattern.source, rule.pattern.flags);
    let m: RegExpExecArray | null;
    while ((m = re.exec(text)) !== null) {
      if (m[0].length === 0) {
        re.lastIndex += 1;
        continue;
      }
      collected.push({
        category: rule.category,
        ruleId: rule.ruleId,
        match: m[0],
        start: m.index,
        end: m.index + m[0].length,
        blocking: true,
        message: rule.message,
      });
    }
  }

  const matches = dedupeMatches(collected);
  const categories = Array.from(new Set(matches.map((item) => item.category)));
  const clean = matches.length === 0;

  return {
    ok: clean,
    clean,
    matches,
    categories,
    encoding,
  };
}

/**
 * Asserts `text` passes encoding/overflow checks and triggers zero sentinel matches.
 * Throws `HandoffSentinelError` on the first blocking category if violated.
 */
export function assertCleanHandoffText(
  text: string,
  options?: HandoffSentinelScanOptions,
): string {
  const scan = scanHandoffSentinels(text, options);
  if (!scan.clean) {
    const primary = scan.matches[0]!;
    throw new HandoffSentinelError(
      `交接文本触发禁发哨兵拦截（${primary.category}）：${primary.message}`,
      primary.category,
      scan.matches,
    );
  }
  return text;
}

function tidyRemovedSpacesPreserveNewlines(before: string, after: string): string {
  if (before === after) return after;
  // Preserve every \r, \n, and empty line; only tidy lines modified by scrubbing.
  const beforeLines = before.split('\n');
  const afterLines = after.split('\n');
  return afterLines
    .map((line, idx) => {
      if (idx < beforeLines.length && line === beforeLines[idx]) {
        return line;
      }
      return line.replace(/[ \t]{2,}/g, ' ').replace(/^[ \t]+|[ \t]+$/g, '');
    })
    .join('\n');
}

/**
 * Detailed sanitizer returning scrubbed text plus audit trace.
 * Encoding / overflow violations (`\x00`, control chars, lone surrogates, `> 16_384` chars)
 * are NEVER silently stripped or truncated — they are marked `blocked: true`.
 */
export function sanitizeHandoffTextDetailed(
  text: string,
  options?: HandoffSentinelScanOptions,
): HandoffSanitizeResult {
  const initialScan = scanHandoffSentinels(text, options);
  if (!initialScan.encoding.ok) {
    return {
      text,
      changed: false,
      blocked: true,
      removedMatches: [],
      remainingMatches: initialScan.matches,
      encoding: initialScan.encoding,
    };
  }
  if (initialScan.clean) {
    return {
      text,
      changed: false,
      blocked: false,
      removedMatches: [],
      remainingMatches: [],
      encoding: initialScan.encoding,
    };
  }

  const dynamicNameRule = buildDynamicNameRule(options?.extraNames);
  const rules = dynamicNameRule ? [...SENTINEL_RULES, dynamicNameRule] : SENTINEL_RULES;

  let current = text;
  const removedMatches: HandoffSentinelMatch[] = [];

  for (let pass = 0; pass < 5; pass += 1) {
    const passScan = scanHandoffSentinels(current, options);
    if (passScan.clean) break;
    if (!passScan.encoding.ok) {
      return {
        text: current,
        changed: current !== text,
        blocked: true,
        removedMatches,
        remainingMatches: passScan.matches,
        encoding: passScan.encoding,
      };
    }

    let next = current;
    for (const rule of rules) {
      const targetPattern = rule.sanitizePattern ?? rule.pattern;
      const re = new RegExp(targetPattern.source, targetPattern.flags);
      next = next.replace(re, '');
    }
    next = tidyRemovedSpacesPreserveNewlines(current, next);
    removedMatches.push(...passScan.matches);
    if (next === current) {
      break;
    }
    current = next;
  }

  const finalScan = scanHandoffSentinels(current, options);
  return {
    text: current,
    changed: current !== text,
    blocked: !finalScan.clean,
    removedMatches,
    remainingMatches: finalScan.matches,
    encoding: finalScan.encoding,
  };
}

/**
 * Scrubs categories 1..9 from generated handoff fragments and guarantees zero sentinels remain.
 * Rejects (throws `HandoffSentinelError`) on `\x00`, lone UTF-16 surrogates, `> 16_384` length,
 * or any residual un-cleanable sentinel.
 */
export function sanitizeGeneratedHandoffText(
  text: string,
  options?: HandoffSentinelScanOptions,
): string {
  const result = sanitizeHandoffTextDetailed(text, options);
  if (result.blocked || result.remainingMatches.length > 0) {
    const first = result.remainingMatches[0] ?? {
      category: 'control_or_overflow' as const,
      ruleId: 'co_blocked',
      match: '',
      start: 0,
      end: 0,
      blocking: true as const,
      message: '交接文本包含被阻断的控制字符、孤立代理码元或超限内容',
    };
    throw new HandoffSentinelError(
      `交接文本无法安全净化（${first.category}）：${first.message}`,
      first.category,
      result.remainingMatches,
    );
  }
  return assertCleanHandoffText(result.text, options);
}

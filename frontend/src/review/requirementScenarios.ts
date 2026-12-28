import type { AcceptanceDraft, Finding } from './model';
import type { Limit, Statement } from './requirementEvidence';

interface Scenario {
  kind: AcceptanceDraft['kind'];
  given: string;
  when: string;
  then: string;
}

interface Check {
  name: string;
  trigger: RegExp;
  addressed: RegExp;
  question: string;
  risk: string;
  impact: string;
  scenario: Scenario;
}

// Each check is a question for review. No code inventory or deployment state is available here.
const checks: Check[] = [
  {
    name: '权限与可见范围',
    trigger: /权限|角色|管理员|访客|普通用户|会员|客服|授权|导出|可见|共享|批量删除/,
    addressed: /权限不足|无权|越权|未授权|禁止访问|拒绝访问|不可见|无权限/,
    question: '哪些人能操作哪些对象？无权限或权限刚被收回时，应如何提示和处理？',
    risk: '若仅隐藏操作入口，直接提交请求仍可能越权。',
    impact: '核对入口可见性和执行时的身份、对象归属校验。已有会话在权限变更后何时生效？',
    scenario: {
      kind: 'negative', given: '准备获权与未获权的两个账号，使用同一份测试数据。',
      when: '分别从界面发起相同操作，再在操作前撤销已授予的权限。',
      then: '对照可见内容、操作结果和数据变化。核对拒绝时是否泄露内容，拒绝提示待确认。',
    },
  },
  {
    name: '幂等与重复执行',
    trigger: /重复提交|重复扣款|幂等|扣款|付款|发放|入账|下单|转账|发起提现|申请提现|提交退款|申请退款|执行退款|自动退款|退款申请|发券|发起支付|创建订单|回调|重试/,
    addressed: /幂等|去重|不重复|不得重复|避免重复|防止重复|防重|只执行一次|只扣一次|仅.{0,5}一次/,
    question: '怎样识别同一次业务操作？重复提交、重试或回调到达时，沿用哪次结果？',
    risk: '连续提交或回调重放可能让同一笔业务生效多次。',
    impact: '核对重复请求的识别字段、有效期和并发写入顺序。检查重试能否复用已有结果。',
    scenario: {
      kind: 'exception', given: '保留同一笔测试业务的标识，记录执行前的数据。',
      when: '并发提交两次，再在首次返回后用相同标识重试。',
      then: '比对返回结果、有效记录数和累计变化，核对是否重复生效。去重范围以确认的规则为准。',
    },
  },
  {
    name: '字段与接口兼容',
    trigger: /字段|必填|选填|返回值|参数|接口|格式|枚举/,
    addressed: /向后兼容|兼容旧|旧版.{0,12}(支持|兼容|保留)|缺省值|为空时|不传时/,
    question: '未传、空值和旧格式输入是否允许？已有调用何时切换，新旧格式能否并存？',
    risk: '若直接收紧校验，已有调用或尚未补齐字段的记录可能失败。',
    impact: '核对输入类型、必填校验和返回格式。检查已有调用及历史数据能否读取新值。',
    scenario: {
      kind: 'negative', given: '准备一份符合候选格式的输入并保存现有格式样本。',
      when: '分别省略该字段、传空值、传旧格式，再执行一次符合新格式的操作。',
      then: '逐次对照返回值和实际保存的内容，缺省处理与旧格式兼容方式待确认。',
    },
  },
  {
    name: '异常恢复',
    trigger: /失败|超时|重试|异常|断网|回调|支付|扣款|导入|同步|异步|第三方|外部接口/,
    addressed: /(失败|超时|异常|断网).{0,18}(回滚|撤销|重试|补偿|提示|保留|取消|不再|转人工|恢复|释放)/,
    question: '超时后如何判断操作是否已经生效？由谁重试、何时停止，失败记录如何恢复？',
    risk: '若请求已生效但响应丢失，界面结果和实际记录可能不一致。',
    impact: '检查超时判定、失败状态和恢复入口。核对迟到响应与重试结果的处理顺序。',
    scenario: {
      kind: 'exception', given: '用可控制响应的测试环境记录初始状态。',
      when: '分别模拟执行前失败、执行后响应超时，恢复连接并刷新。',
      then: '逐次核对提示、实际生效次数与恢复后的状态。重试次数、补偿方式待核对。',
    },
  },
  {
    name: '状态流转',
    trigger: /状态|已支付|未支付|待审核|审批|审核|已发货|未发货|撤回|撤销|取消订单|驳回|已完成|已关闭/,
    addressed: /不可撤|不得撤|不可逆|终态|状态不符|非法状态|不允许.{0,8}再次|其他状态|其余状态/,
    question: '允许从哪些状态进入下一步？已结束、已撤销或处理中的对象还能再次操作吗？',
    risk: '过期页面提交或并发操作可能覆盖较新的状态。',
    impact: '核对写入前的状态校验、并发更新与终态保护，检查历史记录如何展示。',
    scenario: {
      kind: 'negative', given: '让两个会话打开同一条符合条件的测试记录。',
      when: '先在一个会话改变状态，再从未刷新的会话执行原操作。',
      then: '核对最新状态、提示和操作记录。确认旧状态下的操作应被拒绝还是重新校验。',
    },
  },
  {
    name: '敏感数据',
    trigger: /手机号|身份证|银行卡|个人信息|隐私|敏感|邮箱|住址|脱敏|明文/,
    addressed: /不展示|禁止明文|脱敏.{0,12}(仅|保留|位|规则)|打码|掩码|禁止导出/,
    question: '哪些字段可见，哪些需要遮蔽？查看、导出和日志是否适用同一范围？',
    risk: '若展示与导出范围不一致，敏感值可能从其他入口暴露。',
    impact: '逐项检查展示、传输、导出及日志中可出现的字段和遮蔽规则。',
    scenario: {
      kind: 'negative', given: '只使用带可识别标记的虚构敏感数据，准备不同权限账号。',
      when: '按账号查看相同对象，并检查可用的导出结果与记录。',
      then: '按字段比对是否出现明文标记，遮蔽位数和授权范围待核对。',
    },
  },
  {
    name: '历史兼容',
    trigger: /移除|下线|废弃|不再支持|去掉|删除.{0,12}(字段|入口|规则|功能)|改名|重命名|旧版|存量|历史数据/,
    addressed: /(历史|旧版|存量|在途).{0,12}(保留|兼容|迁移|沿用|不变|失效|继续)/,
    question: '变更前已建立的记录、未完成流程和旧入口如何处理？从什么时间起适用？',
    risk: '旧记录或在途操作可能在切换后无法继续处理。',
    impact: '核对旧值读取、新写入校验和生效时间，列出需要兼容的既有调用和回退路径。',
    scenario: {
      kind: 'exception', given: '在变更前建立一条已完成记录和一条进行中的记录。',
      when: '按候选规则切换后重新打开历史记录、继续未完成操作，再新建一条记录。',
      then: '分别核对新旧数据的可读性和处理结果，存量适用范围待确认。',
    },
  },
];

function boundary(limit: Limit): Scenario {
  const { label, operator } = limit;
  const relation = {
    '≤': '低于和等于时符合该上限，高于时越界。',
    '≥': '低于时未达下限，等于和高于时符合该下限。',
    '<': '仅低于时满足“小于”条件，等于也不满足。',
    '>': '仅高于时满足“大于”条件，等于也不满足。',
    '': '是否包含临界值待确认，分别记录三次结果。',
  }[operator];
  return {
    kind: 'boundary',
    given: '固定其他条件，先确认计量单位和允许的最小步长。',
    when: `分别用略低于 ${label}、恰好 ${label}、略高于 ${label} 的测试值执行一次。`,
    then: `${relation}只核对此条件是否命中，其他分支的处理结果另行核对。`,
  };
}

function primary(s: Statement): Scenario {
  if (s.intent === '删除') {
    return {
      kind: 'positive', given: '保留变更前可复现的测试数据与操作步骤。',
      when: '在候选版本复走原路径，检查入口和原操作的执行结果。',
      then: `按“${s.text}”核对拟移除范围，记录仍可用的入口与受影响的其他操作。`,
    };
  }
  const denied = s.polarity === 'deny';
  return {
    kind: denied ? 'negative' : 'positive',
    given: `准备满足原句适用条件的测试数据，记录操作前状态。`,
    when: `按“${s.text}”的场景执行一次，记录返回内容并重新查看结果。`,
    then: denied
      ? '核对原句禁止的操作或结果是否被阻止，比对操作前后的数据和提示。'
      : '逐项对照原句检查可见结果和数据变化，未定义的结果标为待确认。',
  };
}

// Only promote a fully quoted actor, operation, concrete input and observable
// outcome. A mathematical threshold alone says nothing about the product UI.
export function observable(text: string) {
  const match = /^(?:决定|确定|确认|已决定)(会员|非会员|新客|老客|管理员|访客|普通用户|客服)(提交|申请|输入|转入|转出|上传|下载)(\d+(?:\.\d+)?(?:元|份|条|笔|次|张)(?:退款|订单|文件|申请|数据|记录)?)(?:时|后)[，,]?(显示|提示|返回|弹出)(超限|成功|失败|余额不足|超出上限|无权限|提交成功|申请成功|格式错误|操作成功|操作失败)[。!！;；]?$/.exec(text);
  if (!match) return;
  return { given: match[1], when: match[2] + match[3], then: match[4] + match[5] };
}

export function scenarios(s: Statement, disputed: boolean, current = false) {
  const gaps: Finding[] = [];
  const risks: Finding[] = [];
  const impacts: Finding[] = [];
  const cases: AcceptanceDraft[] = [];
  const subject = s.text.length > 30 ? `${s.text.slice(0, 29)}…` : s.text.replace(/[。；;]$/, '');
  const add = (list: Finding[], name: string, detail: string, level: Finding['level'] = 'review') => {
    list.push({ title: `${name} · ${subject}`, detail, level, sourceIds: s.ids });
  };
  const draft = (name: string, scenario: Scenario) => {
    const pending = disputed || s.tentative;
    cases.push({
      ...scenario, title: `${name} · ${subject}`, sourceIds: s.ids,
      testable: false,
      missing: pending ? ['生效依据', '可观察预期'] : [
        ...(!s.scope ? ['明确前提'] : []), ...(!s.limits.length ? ['操作输入'] : []), '可观察预期',
      ],
      then: pending
        ? '预期待确认。先核实规则是否生效及适用范围，' +
          (scenario.kind === 'boundary' ? '再确认上限、下限和等值处理。' : '再填写此次操作应产生的结果。')
        : scenario.then,
    });
  };
  const example = !disputed && !s.tentative && current && s.ids.length ? observable(s.text) : undefined;
  if (example) {
    cases.push({...example, title:'按原话核对 · ' + subject, kind:'positive', sourceIds:s.ids, testable:true});
  } else draft(s.polarity === 'deny' ? '限制条件' : '主流程', primary(s));
  if (s.tentative) {
    add(gaps, '适用范围待确认', '先核对这句话是否属于提问、暂缓、否决或撤回，再确认适用对象和生效时间。');
  }
  const conditional = /如果|当.{1,18}时|仅限|只有|仅允许|仅.{0,8}可|只能|才可|除非|满足.{0,12}(后|才)|超过|不足|达到|低于|大于|小于|[<>≤≥]/.test(s.text);
  if (conditional) {
    const hasElse = /否则|不满足|未达到|其余|其他情况|反之|不符合|以外|超出后|超过后/.test(s.text);
    if (!hasElse) add(gaps, '补齐反向分支', '不满足条件的对象应走哪条路径？请补充提示、状态以及是否允许重新操作。');
    draft('反向分支', {
      kind: 'negative', given: `根据“${s.text}”确定适用条件。准备一条满足条件的记录，复制后只改变其中一个条件。`,
      when: '分别对两条记录执行同一操作，逐个替换限制条件重复验证。',
      then: hasElse ? `对照“${s.text}”检查两个分支的实际结果。` : '比较两条记录的处理路径。未满足条件时的预期待确认。',
    });
  }
  if (s.limits.length) {
    const limits = [...new Map(s.limits.map((l) => [l.key, l])).values()];
    const labels = limits.map((l) => l.label).join('、');
    for (const l of limits) draft(`边界 ${l.label}`, boundary(l));
    if (limits.some((l) => !l.operator)) add(gaps, '界值是否包含', `核对 ${labels} 的等值处理、计量精度或起止时刻。`);
    const detail = limits.some((l) => l.dimension === '时长')
      ? '核对起算事件、计时单位、时区和截止瞬间，确认是否区分工作日与自然日。'
      : '核对输入校验与实际计算使用的单位、精度和比较符，检查舍入发生在比较之前还是之后。';
    add(impacts, '阈值与单位', `针对 ${labels}，${detail}`);
    add(risks, '临界值偏差', `若不同入口对 ${labels} 的单位或等值处理不同，同一对象可能得到不同结果。`);
  } else if (/上限|最多|下限|最少|阈值|时限|适量|尽快|及时|大量|少量|一定时间|高峰期|实时|快速/.test(s.text) && s.intent !== '删除') {
    add(gaps, '缺少可验收的尺度', '原句未识别到带单位的阈值。请核对具体数值、计量单位和适用周期。');
  }
  for (const check of checks) {
    if (!check.trigger.test(s.text)) continue;
    if (!check.addressed.test(s.text)) {
      add(gaps, check.name, check.question);
      add(risks, check.name, check.risk, 'attention');
    }
    add(impacts, check.name, check.impact);
    draft(check.name, check.scenario);
  }
  if (!impacts.length && s.intent && s.intent !== '待核对') {
    add(impacts, '变更涉及的入口', '列出能触发这条规则的现有操作，逐项核对展示条件、执行校验与结果提示是否需要同步调整。', 'info');
  }
  return { gaps, risks, impacts, cases };
}

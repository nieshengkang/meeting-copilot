# CCR-036 附件　六维条款拆分与受限规则 DSL 规范

**T36-4 / T36-5 推荐方案 · 仅送审 · NOT_EXECUTED**

本附件定义 Wave 29 前端纯函数 / Web Worker 侧（`frontend/src/review/agent/{clauses,compare,evaluate,scenarios}.ts`）的确定性判定语义，**零 `eval`、零 `new Function`、零文档脚本执行、零网络与模型调用**。

## 1. 六维条款模型（`clauses.ts` / `compare.ts`）

每条可核查业务断言按封闭六维结构拆解：

| 维度 | 键名 | 说明与示例 |
|---|---|---|
| 适用对象 | `subject` | 订单类别/主体，如 `seckill`、`normal`、`stock`；缺失记为 `null`（触发 `missing_scope_subject`） |
| 业务动作 | `action` | 动作枚举，如 `close_order`、`release_inventory`、`check_payment`、`keep_order` |
| 触发条件 | `condition` | 支付态/前置条件，如 `unpaid_confirmed`、`paid`、`payment_unknown` |
| 度量阈值 | `metric` | 结构化 `{ value: number, unit: "s" \| "min", origin: "order_created" \| null, op: "lt" \| "lte" \| "eq" \| "gte" \| "gt" \| null }` |
| 极性 | `polarity` | `allow` / `forbid` / `pending` / `retracted` |
| 时序关系 | `sequence` | `{ before_action: string, after_action: string, immediacy: "immediate" \| "unspecified" }`；缺明确词不得推断 `immediate` |

### 硬约束

1. **成对证据判定**：24:58（问句/限定范围）与 25:14（答复）成对支持 15/30 分钟对象差异；25:47 支持「先查支付」；26:02 仅支持「以后补方案」（`pending`）。禁止按人名或相邻句硬配。
2. **「并释放库存」防外推**：原文仅有「并释放库存」时，只能证成 `release_inventory` 动作存在，`sequence.immediacy` 必须保持 `"unspecified"`，不得证成「关单成功后立即释放」。
3. **弱线索预算与隔离**：每条断言的弱线索最多 **3 条**（`MAX_WEAK_CLUES = 3`），且必须与「直接旧值/直接证据」在数据结构和 UI 上严格分离；弱线索不得参与严格动作判定或交接事实。
4. **冲突/多版本处理**：存在相反动作（`allow` vs `forbid`）或多版本冲突时输出 `conflict`，不擅自择一作为唯一旧值。

## 2. 受限规则 AST 白名单（`evaluate.ts`）

仅接受以下封闭节点类型（拒绝任何未知键、函数调用、模板字符串、正则或原始脚本）：

- **字面量**：非负有限安全整数/小数（拒绝 `NaN`、`Infinity`、负数、溢出 `> 86_400 * 365` 秒）。
- **时间单位**：仅 `s`（秒）与 `min`（分钟，换算 `* 60` 秒）；若同一规则混写未归一单位或缺失单位，返回 `reject("ambiguous_unit")`。
- **比较符白名单**：`lt`（`<`）、`lte`（`<=`）、`eq`（`==`）、`gte`（`>=`）、`gt`（`>`）；缺等号（`op === null`）不得默认补成 `>=`，必须返回 `missing_condition("missing_comparator")`。
- **计时起点**：`origin` 必须显式为 `"order_created"`（或白名单内已声明起点）；`origin === null` 必须返回 `missing_condition("missing_timer_origin")`。
- **订单类与支付态封闭枚举**：
  - `order_type`: `normal | seckill | stock`
  - `payment_state`: `unpaid_confirmed | paid | payment_unknown`

## 3. 判定优先级与三列分离（`scenarios.ts`）

严格遵循 `D06-A` 裁决，每次推演同步输出三列：

1. **严格结果（`strict`）**：
   - `paid` 优先保护 → `保留订单`（若为 `stock` 另标 `过渡时限仍待确认`）；
   - `payment_unknown` 且已到期 → `无法判定`（严禁转为未付或触发关单）；
   - `payment_unknown` 未到已知时限 → `继续等待`（标注重试规则空缺）；
   - 文档未限定适用对象（如 v3 未写明仅秒杀）→ `需确认` / `缺条件`（严禁外推为全部订单）。
2. **显式假设试算（`assumed`）**：
   - 仅在用户显式开启对应假设开关（如「假设 v3 适用于全部新订单」，不含存量）时计算；
   - 在 v3 + `normal` + `unpaid_confirmed` + `15 / 18 / 29 min` 处显式标注 `冲突`（例如第 18 分钟会上仍需等待 12 分钟，而试算稿已关单）；
   - v4 补齐限定与查单后，同笔订单两侧一致 `继续等待`；
   - 假设试算结论打上 `assumed` 标记，**严禁**流入直接证据、可判定用例或交接事实。
3. **缺失条件（`missing_conditions`）**：
   - 逐项列出当前判断依赖但原文未写明的前提（如 `missing_scope_subject`、`missing_timer_origin`、`missing_comparator`、`missing_stock_transition`、`missing_retry_rule`、`missing_payment_check_step`）。

## 4. 126 格基准矩阵与秒级边界负例

- **126 格对照**：严格对齐 [CCR-034/COUNTERFACTUALS.csv](../CCR-034/COUNTERFACTUALS.csv)（`2 稿 (v3/v4) × 3 订单类 (普通/秒杀/存量) × 3 支付态 (确认未付/已付/未知) × 7 时点 (0, 14, 15, 18, 29, 30, 35 min) = 126` 格）。
- **秒级边界必测（超越分钟格）**：
  - 15 分钟阈值：`899 s`（前 1s）、`900 s`（同秒）、`901 s`（后 1s）；
  - 30 分钟阈值：`1799 s`（前 1s）、`1800 s`（同秒）、`1801 s`（后 1s）；
  - 同秒支付成功竞态（`paid` 优先级高于关单）；
  - 异常输入负例：缺计时起点、缺等号、秒/分混写、负数、数值溢出、多个生效范围、脚本注入字符串（必须拒绝且零执行）。

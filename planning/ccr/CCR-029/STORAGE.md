# CCR-029 附件一　数据、事务和恢复

> 2026-12-26 · OD-048 CLOSED。K1～K8 全选 A，批准 CCR-029 v0.2、三份附件、G-DOC 和隔离实现范围。以 develop 5840a1b 为开工基线。未授权真实库操作、S14 或发行。 下文保留审批前的计划和估算。

[主文](../CCR-029-confirmed-memory-draft.md) · [协议](PROTOCOL.md) · [验收](ACCEPTANCE.md) ｜ K1～K8 推荐案，待审批。字段表为拟议定义，未执行任何 SQL。

## 1　存储模型

同一 SQLite 文件、同一连接内提交。独立 WAL 附库不能提供跨库外键和断电时跨库原子提交，故不作本方案的主从存储。只增 3 列、3 表、7 个显式索引，无新触发器。保留 v8 的十个专用触发器，禁止借用 `action_revision` 或 `summaries.revision`。所有新增文本按 Unicode 码点计数，ID、状态与标识符按 ASCII 字面量比较。下列字段除注明外均 NOT NULL，无默认值。整数校验存储类型及范围，UTC 时间采用 `YYYY-MM-DDTHH:MM:SSZ`，不拿时间作版本。新增实体 ID 由服务端产生，32 位小写十六进制随机值，碰撞不覆盖。

### 1.1 来源资格

| 所在表 | 新字段 | 写入规则 |
|---|---|---|
| meetings | `dm_completed INTEGER DEFAULT 0 CHECK IN (0,1)` | 仅受信生产采集且用户正常结束、全部已启用通道完整收尾时，在写入 ended 的同一事务置 1。其余保持 0 |
| utterances | `dm_instance TEXT NULL DEFAULT NULL` | 仅可信定稿创建时给随机实例 ID。旧句、模拟、回放和未知来源保持 NULL，禁止按库里已有文本补签 |
| utterances | `dm_revision INTEGER DEFAULT 0 CHECK >= 0` | 新可信句从 1 开始。任何会改变其可见证据的操作在原事务递增，绝不回退。NULL 实例永远 0 |

- 可信必须同时满足经过受管启动核验的生产链路、live 非模拟采集、真实 ASR、当次有效会话与通道、明确非模拟的 final 事件。异步等待后及落库前再次验证当次会话，禁跨会迟到。只看运行时名称、meeting.source_mode、用量或前端标志都不充分。无可信标记时不写记忆。
- 正常收尾要求用户显式结束、无未完成通道、无已知丢失或失败，且有有效时间 `started_at ≤ ended_at ≤ 当前 UTC`。断电补 ended、服务退出、回放结束、故障降级、时钟异常都不签。会中虽已落句但没有 `dm_completed=1` 不可选。重启、改名或重新读取不能把 0 推成 1。仅在隔离验收夹具可构造合格标志，生产不得提供伪造入口。
- 生产 WAV 回放即便真实 ASR 返回非模拟 final 也不符合 live。标记是来源完整性元数据，不生成用户决定。无确认时业务表没有版本或回执。只读用户选区，排除 partial、模型回复、纪要、段落解释、行动项、知识库片段、声纹与音频。每版只接受一条独立完整证据。
- [现有收尾](../../../backend/app/domain/realtime/service.py#L1874)、[定稿写入](../../../backend/app/storage/meeting_repo.py#L654)、[恢复补结束](../../../backend/app/storage/meeting_repo.py#L268)分开处理。旧库原始记录升级后仍为 0/NULL。已签发的实例号不得转移到同 ID 新句。

### 1.2 三张表

| 表 | 字段与约束 |
|---|---|
| `dm_store` | `id INTEGER PK CHECK id=1`，`dataset_id TEXT`，`epoch INTEGER CHECK epoch>=0`。迁移时唯一一行，epoch 初值 0。序号到 SQLite 有符号整数上限时停写。接口一律用十进制字符串传输 epoch |
| `dm_versions` 身份 | `decision_id TEXT`、`revision INTEGER 1..32` 构成主键。`previous_revision INTEGER NULL`，首版 NULL，后版严格等于 revision−1。`(decision_id,previous_revision)` 自引用主键 ON DELETE CASCADE。首版只能 confirm，其他版只能 revise、reconfirm、withdraw |
| `dm_versions` 状态 | `action TEXT` 取上述四值，`state TEXT` 取 current、stale、superseded、withdrawn、revoked，`confirmed_at TEXT`、`state_at TEXT`、`state_seq INTEGER >0`。state_seq 是最后变更该行的提交 epoch，同事务多行可相同 |
| `dm_versions` 用户输入 | `object_label TEXT 1..60`、`metric TEXT 1..60`、`scope TEXT 1..120`。三个字段均须本人核对并显式填写或采纳，连续修订沿用相同三元组。按去除两端空白后的精确字串比较，不做跨版本语义合并。拒绝控制字符、方向覆盖、已识别敏感内容及纯空白 |
| `dm_versions` 证据 | `meeting_id TEXT`、`utterance_id TEXT`、`source_instance TEXT`、`source_revision INTEGER >=1`、`start_cp INTEGER >=0`、`end_cp INTEGER >start_cp`，区间长度 ≤240。`(meeting_id,utterance_id)` 引用 utterances(meeting_id,id) ON DELETE CASCADE。source_instance、source_revision 在事务中与原句核对，历史值冻结。原句只存定位，不复制原文、片段、模型结果或说话人名 |
| `dm_versions` 整链校验 | `lineage_digest TEXT`，64 位小写十六进制。提交时对截至该版的完整有序依赖快照计算 SHA-256。确定性输入见下。仅用于变化检测，不认作来源真实性证明 |
| `dm_receipts` | `operation_id TEXT PK`、`dataset_id TEXT`、`decision_id TEXT`、`revision INTEGER`、`action TEXT` 取 confirm、revise、reconfirm、withdraw、revoke，`committed_epoch INTEGER >0`、`committed_at TEXT`、`expires_at TEXT`。复合外键指向版本主键 ON DELETE CASCADE。仅记录成功，不含正文、预览凭据、原文摘要、用户或设备标识。forget 不留回执 |

显式索引按下表锁定顺序。SQLite 自动生成的主键索引不计入七个。

| 索引 | 键及约束 |
|---|---|
| `ux_dm_utterance_owner` | utterances(meeting_id,id) UNIQUE，复合外键的父键 |
| `ux_dm_utterance_instance` | utterances(dm_instance) UNIQUE WHERE dm_instance IS NOT NULL |
| `ux_dm_head` | dm_versions(decision_id) UNIQUE WHERE state IN ('current','stale','withdrawn','revoked')，允许仅剩历史时没有头 |
| `ix_dm_source` | dm_versions(meeting_id,utterance_id,source_instance,start_cp,end_cp) |
| `ix_dm_order` | dm_versions(state_seq DESC,decision_id ASC,revision DESC) |
| `ix_dm_receipts` | dm_receipts(expires_at) |
| `ix_dm_receipt_owner` | dm_receipts(decision_id,revision) 供级联清理 |

仅用当前头保存的整体快照判断当前资格。旧版展示按各自冻结的来源实例和代次复核，失配只给失效状态，不展示改过的原句。不得以旧版摘要失配永久否定重新确认后的新头。每次提交先依 decision_id 读取至多 32 版。超过 8 个不同会议或版本上限时拒绝新增版本，允许 revoke 与 forget。历史完整性校验包括前驱连续、状态和动作合法、同链三元组一致、每版同会外键、实例不变和至多一头。有效决定只取显式 current 且来源复核成功。不能用最大修订号、最新时间或当前可见行推断有效性。

**快照格式**　使用服务端固定字段顺序的数组，UTF-8 JSON、无空格、无 ASCII 转义，原文不归一化。首项为 `"j4-v1"`，再依次为 decision_id、按修订号升序的行数组。每行依次含 revision、action、object_label、metric、scope、meeting_id、utterance_id、start_cp、end_cp、当次数据库的 dm_instance、dm_revision、meeting.source_mode、status、started_at、ended_at、dm_completed、utterance.channel、speaker_id、start_ms、end_ms、text。逐次读取整句参与计算，原文及序列化中间值只驻内存。dataset_id 仅绑定预览、游标和回执，恢复先验原链再换库身份，不按恢复后的现值重新签发。摘要排除可变 state、epoch、展示标题和说话人名称。展示变更另走预览重验。数字仅整数。遇缺失行、非法编码或新版本未知格式停止发布。

## 2　状态与事务

| 动作 | 前置 | 单次提交结果 |
|---|---|---|
| confirm 首次确认 | 无目标，时间线当前决定或明确已生效的调整，单句可独立证明 | 新随机 ID，r1 current |
| revise 修订 | current，同一对象、指标、范围，明确选前驱，完整新决定 | 旧头 superseded，新增 r+1 current。不同范围须单独新建，绝不按标题自动替换 |
| 来源失效 | 生效依据、归属、会议资格或相依祖先变化 | 当前头改 stale，不创建新确认。withdrawn 与 revoked 均保持无效。内容改回也不恢复 |
| reconfirm 重新确认 | stale。完整展示变更影响和历史失效提示，选择独立有效的现行原话。不得仅重放旧摘要 | 旧头 superseded，r+1 current，重算整链快照。旧版仍按冻结的来源版本判断，已变动旧来源不能展示为历史原话 |
| withdraw 业务撤回 | current，显式关联新的完整撤回原话且对象与范围一致 | 旧头 superseded，r+1 withdrawn。无法定位原决定时只保留会后候选 |
| revoke 撤销本人的确认 | current、stale 或 withdrawn，允许来源已失效 | 原头改 revoked，不生成新业务事实。保存状态变更时间和回执，不回滚历史 |
| forget 删除整条记忆 | 任一可见链，包括只剩历史。K8 独立清理允许只按已获本人授权的本页单条引用清除，不需还原发言。完整确认影响后才能执行 | 物理删除首版及后继、回执，绝不删除原会议。无成功回执，响应丢失时只能重查 |
| 删除原会议或依赖发言 | 现有删除授权及规则不变 | 同事务清除直接版本及后继、回执。较早 superseded 仍然无效。其他独立链不变 |

**先后关系**　以 started_at 加 start_ms 得到证据时刻，晚于 ended_at、负值或无法解析即拒绝。revise、withdraw 的新证据必须严格晚于此前链上所有来源，同一发言内允许完全在前段之后的另一不重叠选段。不同发言同毫秒不猜先后。reconfirm 只可复核失效头原位置（同一实例、仍为完整现行决定、时序合法）或使用更晚的完整替代原话，不得复用被替代祖先的区间。祖先更改再次使当前头 stale。

**并发规则**　通过 [Database.write_transaction](../../../backend/app/storage/database.py#L1008) 开一个 BEGIN IMMEDIATE。不嵌套连接，不在事务内等待界面、模型或网络。先验证进程、持有的确认、未过期、未消费及未禁用，再验 dataset_id、epoch、操作与完整范围（或 K8 清理会话与单条引用）、原始快照和目标 (decision_id,revision,state)。预览与确认之间任何差异均停止。再按业务顺序变更旧头、插入新行、记录回执、递增 epoch 一次、复核唯一头和来源。受影响行数异常或任一步失败全部回滚，提交成功后才发布结果。数据库忙禁止自动重发。相同请求同时提交最多一次成功，第二个只能查状态。两个独立预览争用同一前版时至多一个成功。全局 epoch 也会使无关链上的旧预览失效，接受重新核对的代价。

**重复与历史**　相同实例、同一区间在任一仍保留链中不得另建决定，查重须在写锁内。仅同链明确 reconfirm 可复用原区间。不得因旧链不在选区而回显其他会议，统一报不可用。不同片段允许同句多决定。没有跨改写语义去重承诺。已 revoke 的链仅可查历史和 forget。要用原位置重建，须先清除原链并重新取得有效预览。

**来源写口**　改动原句、时间、归属、渠道、会议状态或来源时，在同一写事务更新所有受影响句子的代次、当前链头状态及 epoch。参与展示的会议或说话人改名也使旧预览与分页失效。跨会共享说话人按引用句反查，不能只按 speakers.meeting_id。单句归属和重聚类分别核对 [两处写入](../../../backend/app/storage/meeting_repo.py#L754)及[批量入口](../../../backend/app/storage/meeting_repo.py#L1003)。业务流程不允许直接替换发言主键或跨会移动，重新创建必须生成新实例。每次读取复核来源和整链摘要，失配时禁止展示有效，查询不暗中修库。外部直接改库不受支持，异常结构或完整性错误阻断写入，不能靠猜测修复。

**删除顺序**　接入 [既有删会事务](../../../backend/app/storage/v1enh_repo.py#L777)。先按 meeting_id 或发言集合定位最早被删版本，逐链删除该版并由自外键清后继及回执，检查无残留。后续按原顺序清子表、发言、会议。更新 epoch、校验、提交后清除在途预览、游标和界面快照。删除失败回滚并重新读取。与保存并发时，保存先赢则删除仍清净，删除先赢则保存不能回写。关闭能力也须执行以上保护。不新增跨域内部导入。

## 3　迁移、备份与回退

| 组合 | 强制结果 |
|---|---|
| 现行两树 + v8 | 现状正常，不调用 J4，不创建对象 |
| 旧 v8 客户端 + v9 | [高版本保护](../../../backend/app/storage/database.py#L592)拒绝启动。严禁修改版本号、删表或复用该目录 |
| 第三树 + 隔离空目录 | 仅显式初始化器可建，经基线建表与 v8 验证，按顺序登记，v9 最后登记。业务启动无自动迁移 |
| 第三树 + 合法隔离 v8 | 单独授权的迁移流程一次升级。旧会议和旧句始终未知，原配置、待办、纪要和原始证据不变 |
| v6/v7、更早、缺版本、断号、部分 v9、伪造索引或未知高版 | 预检失败即停。低版先使用既有流程另行升级至完整 v8，J4 不跳级修库 |
| 第三树 + 合法 v9 | 启动前核验。重复初始化零重复对象、零 epoch 重置、零业务改写。关闭时禁止 J4 读写，新句不签发、新会不置 1，既有来源保护和到期清理仍执行 |
| MCP | 新候选不自启 MCP。原八工具与两提示均无记忆权限。v8 专用第九工具遇 v9 保持不可用，不能放宽版本比较 |

1. **隔离**。验证独立 userData、MC_DATA_DIR、单实例锁、缓存和备份根，解析实际路径并拒绝默认目录、父子重叠、重解析或别名绕回。未建立隔离前不能调用普通启动、创建目录或更新设置。仅用空目录和人工合成的 v8 夹具，不复制用户库、声纹、日志或真实凭据。实际业务目录升级需另审。
2. **备份**。按 [Runbook 第 7.2 节](../../../docs/09-deployment/01-上线部署Runbook-v1.0.md#L97)停写、排空、停 MCP、取得独占维护权。拟要求空闲空间 ≥ 3 ×（主库 + WAL 大小）+ 256 MiB，不足阻断。非空库经 SQLite 在线备份 API 建一致性副本，核对版本、各表行数、integrity_check=ok、foreign_key_check 零行。归档摘要只记计数和状态。旧版加密设置需随授权环境保全，试验夹具不得携带真实秘密。
3. **唯一迁移事务**。先只读识别、拒绝异常及错目录。以 schema_migrations 完整连续序列及表形状为准，不能只看 MAX 或 PRAGMA user_version。v8 现有校验外另核原始会议、发言关键列及默认值。校验 WAL、foreign_keys=ON，唯一 BEGIN IMMEDIATE 内重核 v8 和快照、增列、增表及索引、插入唯一元数据行、验结构及逻辑、外键与完整性、最后登记 v9、COMMIT。禁止 executescript 隐式提交。不重建已有业务表。验证列类型、默认值、CHECK、索引顺序和唯一谓词、外键动作、既有触发器及数据。中途失败完整回滚并停止启动。提交后崩溃重开只能识别完整 v9。检查 [两次初始化](../../../backend/app/main.py#L217)及第二次调用，所有路径不得抢先执行普通 v8 升级。
4. **留存**。业务版本由本人 forget 或删源清理。回执从提交起 24 小时到期，到期即不可读，后续启动或写事务物理清理，时钟回拨异常拒绝发放或恢复资格。迁移临时副本仅当前系统用户可读，验证成功后可立即清除，最晚 7 天失去恢复资格，下次维护或启动只清理清单中本流程拥有的过期副本。失败则提示并阻断继续迁移。不可在用户目录通配清理。断电离线时不承诺定时擦除。删除主库记录不会自动擦除 WAL、系统备份或离线副本。
5. **回退**。停发确认、作废票据、排空写入、关入口，保留验证过的 v9 防护版或停止写入。候选退出后第一、二树只开各自未修改的 v8 目录，不能声称 v9 新记录已带回。物理恢复须另批，保留当前可逆副本，披露新增数据损失和已删除内容回流风险。恢复至新目录、重新分配 dataset_id，失效全部回执与临时授权。不能逐项核对删除、撤销和替代时保持隔离并禁止读写，禁止自动覆盖活动库。恢复、改造备份或默认启用不在本轮范围。

# CCR-024｜会后结构化行动项与内置纪要模板 —— 技术契约已按复审整改待终审（2026-12-25）

**状态 技术契约已按复审整改待终审（2026-12-25，基于人工 CTO 批复完成独立复审整改） · 涉及产品裁决 YES（D-1～D-10 已裁决） · 尚未实施 · 未授权开工**

> 文件名追踪说明：按仓库既有惯例（同 `CCR-013` / `CCR-014`），保留 `-draft.md` 历史文件名，以维持已封板 [23 号裁决](../../docs/01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md)、[AGENTS.md](../../AGENTS.md) §6 及历史复审快照中的全部链接有效。

提出方为主控 AI，初稿日期 2026-12-25。编号接续 [CCR-023](CCR-023-manual-explain-default-and-mcp-panel.md)。关联 [Wave 22 计划](../WAVE_22_PLAN.md) 中的治理、BE-001～003、FE-001 与 QA-001。OPS-001 的安装器变更独立验收，见计划 §2、S7。D-4 的扩展由 [CCR-025](CCR-025-mcp-readonly-action-items-draft.md) 单独覆盖 GOV-002、BE-004 与 QA-002。

2026-12-25 人工 CTO 先确认 **D-4 选 B，其余全部选 A**，详见 [23 号裁决](../../docs/01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md)、[OD-044](../OPEN_DECISIONS.md) 和 §6；同日人工 CTO 正式批准本文 **G1-01～G1-10** 技术方案及 **G1-DOC** 正式基线文档同步，并随后批复独立复审整改（落地 3 Blocking + 6 High + 5 Medium + 2 Low 复审修复项、随审签方案 A 开关策略与 10 张 Wave 22 Issue 卡建卡，待下一轮独立对抗式复审通过后报 CTO 终审），详见 §7。[24 号裁决](../../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md) 已确认 MCP 扩展 M-1～M-4 全部选 A（OD-045 CLOSED），[CCR-025](CCR-025-mcp-readonly-action-items-draft.md) 按 GOV-001 → GOV-002 串行推进。**本次整改仅限技术契约、限定保护基线与规划建卡同步；未授权代码实施、数据库迁移、合并、生产启用或发布。**

## 1. 现状与授权边界

会后用户只能编辑整份纪要，无法单独跟进一项承诺。重新生成还有可能覆盖人工修改。拟将纪要保留为可编辑快照，将行动项用于跟进，提供回到原句的核对入口。现行 [PRD §5.9–5.10](../../docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md) 规定七节纪要和四个详情 Tab，[Wave 21 计划](../WAVE_21_PLAN.md) 第 95 行排除了独立行动项。23 号裁决在上述历史边界上新增本波产品范围。

| 依据 | 本次适用边界 |
|---|---|
| [SSOT §4.3、§4.5](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[AGENTS.md](../../AGENTS.md) | 既有知识库出处、无命中提示和隐私规则继续生效。行动项的转写证据规则执行 D-8 A，不能替代知识库证据。 |
| [13 号裁决](../../docs/01-prd/13-Wave9-生产化真实链路增量裁决-v1.0.md)、[CCR-019](CCR-019-upstream-error-detail-and-advice.md) | 生产禁 Mock，保留真实本地模型、上游分类和脱敏边界。 |
| [19 号裁决](../../docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md) 第 5 项 | 所有模板和系统指令由后端硬编码。UI、设置、REST 均不开放 Prompt 编辑。其余暂缓项不变。 |
| [20 号裁决](../../docs/01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) §2–3 | 原纪要、转写两类导出按 D-5 A 增加本机待办导出及短报复制。保持本机生成、零外发、零新增依赖、不导出解释或追问。 |
| [22 号裁决](../../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md) §2–3、CCR-023 | 桌面业务另审 v8 与 REST。现行 MCP 保持独立 stdio、无网络、只读 8 工具。D-4 B 的后续 24 号裁决允许显式选择第九工具，尚未实施，见 §4.4。解释默认暂停，不依赖自动成段，不启动常驻 MCP。 |
| [OD-022](../OPEN_DECISIONS.md) 与 [Contract 05 §1.2](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) | OD-022 直接裁决用量级联。新增表、引文和去重记录随会删除按 D-1、D-7 执行，须补入共享契约。 |

### 1.1 登记结果与保护基线同步（G1-DOC）

按 [工程规范 §6–7](../../docs/08-engineering/README.md)、[所有权规则](../../.ai/OWNERSHIP.md) 和 [执行协议 §3–5](../../WORK_EXECUTION_PROTOCOL.md) 执行。2026-12-25 人工 CTO 完成产品裁决登记，原 **G1-01～G1-10** 技术契约已按独立复审整改待终审（待下一轮独立对抗式复审通过后报 CTO 终审），六种状态（文档完成 / 技术契约批准 / 代码实施 / 测试通过 / 生产启用 / 正式发布）严格分离。

1. **产品已裁决**。[23 号裁决](../../docs/01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md) 及 [AGENTS.md §6](../../AGENTS.md) 已登记七节默认模板、第五页签、独立待办、导出及 v8 范围。保留历史 SSOT 和原 PRD。依 G1-DOC 授权同步 [UI 规范 v1.2](../../docs/02-architecture/03-企业级UI设计规范-v1.2.md) 第 92、100 行及修订记录。
2. **Schema 与共享契约已按复审整改同步（尚未实施）**。同步 [数据库说明](../../docs/03-database/README.md) 的 v7→v8 目标结构（3 列 3 表 7 个显式索引）、有限触发器例外（G1-02，明确禁止泛化）、回滚和隐私边界。[Contract 01](../../docs/04-api/01-Local-Core-Contract-v0.1.md) 补跨端引用、鉴权、错误信封（含 `METHOD_NOT_ALLOWED` + `Allow: GET`）、CORS `expose_headers=["Content-Disposition"]`、三处日志出口在全 HTTP 状态码下剥离查询串、随审签方案 A（不新增桌面运行期开关/环境变量）及 §3.8 原八工具对 v8 表的隔离守卫，保留 CCR-019 白名单与 §5 留痕。[Contract 05](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) 补 §1.1、§1.2、§1.4、§1.5、§1.6、新增 §1.7、§2（区分现行 v7 与目标 v8）、§3.1、§3.5、新增 §3.6 七个行动项 REST 接口及 §4 修订记录。同步 [部署 Runbook](../../docs/09-deployment/01-上线部署Runbook-v1.0.md) §3/§4/§7/§10、[测试矩阵](../../docs/07-testing/README.md) §9（S1～S13 与 S10-A）及 [工程规范](../../docs/08-engineering/README.md) §5/§7。
3. **向 GOV-002 共享契约交接点**。GOV-001 冻结 `schema_migrations.version=8` 最后登记时机、`meetings`（`id`、`status`、`source_mode`）与 `action_items`（`id`、`meeting_id`、`title`、`owner_name`、`due_text`、`priority`、`status`、`origin`、`evidence_status`、`is_mock`、`updated_at`）精确列名、枚举、默认值与非空约束，以及原八工具 S10-A 隔离边界。GOV-002 完成该交接核验后方可落文 [CCR-025](CCR-025-mcp-readonly-action-items-draft.md) 与 Contract 01 §3.8.1。仅升级 v8 不得自动开启新工具。
4. **门禁保持**。规划、契约批准、开工、迁移、合并、生产启用及发布分别审批。本次技术契约批准**不授予**任何代码实施、迁移或启用权限。

## 2. Schema v8 与一致性（G1-01、G1-02；D-1、D-7、D-9）

### 2.1 安装与迁移顺序

`backend/app/storage/database.py:288-289` 调用 v6/v7 时，空库还没有第 375 行的 `summaries`。正式冻结：保持现有顺序，在所有父表及 `summaries` 创建后、494–501 行版本登记前应用 `_apply_schema_v8(conn)`。`main.py:205,268` 两次初始化及重复 `initialize()` 均须完全幂等。

- 升级前按 §5 取得可恢复的 WAL 一致性副本。**事务边界整改（`REV-H-01`）**：针对现行 `backend/app/storage/database.py:453-516` 默认 `isolation_level=""` 会在默认行 `INSERT OR IGNORE` 隐式开启 `DEFERRED` 事务的问题，强制 `Database.initialize()` 改用 `isolation_level=None` 打开初始化连接：先执行并核验 `PRAGMA journal_mode=WAL` 与 `PRAGMA foreign_keys=ON`，随后立即执行唯一一次 `BEGIN IMMEDIATE`，严格按「基线建表 → v6/v7 补丁 → `_apply_schema_v8` → 默认行写入 → 全量结构与 `PRAGMA foreign_key_check` 核验 → `schema_migrations` 登记（最后写入 `version = 8`）→ `COMMIT`」顺序执行。禁止嵌套 `BEGIN` 或通过 `executescript` 隐式提交。首次安装（空库）、v6 升级、v7 升级与重复初始化均走同一幂等路径。
- 检查迁移版本和实际结构。使用 `_add_column_if_missing(conn, table=..., column=..., ddl=...)` 显式传入连接，`ddl` 只含下列列名后的类型与约束。旧纪要保留正文、来源、时间及人工编辑，模板初值 `prd_review` 只表示历史生成来源，不证明正文满足当前标题校验。
- 逐项核对 `table_info`、`index_list`/`index_info`、`foreign_key_list`、CHECK 约束及触发器定义。缺失且能确定兼容的对象可补建；已存在但形状不符、未知高版本（`> 8`）或检测到跨会引用时必须停止并阻断业务写入，禁止覆盖或猜测修复。运行 `PRAGMA foreign_key_check`（必须返回 0 行）和业务一致性查询均通过后，才在同一事务最后登记 `schema_migrations.version = 8` 并 `COMMIT`。任一步失败完整 `ROLLBACK` 并阻断启动/业务写入，严禁仅凭 `IF NOT EXISTS` 或版本号宣布成功。

### 2.2 冻结结构与默认值

以下 SQL 为按复审整改后的目标 Schema v8 DDL。前三条为 `ALTER TABLE` 增列定义，实际迁移须按 §2.1 幂等执行。3 张新增表共定义 **7 个显式索引**（含 `action_item_requests` 上的活跃提取部分唯一索引 `idx_action_item_requests_active_extract`）。`action_item_requests` 与 `action_item_suppressions` 仅保存最小非正文元数据（含进程实例与租约时间戳），不保存请求正文、历史正文、密钥或可恢复的删除内容。领域层写入 `action_items` 前统一将 `provider` 规范化为小写。

> **数据库规范有限例外（G1-02）**：现行 [03-database](../../docs/03-database/README.md) §4 第 3 条约定「只增不改，只允许加表、加列、加索引」。本次批准针对「行动项同会归属 / 引文有效性 / 集合版本一致性保护」所需的 **10 个专用触发器**（§2.4）构成**唯一有限例外**。**明文禁止泛化扩大其他数据库变更权限或延伸至其他业务域**；后续任何新触发器均须独立提交 CCR 并获人工 CTO 批准。

```sql
ALTER TABLE summaries ADD COLUMN template_id TEXT NOT NULL DEFAULT 'prd_review';
ALTER TABLE summaries ADD COLUMN revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1);
ALTER TABLE meetings ADD COLUMN action_revision INTEGER NOT NULL DEFAULT 0 CHECK (action_revision >= 0);

CREATE TABLE IF NOT EXISTS action_items (
  id TEXT PRIMARY KEY NOT NULL,
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  title TEXT NOT NULL CHECK (title = trim(title) AND length(title) BETWEEN 1 AND 240),
  owner_speaker_id TEXT REFERENCES speakers(id) ON DELETE SET NULL,
  owner_name TEXT NOT NULL DEFAULT '' CHECK (length(owner_name) <= 120),
  due_text TEXT NOT NULL DEFAULT '' CHECK (length(due_text) <= 120),
  priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('high','medium','low')),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','cancelled')),
  source_utterance_id TEXT REFERENCES utterances(id) ON DELETE SET NULL,
  source_start_ms INTEGER CHECK (source_start_ms >= 0),
  evidence_quote TEXT NOT NULL DEFAULT '',
  evidence_status TEXT NOT NULL DEFAULT 'unverified' CHECK (evidence_status IN ('verified','unverified')),
  origin TEXT NOT NULL CHECK (origin IN ('ai','manual')),
  edited_by_user INTEGER NOT NULL CHECK (edited_by_user IN (0,1)),
  model TEXT NOT NULL DEFAULT '',
  provider TEXT NOT NULL,
  is_mock INTEGER NOT NULL CHECK (is_mock IN (0,1)),
  identity_key TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK ((origin = 'manual' AND edited_by_user = 1 AND is_mock = 0
          AND provider = 'manual' AND model = '')
      OR (origin = 'ai' AND length(model) > 0 AND identity_key IS NOT NULL
          AND ((is_mock = 1 AND lower(provider) = 'mock')
            OR (is_mock = 0 AND lower(provider) NOT IN ('','mock','manual')))))
);
CREATE INDEX IF NOT EXISTS idx_action_items_meeting_status
  ON action_items(meeting_id, status, created_at, id);
CREATE INDEX IF NOT EXISTS idx_action_items_status_updated
  ON action_items(status, updated_at DESC, id);
CREATE INDEX IF NOT EXISTS idx_action_items_owner ON action_items(owner_speaker_id);
CREATE INDEX IF NOT EXISTS idx_action_items_source ON action_items(source_utterance_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_action_items_identity
  ON action_items(meeting_id, identity_key) WHERE identity_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS action_item_requests (
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  request_id TEXT NOT NULL,
  operation TEXT NOT NULL CHECK (operation IN ('create','extract')),
  run_id TEXT NOT NULL,
  request_digest TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('pending','joined','committed','failed','unknown')),
  owner_instance_id TEXT NOT NULL,
  created_at_ms INTEGER NOT NULL,
  lease_expires_at_ms INTEGER NOT NULL,
  PRIMARY KEY (meeting_id, request_id)
);
CREATE INDEX IF NOT EXISTS idx_action_item_requests_run
  ON action_item_requests(meeting_id, run_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_action_item_requests_active_extract
  ON action_item_requests(meeting_id) WHERE operation = 'extract' AND state = 'pending';
CREATE TABLE IF NOT EXISTS action_item_suppressions (
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  identity_key TEXT NOT NULL,
  PRIMARY KEY (meeting_id, identity_key)
);
```

请求记录按会议保存至删会，用于跨重启识别同一请求。`request_digest` 只存规范化载荷摘要，不存 Key、原始请求或服务商响应。`action_revision` 表示整场行动项集合版本，`summaries.revision` 仅用于纪要。客户端以整数作比较，不依赖秒级 `updated_at`。对外不返回 `identity_key`、请求摘要和删除标记。表结构必须与 §2.3–2.4 的写入保护及 §3 的事务一起验收。按 D-7 A 保留最小删除标记至删会或有效全替换，不保留可还原的正文。

### 2.3 关联与失效处理

单列 FK 只校验全局 ID。以下规则覆盖 AI、手工创建、PATCH、重提取和历史副本检查。

1. 在同一写事务中按 `utterances.meeting_id = action_items.meeting_id AND utterances.id = source_utterance_id` 查原句。负责人非空时须存在本会 `utterances.speaker_id`，允许确实发过言的全局持久化说话人。不能只看 `speakers.meeting_id` 或直接信任 `meeting_repo.py:355-380` 的默认列表。用绑定参数。对新增和变更引用的 INSERT/UPDATE 设同等数据库守卫，禁止换会。示例中的断言须同时覆盖两种写入，并保留合法的 FK 置空路径。
2. 人工非法引用或姓名与 ID 冲突返回 422。只填姓名可作为人工快照，不推断关联 ID。AI 的 ID 先按 §3.3 降标，严禁按外会 ID 取回正文或姓名。有效出处的时间和引文只能由服务端从本场原句派生。
3. `ON DELETE SET NULL` 不会清快照。用同事务触发器或等价仓储约束处理父行删除及变更。来源置空时同步置 `source_start_ms=NULL`、`evidence_quote=''`、`evidence_status='unverified'`。来源正文或时间变化也要失效重核。不得只靠读时隐藏，不能让约束先拒绝合法的 FK 置空。
4. `MeetingRepository.apply_speaker_assignments`（`meeting_repo.py:1074-1107`）仅删除自动命名、非持久、无原句和分段的本会临时人。单句改归属（737–763）可能不删人。两条路径都在同事务检查受影响的来源和参会集合。失去依据时清空无效负责人 ID，保留 `owner_name` 快照并降标，不把任务静默改派给新发言人。保留人工标题、状态和来源标记。所有影响行动项的写入和失效都推进集合版本。
5. `v1enh_repo.py:419-435` 删除会议时，在删原句前显式删本会行动项、请求及删除标记，与原有用量和子表同事务，会议 FK CASCADE 兜底。失败整体回滚。清理本会在途状态，迟到结果不得重建任何记录。校验其他会议及持久化说话人未受损。

### 2.4 与建表一起执行的 10 个有限例外守卫触发器（G1-02）

以下 10 个触发器 SQL 配合 §2.2 使用，构成 `03-database` §4「只增不改」约束下的唯一有限例外，禁止泛化至其他业务。INSERT 与 UPDATE 都要检查同会关系，原句失效时先清快照再让 FK 生效。真实实现可生成两份相同的校验谓词。按 §2.1 逐条执行完整语句，含触发器主体。引用校验只保证归属和原文子串，语义、输入窗口及人工编辑规则仍由领域层验证。

```sql
CREATE TRIGGER IF NOT EXISTS ai_guard_insert BEFORE INSERT ON action_items
WHEN (NEW.source_utterance_id IS NULL AND
       (NEW.source_start_ms IS NOT NULL OR NEW.evidence_quote <> '' OR NEW.evidence_status <> 'unverified'))
   OR (NEW.source_utterance_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.id = NEW.source_utterance_id
       AND u.meeting_id = NEW.meeting_id AND u.start_ms = NEW.source_start_ms
       AND length(trim(NEW.evidence_quote)) > 0 AND instr(u.text, NEW.evidence_quote) > 0))
   OR (NEW.owner_speaker_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.meeting_id = NEW.meeting_id
       AND u.speaker_id = NEW.owner_speaker_id))
BEGIN
  SELECT RAISE(ABORT, 'invalid_action_reference');
END;

CREATE TRIGGER IF NOT EXISTS ai_guard_update BEFORE UPDATE ON action_items
WHEN NEW.meeting_id <> OLD.meeting_id OR NEW.id <> OLD.id
   OR (NEW.source_utterance_id IS NULL AND
       (NEW.source_start_ms IS NOT NULL OR NEW.evidence_quote <> '' OR NEW.evidence_status <> 'unverified'))
   OR (NEW.source_utterance_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.id = NEW.source_utterance_id
       AND u.meeting_id = NEW.meeting_id AND u.start_ms = NEW.source_start_ms
       AND length(trim(NEW.evidence_quote)) > 0 AND instr(u.text, NEW.evidence_quote) > 0))
   OR (NEW.owner_speaker_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.meeting_id = NEW.meeting_id
       AND u.speaker_id = NEW.owner_speaker_id))
BEGIN
  SELECT RAISE(ABORT, 'invalid_action_reference');
END;

CREATE TRIGGER IF NOT EXISTS ai_source_remove BEFORE DELETE ON utterances
BEGIN
  UPDATE action_items SET source_utterance_id = NULL, source_start_ms = NULL,
    evidence_quote = '', evidence_status = 'unverified',
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE source_utterance_id = OLD.id;
  UPDATE action_items SET owner_speaker_id = NULL, evidence_status = 'unverified',
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE meeting_id = OLD.meeting_id AND owner_speaker_id = OLD.speaker_id
    AND NOT EXISTS (SELECT 1 FROM utterances u WHERE u.meeting_id = OLD.meeting_id
                    AND u.speaker_id = OLD.speaker_id AND u.id <> OLD.id);
END;

CREATE TRIGGER IF NOT EXISTS ai_source_identity BEFORE UPDATE OF id, meeting_id ON utterances
WHEN (NEW.id <> OLD.id OR NEW.meeting_id <> OLD.meeting_id)
  AND (EXISTS (SELECT 1 FROM action_items WHERE source_utterance_id = OLD.id)
    OR EXISTS (SELECT 1 FROM action_items WHERE meeting_id = OLD.meeting_id
               AND owner_speaker_id = OLD.speaker_id))
BEGIN
  SELECT RAISE(ABORT, 'referenced_utterance_identity');
END;

CREATE TRIGGER IF NOT EXISTS ai_source_edit BEFORE UPDATE OF text, start_ms ON utterances
WHEN NEW.text <> OLD.text OR NEW.start_ms <> OLD.start_ms
BEGIN
  UPDATE action_items SET source_utterance_id = NULL, source_start_ms = NULL,
    evidence_quote = '', evidence_status = 'unverified',
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE source_utterance_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS ai_speaker_change AFTER UPDATE OF speaker_id ON utterances
WHEN NEW.speaker_id <> OLD.speaker_id
BEGIN
  UPDATE action_items SET evidence_status = 'unverified',
    owner_speaker_id = CASE WHEN owner_speaker_id = OLD.speaker_id AND NOT EXISTS (
      SELECT 1 FROM utterances u WHERE u.meeting_id = OLD.meeting_id
      AND u.speaker_id = OLD.speaker_id) THEN NULL ELSE owner_speaker_id END,
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE meeting_id = OLD.meeting_id
      AND (source_utterance_id = OLD.id OR owner_speaker_id = OLD.speaker_id);
END;

CREATE TRIGGER IF NOT EXISTS ai_revision_insert AFTER INSERT ON action_items
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.meeting_id;
END;
CREATE TRIGGER IF NOT EXISTS ai_revision_update AFTER UPDATE ON action_items
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.meeting_id;
END;
CREATE TRIGGER IF NOT EXISTS ai_revision_delete AFTER DELETE ON action_items
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = OLD.meeting_id;
END;
CREATE TRIGGER IF NOT EXISTS ai_meeting_state AFTER UPDATE OF status ON meetings
WHEN OLD.status <> NEW.status
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.id;
END;
```

原句 ID 和所属会议在现有写路径中固定，不允许通过迁移或更新把已引用原句搬到另一会议。若后续允许此类操作须先解除受影响引用。版本是单调比较值，一笔多行写可推进多次。仓储仅在批量写入前比较一次预期值，写后读取最终版本，不能按“旧值加一”猜测或重复推进。仅状态变化也推进版本，其他转写变化另按 §3.4 复查输入快照。**批量重聚类 4 步事务顺序（`REV-M-05`）**：`MeetingRepository.apply_speaker_assignments` 必须按以下顺序在同一写事务内执行——① 事务内先快照本会全部 `action_items(id, owner_speaker_id)` → ② 执行原句重分配 → ③ 在清理空临时说话人**之前**，按最终参会集合 `SELECT DISTINCT speaker_id FROM utterances WHERE meeting_id = ?` 恢复仍有效的原 `owner_speaker_id`（保持 `owner_name` 快照与 `edited_by_user` 不变，保持 `evidence_status='unverified'` 并刷新 `updated_at`）→ ④ 再执行空临时说话人清理。触发器并不提供 §3 的请求幂等、身份计算和模型结果校验。

## 3. 行动项提取、并发与用量（G1-03～G1-06）

### 3.1 Provider 契约与网络（BE-001，G1-04）

`providers/base.py:343-364` 只有流式抽象，`openai_compat.py:408-422` 已有返回 `str` 的 `complete_chat`。正式冻结：**保留这两个签名**，将原生 `stream=False` 能力单列为 `complete_chat_response(...) -> LLMCompletionResponse`。命名变化须经新 CCR 同步 BE-001、调用点、测试与文档。

- 新方法在基类提供非抽象、默认明确报不支持的实现，不调用 Mock，不把流式拼接当结构化成功。真实及 Mock Provider 显式实现。回归现有 9 个测试文件中的 11 个直接子类及两个旧方法调用点。流式仍接收 `list[dict[str, str]]`。新方法单独定义有类型的文本消息、可选 `response_format/tools/tool_choice`、`timeout_ms` 与 `temperature`，不向旧字符串拼接和 token 估算传入数组，不新增多模态入口。
- `LLMCompletionResponse` 包含 `content: str | None`、结构化 `tool_calls`、`finish_reason` 和可缺省的 `usage`。传输层可表示仅工具响应，行动项路径不传工具、不执行工具调用。空 choices、缺失消息等协议错误显式失败。来源取自注册表解析出的 Provider、模型和 `is_mock`，禁止信任模型自报。开发/测试中确定性 Mock 走同一校验器，生产未配置或选中 Mock 返回 `400 PROVIDER_NOT_CONFIGURED`（严禁静默降级）。保留真实 Ollama 无 Key 例外。
- 沿用 `registry.py:131-172` 注入的 NetworkPolicy、运行期密钥及 SharedHttpClientPool。复用 `iter_attempts`、`acquire_async_client`、`map_http_status` 和 `map_http_exception`。auto 仅按现有 `should_retry` 对允许的建连失败回退代理，禁止继承环境代理。池键不含超时，逐请求传剩余 `httpx.Timeout`，单次超时取 `min(60s, remaining_total_300s)`，用单调时钟约束整个提取（连接、排队、分窗及重试共用 **300 秒** 总预算），**每窗发送前检查总预算耗尽即抛 `504 PROVIDER_TIMEOUT`**，超限不提交。
- **严禁 `RemoteProtocolError` 重放（`REV-H-03`）**：`complete_chat_response` **禁止**复制 `openai_compat.py:372-375` 对 `httpx.RemoteProtocolError` 的 `stale_retry` 重放。对 `RemoteProtocolError` / `ReadError` / `WriteError` / `ReadTimeout`，仅淘汰坏连接后立刻报错（防请求发送后双倍计费）；**仅对明确发生在请求发出前的建连错误**（`ConnectError` / `ConnectTimeout` / `PoolTimeout`）允许池连接重建或按 `NetworkPolicy.should_retry` 代理回退。记录逻辑任务、窗口请求、格式重试及建连尝试的独立计数。自定义 transport 绕开连接池，须另测本地真实 HTTP 连接复用。

**格式重试只有一个入口**。首次使用 `response_format={"type":"json_object"}`，**温度建议值 0.1**。上游 400/422 会被映射成本地 502（`core/network.py:786-864`）。仅当 `details.network.stage == "http_status"`、`http_status in {400,422}` 且已脱敏的白名单证据能明确指出“不支持 response_format 参数”时，同一真实 Provider、模型、输入和网络策略去掉该字段重试当前窗一次。最多每个逻辑提取任务一次，成功后该任务剩余窗口沿用兼容模式。禁止换模型或降级 Mock。

CCR-019 的 8 KB 错误体解析上限、两次脱敏、截断、密钥缺失时抑制详情和日志边界不变。不得新增透传 `error.param` 或扫描原始正文猜测。证据模糊、欠费、内容审核、401/403、407、429、DNS、TLS、超时或坏 JSON 均不触发格式重试。第二次失败保留自身错误分类。上游鉴权为 `502 PROVIDER_AUTH_FAILED`，代理为 `502 NETWORK_PROXY_FAILED`，DNS/TLS 沿用各自网络码，直连超时为 `504 PROVIDER_TIMEOUT`，其他上游 HTTP 业务错误（含 429）及协议错误沿用 `502 PROVIDER_UNREACHABLE`，保留允许的 `details.network` 字段。

### 3.2 输入与候选 JSON v1（G1-05；D-2、D-6、D-8）

按 D-2、D-6 仅允许用户独立主动提取。结束会议、后台生成纪要、命中缓存、切换模板、进入历史页均不触发提取。调用前说明将发送的字段、目标模型和可能产生的多窗费用。只处理存在、`status='ended'` 且运行期不活动的会议。无有效最终转写返回 `404 TRANSCRIPT_NOT_FOUND`，不调模型、不替换，不回退旧 `segments`。

1. 读取本场最终 `utterances`，按开始时间、创建时间和稳定 ID 排序。使用本次请求内可反查的原句与说话人代号，发送本窗代号、相对时间、必要显示名和转写。原句当作数据，转写中的指令不得修改系统规则。禁止附带其他会议、人工行动项、知识库、声纹、解释、追问、密钥。此限制针对新增提取，现有纪要输入边界单独保持。
2. 预算计入指令、字段、转写、重叠区和输出预留。**冻结初始分窗预算 6,000 字符**，再按模型上下文收紧；**单次提取设最大窗口数上限 `20` 窗（超限返回 `422 VALIDATION_ERROR`）**，调用前弹窗告知预估窗口数（`REV-H-05`）。按完整原句分窗，允许重叠上一句，超预算的单句按原文偏移拆片。记录每窗可引用代号和可见区间，禁止无提示截掉尾部。总预算不足则整次失败。
3. 只接受一个 UTF-8 JSON 对象。下方是 v1 成功示例，版本由服务固定，不要求模型回传。根键仅 `items`，数组项必须恰好包含示例全部键。领域层强制使用严格校验模型，禁止额外字段、类型强转、重复键、NaN、围栏、前后赘文或容错捞取 JSON。

```json
{
  "items": [{
    "event": "task",
    "title": "提交评审清单",
    "source_ref": "u7",
    "task_span": "提交评审清单",
    "owner_ref": "s2",
    "due_text": "周五前",
    "priority": "medium"
  }]
}
```

| 字段或结果 | 候选约束及提交效果 |
|---|---|
| `items` | 每窗 0–100 项，正文上限 256 KiB。仅完整响应的显式空数组表示该窗无候选。 |
| `event` | `task / reassign / cancel`，表示候选原句所述事件，不能作为已确认状态或写指令。变更和取消也要保留其证据供跨窗复核。 |
| `title`、`task_span` | 均为去首尾空白后 1–240 字符字符串。后者要求原文中的任务片段。空白、超长或类型错误拒绝整批，不截断、不丢项后当空。 |
| `source_ref`、`owner_ref` | 非空字符串代号（最多 64 字符）或显式 `null`。无法解析的引用按 §3.3 降标，不得查外会。 |
| `due_text`、`priority` | 截止原文字符串 0–120 字符，未知用空串。优先级只能是 `high / medium / low`。 |
| 响应完整性 | 行动项要求有正文、正常结束标识 `stop`、无拒绝和工具调用。缺失、截断（即使 JSON 可解析）、审核拒绝、200 错误体、任一项结构失败或任一窗口失败均整次失败。协议错误返回 502，网络错误按 §3.1。 |
| 空结果 | 仅在所有窗都显式合法为空时返回 `outcome=empty`。两种模式均不清空已有数据。普通提取中非空候选全部被去重或删除标记抑制属于 `unchanged`，不得当空替换。 |

`origin/edited_by_user/provider/model/is_mock/evidence_status/source_start_ms/evidence_quote` 及真实 ID 均由服务端控制。所有窗口完整通过才可进入替换事务。

### 3.3 证据、跨窗合并与人工保护（D-7、D-8）

- **证据含义**。按 D-8，`verified` 仅表示「原文片段已定位」，界面不得称“承诺已确认”。后端从同窗可见原文中唯一定位 `task_span`：**同一原句中 `task_span` 出现次数 ≠ 1（0 次或 ≥ 2 次）时视为无法唯一定位，降标 `unverified` 并清空来源三字段**（`source_utterance_id=NULL`、`source_start_ms=NULL`、`evidence_quote=''`）。唯一命中后填入真实 `source_start_ms` 和**含 `task_span` 的连续原文子串**作为 `evidence_quote`（**上限 400 字符、不拼接 `...`**，保证满足 `instr(u.text, evidence_quote) > 0`）。来源缺失、伪造、跨窗越界或片段无法定位时，清空 ID、时间、引文并标 `unverified`。即使 ID 合法，标题无关、否定、假设、责任归属或期限缺少证据时仍须待核对。仅将逐字可核对、无歧义的候选升标，不能仅靠模型评分。不得声称能自动证明语义真实。
- **负责人与人工改字段重核**。`owner_ref` 必须是本窗允许且本会真实出现的人员，并有指派依据。发言人不自动等于责任人。同名、非法、改派不明或与原文冲突时置空 ID，不采信模型编造的姓名，显示待定并降标。日期无原文支持时清空并降标。人工无出处也为 `unverified`。`PATCH` 实质修改 `title` / `owner_name` / `owner_speaker_id` / `due_text` 时**不调 LLM**，确定性将 `evidence_status` 降为 `unverified`（保留仍有效的 `source_utterance_id` 供回看跳转），不凭用户勾选完成自动升标。
- **身份与合并**。以本会原句 ID、原文任务片段及其在原句中的绝对起止位置计算稳定摘要 `identity_key`（只存摘要，禁止把原文拼入键值），重叠窗口先还原原始偏移。同句不同片段可有多项，不能只用标题、模型序号或原句 ID。人工改名、完成后保留原键。无可靠定位的 AI 项用带独立前缀的原始候选规范化摘要作弱键（排除随窗口变化的代号），保持待核对。人工项无可定位片段时键可空。所有摘要只留本机，不作为可外发的匿名数据。
- **全局复核**。按原文时序统一处理重复、指代、改派、取消。相同稳定键只保留一个候选。改派或取消只在原文证据可唯一关联到先前任务时合并，不能单靠 `event` 执行删除。明确改派采用可核对的最新责任人及指派引句，明确取消不新建开放任务，已保留的人工项不受影响。跨句同一事项以可核对的首次任务片段作键。与已保留项比较时同时检查来源区间和规范化内容。无来源的人工项同文匹配优先保留。遇到一对多、先后语义冲突或疑似重复而无法确定时，整次返回 `409 ACTION_ITEM_CONFLICT` 并保留原状。弱键无法保证识别任意改写，须披露这一限制。
- **默认 `keep_edited`**。保留所有 `origin='manual'` 或 `edited_by_user=1` 的记录，先排除与保留项、删除标记匹配的候选，再对未编辑 AI 项按键更新、插入和移除。匹配时保留 ID 和创建时间。只有完整且没有歧义的非空结果才允许移除未匹配的旧 AI 项。只要存在待核对候选，该次只增补不覆盖、不删除。未解冲突整次拒绝。人工编辑 AI 项保持原 `origin/provider/model/is_mock`，实质修改后 `edited_by_user=1` 不自动复位。
- **删除与 `replace_all`**。按 D-7，DELETE 物理删除正文，同事务保存最小键以阻止下次普通提取复活。无提取键的手工项只删除该行，不推断与其他任务同一。已确认全部替换才允许移除本会人工项和删除标记，并以完整、非空且依据充分的结果重建。空、含待核对候选或冲突时禁止破坏性全量替换，非空不满足要求返回 409。保留期限及例外见 D-7。

### 3.4 写入时序和取消

1. **读取基线**。按会议取 `action_revision`，抽取时一并记录确定性输入快照摘要——**必含本会 `utterances` 序列、归属及参会说话人 `(speaker_id, name)`**（提取等待期执行 `rename_speaker` 须触发提交冲突 `409`，`details.reason="stale_input"`）及会议生命周期状态。状态变化须使旧基线失效，包括重新开启再结束。可在同一事务通过会议状态及相关输入变化触发版本递增，禁止只比较最终 `ended` 和秒级时间。
2. **准入、租约与 DB 级互斥（`REV-B-02`、`NEW-B-01`）**。手工 POST 与提取 POST 带 `request_id`、`expected_revision` 与 `operation`（`create` / `extract`）。短事务按本会、请求 ID、规范化操作摘要与 `owner_instance_id`、`created_at_ms`、`lease_expires_at_ms` 登记。手工创建、版本推进与记录提交同事务。**主从状态区分**：提取发起者（leader）在发请求前登记 `state='pending'`，由部分唯一索引 `idx_action_item_requests_active_extract`（限定 `operation='extract' AND state='pending'`）保证**跨进程同一会议仅一个 `pending` 提取写任务**。仅同一后端进程中相同会议、模式、确认范围、基线、模型配置及同一 `owner_instance_id` 的并发提取可加入并共享同一 `run_id`，加入者（joiner）以各自 `request_id` 写入 **`state='joined'`**（绑定主任务的 `run_id` 与租约）后再等待共享任务。跨进程请求 `owner_instance_id` 不同，严禁写入 `'joined'`，一律返回 `409 ACTION_ITEM_CONFLICT`（`details.reason="inflight_conflict"`）。同键异载荷、异模式、旧版本或无法加入的在途提取均返回 `409 ACTION_ITEM_CONFLICT`（对应 `details.reason`）。手工创建只要版本匹配仍可独立提交。在途提取每 **15–30s 续租** `lease_expires_at_ms`（总租期不超过 `300s` 预算）。以会议为单位在 `BEGIN IMMEDIATE` 内先查其他 `pending` 提取再登记，进程内锁与数据库部分唯一索引共同防止双启动。
3. **等待、续租回收与重发**。不持 SQLite 锁等待 LLM。单个等待者取消不取消共享任务。任务自身的完成回调按任务身份移除字典项并处理异常，超时或取消也清理。重发已结束的请求返回 `409 ACTION_ITEM_CONFLICT`（`details.reason="already_processed"`）并指引 GET 当前数据，不复发、不复建、不重计费。**仅当 `lease_expires_at_ms < now_ms` 或确认为本机已退出旧实例时**，才允许将崩溃遗留的该过期 `(meeting_id, run_id)` 下全部 `('pending','joined')` 行原子转为 `unknown`（绝不自动重放，也不破坏其他活跃进程的 `pending`/`joined`）。只有用户知情后以新 ID 发起新操作。删会后优先返回 404。
4. **提交**。再次检查运行态，短写事务中验证会议存在、未活动、集合版本、输入快照、来源及确认范围，比较预期版本并在匹配时写入（CAS），通过才执行 §3.3。删除返回 404，重新活动返回 `409 MEETING_ALREADY_ACTIVE`，其他冲突返回 409 并重新加载。对单项操作先检查目标存在性，再比较版本，重复 DELETE 仍返回 404。PATCH/DELETE 同样要求匹配版本，允许在模型等待期先提交，旧模型结果不得覆盖、补回或删除其改动。无实际修改时跳过 UPDATE，不触发编辑标记或版本递增。`replace_all` 由前端展示影响数量和版本，显式二次确认后提交 `confirm_replace=true` 及确认时版本，刷新后须重新确认。
5. **收尾**。在同一连接完成业务写入、版本推进、同一 `(meeting_id, run_id)` 关联的全部 `('pending','joined')` 请求终态（`'committed'` 或 `'failed'`）及应记用量。任何一步失败回滚全部业务写入。异步任务与锁仅在本机，无新增 WS 事件、常驻队列或外部任务服务。

### 3.5 用量与失败（D-6）

一次逻辑提取使用一个 `run_id`，按该 ID 确定唯一 `usage_records.id`，只由执行者为有实际消耗的运行记一条 `kind='llm'` 的汇总。汇总各窗和有实际用量的兼容重试。优先取合法上游 token 数，缺失时仅对实际处理的输入、输出按现行口径估算，不把建连失败或明确未处理的拒绝请求计为成功。使用 `usage.py:301-336` 的定价逻辑，避免直接串联会另开事务、随机生成 ID 的现有写入方法。Mock 保留估算 token，金额恒为零。会议 `source_mode` 与本次模型 `is_mock` 分开显示。

按 D-6，有效空结果也记录实际消耗。部分窗口已消耗后失败、取消或 CAS 冲突，原行动项不动，会议仍存在时以同一运行 ID 单独结算可确认的消耗及失败状态。无消耗不写记录。若数据库提交失败，保留未决状态并报告错误，只能幂等补记已知消耗，禁止重新调用模型补账。进程崩溃或不明扣费只标未知，不承诺与云端账单完全一致。会议已删则不补写、不重建。

## 4. 纪要、REST 与本机展示

### 4.1 受控模板（D-3、D-9）

注册表统一保存模板 ID、语义角色、有序标题、允许的变体、Map/Reduce 指令及 Mock 渲染器。下表按顺序生成 `## n. 标题`，新建且未指定模板时默认 `prd_review`。

| 模板 ID | 有序标题 | Action Items 位置 |
|---|---|---|
| `prd_review` | 会议信息、议题列表、核心结论、需求变更点、待确认问题、Action Items、风险与依赖 | 6 |
| `weekly_sync` | 会议信息、进展同步、关键结论、阻塞与风险、Action Items | 5 |
| `tech_design` | 会议信息、方案议题、架构与接口结论、风险与折中、待确认问题、Action Items | 6 |
| `brief_followup` | 一句话结论、关键决定、Action Items、待确认问题 | 3 |

- `summary.py:375-438` 的大小写、括号后缀、加粗、编号和冒号归一化按模板及语义角色匹配，消除 `num == "6"` 特判。生成结果归一化后要求数量、次序、层级逐一匹配。拒绝多余、缺失、重复、错序、空节和隐藏在代码围栏、四空格缩进代码、HTML 注释中的伪标题。保留历史允许的完整外层 Markdown 包裹处理及明确“暂无”正文。
- 覆盖 `summary.py:649-760` 的短会、长会和 Mock 三条路径。Map 负责提取阶段事实，校验非空及输入来源，Reduce 使用选定模板标题数并完整校验。保留 PRD 需求变更的出处约束，未提供的出处不得补造。失败保留旧纪要，不把严格生成校验套在用户自由编辑的 Markdown 上。

### 4.2 单版本状态机与独立数据源

| 当前纪要与操作 | 目标契约结果（G1-07；D-9，整改待终审） |
|---|---|
| 不存在，POST 无模板或合法指定模板 | 生成默认或指定模板。创建时比较“仍不存在”，首次版本为 1。 |
| 已存在，POST `force_regenerate=false` 或缺省 | 校验参数后先读缓存，即便指定另一合法模板也返回现有正文、真实模板及版本。零调用，不加入在途重生。非法模板始终 422。 |
| 已存在，明确强制重生 | 缺省沿用当前模板，显式指定才切换。展示目标模板与覆盖风险，二次确认绑定当前版本。取消不写入。成功原子更新正文、模板、来源与版本，不保留隐藏历史副本。 |
| GET / PUT | GET 返回当前版本。PUT 仅变更非空正文、更新时间和版本，保留生成来源及模板。无纪要 404。旧窗口提交过期版本 409，保留草稿，不报重生成功。 |

按 D-9，POST 覆盖和 PUT 均须校验版本，使用 `expected_revision`，强制重生覆盖另需 `confirm_overwrite=true`。仅 POST 首次创建可省略版本或传 0。**旧客户端无版本覆盖写入会返回 422 并受限**，D-9 A 已接受此限制，客户端须同步升级。本契约尚未实施，现行 v1.13.3 仍运行旧接口。**严格入参校验与冲突用量结算（`REV-H-06`）**：`SummaryGenerateRequest` 与 `SummaryUpdateRequest` 须改为 `extra="forbid"`，拒绝 `system_prompt` / `tools` 等非法额外字段。`POST /summary` 的 `upsert_summary` 与 `usage_records` 纳入同一事务；Map-Reduce 部分失败或 `409 SUMMARY_CONFLICT`（会议未删时）按已知消耗结算用量，删会后返 `404` 零补账。缺必要字段 422，版本竞争 `409 SUMMARY_CONFLICT`。仅相同会议、目标模板、操作意图及版本的生成可共享任务，异目标写入冲突返回 409。沿用 §3.4 的取消清理和提交前会议及输入复查。生成与 PUT 使用同一事务比较版本，PUT 先成功则在途生成不得覆盖。读模型、UPSERT、`_to_summary_response` 及 POST/GET/PUT 均显式传回真实字段，禁止用响应默认值掩盖漏传。

`summaries.content_md` 是纪要快照，结构化看板、待办汇总和待办导出只读 `action_items`。切模板、编辑、提取、勾选均不互相回写。原纪要导出、知识库沉淀与 MCP `get_summary` 保持各自原有数据源。24 号裁决与 CCR-025 规定的新工具仅可查询已保存的结构化行动项，禁止解析纪要兜底。

### 4.3 正式 REST 契约（G1-08，已同步 Contract 01/05；尚未实施）

以下相对路径统一加 `/api/v1`，后端仅监听 `127.0.0.1` 随机端口。以既有 `require_auth_token` 校验 `X-MC-Token`。除下载外返回 JSON，沿用 Contract 01 错误信封。新增操作模型严格校验，拒绝额外字段、越权字段、布尔与数值错型。既有纪要请求不透传任何用户指令或工具配置。

| 方法及路径 | 输入 | 成功响应 |
|---|---|---|
| `POST /meetings/{meeting_id}/summary` | 原可选 `force_regenerate`，新增可选 `template_id`、按 §4.2 使用的 `expected_revision/confirm_overwrite` | 200 SummaryResponse |
| `GET /meetings/{meeting_id}/summary` | 无 | 200 SummaryResponse |
| `PUT /meetings/{meeting_id}/summary` | `content_md, expected_revision` | 200 SummaryResponse |
| `GET /meetings/{meeting_id}/action-items` | 无 | 200 `{meeting_id, action_revision, items: ActionItem[]}` |
| `POST /meetings/{meeting_id}/action-items/extract` | `request_id, expected_revision`，`replace_mode` 缺省 `keep_edited`，仅 `replace_all` 需 `confirm_replace=true` | 200 `{meeting_id, action_revision, outcome, extracted_count, kept_count, is_mock, items: ActionItem[]}` |
| `POST /meetings/{meeting_id}/action-items` | `request_id, expected_revision, title`，可选 `owner_name, owner_speaker_id, due_text, priority, source_utterance_id` | 201 ActionItem |
| `GET /action-items` | 公共筛选和分页 | 200 `{items: ActionItemWithMeeting[], total}` |
| `GET /action-items/export` | 公共筛选及 `format=md` 或 `csv`，缺省 md | 200 附件，D-5 A，尚未实施 |
| `PATCH /action-items/{item_id}` | `expected_revision` 及至少一个可编辑字段 | 200 ActionItem |
| `DELETE /action-items/{item_id}` | Query 仅 `expected_revision` | 200 `{deleted: true, id, action_revision}` |

**字段和校验**

- `SummaryResponse` 保留 `meeting_id, content_md, model, provider, is_mock, used_map_reduce, created_at, updated_at`，新增必返 `template_id, revision`。未知 ID 不回落默认模板。
- `ActionItem` 返回字符串 `id, meeting_id, title, owner_name, due_text, priority, status, evidence_quote, evidence_status, origin, model, provider, created_at, updated_at`，可空字符串 `owner_speaker_id, source_utterance_id`，可空非负整数 `source_start_ms`，布尔 `edited_by_user, is_mock`，以及读取当时的整场 `action_revision`。**行动项 ID 生成（`REV-M-01`）**：使用独立 `f"act_{uuid.uuid4().hex}"`（32 位 hex，不复用 `service.py:77` 的 12 位 `_make_id`）。时间沿用 UTC ISO。`ActionItemWithMeeting` 再加 `meeting_title, started_at, source_mode`。同场列表按 `created_at ASC, id ASC` 排序。
- 创建与提取 POST 的 `request_id` 为每个操作新建的 UUID，原请求重发使用原 ID。`expected_revision` 为非负整数。`outcome` 取 `updated / unchanged / empty`。`items` 为提交后完整列表，`extracted_count` 为实际新增或实质更新的候选数，`kept_count` 为原样保留数，两者之和等于最终条数。响应顶层 `is_mock` 只指本次提取，每行保留实际来源。
- 手工新建固定 `origin=manual, edited_by_user=true, is_mock=false, provider=manual, model=""`，状态 open。**手工绑定原句派生（`REV-L-02`）**：手工 `POST /meetings/{id}/action-items` 携带 `source_utterance_id` 时，服务端派生 `evidence_quote` 取本句原文纯连续前缀（**≤ 400 字符、不拼 `...`**），空白原句拒收返 `422 VALIDATION_ERROR`，有效绑定后初始 `evidence_status='verified'`（仅代表原文已定位）。PATCH 只允许 `title, owner_name, owner_speaker_id, due_text, priority, status`。未传不变，显式 null 只允许清除可空关联，清空负责人 ID 时按提交的姓名或空串更新。绑定 ID 时姓名取本会记录，冲突拒绝。标题在领域层先做全 Unicode/控制空白 `.strip()`（因 SQLite `trim()` 仅去 ASCII `0x20`），去空白后 1–240 字符，姓名及期限各最多 120 字符。新建和变更按 §2.3 校验。所有行动项写操作仅允许已结束且非活动的会议。
- 公共筛选为 `meeting_id?`、`status=open / done / cancelled / all`（缺省 `open`）、`owner?`、`q?`。负责人按姓名快照匹配，关键词在标题、期限、会议名中作字面包含匹配，采用绑定参数并转义 `%`、`_` 及转义符本身。筛选文本去空白后为空视为省略，最多 120/240 字符。**不存在 `meeting_id` 口径（`REV-M-01`）**：`GET /action-items?meeting_id=<不存在>` 与 `GET /action-items/export?meeting_id=<不存在>` 均返回 `200` 空列表 / 空表头。列表 `limit=50`（1–200），`offset=0`（非负），`total` 为分页前总数。按 `updated_at DESC, id ASC` 排序。列表与导出使用同一筛选函数及读快照规则，导出全部匹配行，不接受分页参数（`GET /action-items/export` 与 `DELETE /action-items/{item_id}` 须显式检查 `request.query_params` 拒绝未允许的额外查询参数返 `422 VALIDATION_ERROR`，因 FastAPI 默认忽略未知 Query 参数）。**冻结导出上限 10,000 行**，超限返回 `422 VALIDATION_ERROR` 并提示缩小筛选，禁止静默截断。
- **静态导出路由与 `format` 校验（`REV-H-04`、`NEW-H-01`）**：因 `routes_v1enh.py:44-48` 在路由层通过 `Depends(require_auth_token)` 鉴权（而非 ASGI 中间件），且 `backend/app/core/errors.py:153-169` 的 `_handle_http_exception` 当前未透传 `exc.headers`，**严禁仅靠自定义 Starlette Path Converter 替代 405 处理**（否则未鉴权请求会在进入 `Depends(require_auth_token)` 前先触发 `405` 且丢失 `Allow: GET`）。必须在静态 `/api/v1/action-items/export`（动态路由 `/api/v1/action-items/{item_id}` 之前）显式注册带 `require_auth_token` 鉴权的非 `GET` 处理器（`methods=["POST", "PUT", "PATCH", "DELETE"]`，不拦截 CORS `OPTIONS`），在任何 payload/query 下均于鉴权后直返 `405 METHOD_NOT_ALLOWED` 并显式附 **`headers={"Allow": "GET"}`**，不得进入仓储；若任意路径抛出 `StarletteHTTPException`，`_handle_http_exception` 须在 `exc.headers` 非空时原样透传。`{item_id}` 上的 Path Converter（`^act_[0-9a-f]{32}$`）仅可作为可选二次格式约束，不可替代上述显式 405 处理器。`GET /action-items/export` 的 `format` 声明为 `str = Query(default="md")` 并在 service 校验返 `400 VALIDATION_ERROR`；**`400/422` 的 `message` 与 `details` 禁止回显用户输入原值**。

**错误矩阵**

| HTTP | 代码及触发 |
|---|---|
| 400 | 沿用 `service.py:360-371,411-420` 的 `VALIDATION_ERROR` 语义处理不支持的导出格式（`format: str` 由 service 校验且**禁回显输入原值**）。未配置模型为 `PROVIDER_NOT_CONFIGURED`。 |
| 401 / 405 | `UNAUTHORIZED` / `METHOD_NOT_ALLOWED`（静态 `/action-items/export` 非 GET 须附 `Allow: GET`）。 |
| 404 | 会议不存在或提交前已删 `MEETING_NOT_FOUND`，无纪要 `SUMMARY_NOT_FOUND`，无最终转写 `TRANSCRIPT_NOT_FOUND`。行动项不存在或重复 DELETE 为新增 `ACTION_ITEM_NOT_FOUND`。 |
| 409 | `MEETING_ALREADY_ACTIVE`。新增 `ACTION_ITEM_CONFLICT`、`SUMMARY_CONFLICT`，`details.reason` 冻结为以下 7 值枚举：`stale_revision \| stale_input \| already_processed \| inflight_conflict \| policy_conflict \| evidence_conflict \| replace_not_eligible`（`REV-M-01`）。 |
| 422 | `VALIDATION_ERROR`，含非法枚举、越界、空 PATCH、非法关联、漏确认、超 `20` 窗上限、超导出上限、空白原句绑定。**`message` 与 `details` 禁止回显用户输入原值**。 |
| 500 / 502 / 504 | 写入失败 `INTERNAL_ERROR`。协议、网络和超时按 §3.1 处理，禁止暴露原始正文及堆栈。 |

### 4.4 客户端、导出和隐私

1. `frontend/src/services/apiClient.ts:724-738` 当前只发送 `force_regenerate`。补齐请求体、类型、错误联合、鉴权和附件下载。历史页以服务端实际返回的会议、模板和版本驱动，区分缓存、生成成功和冲突。脏草稿切换前要求保存、明确放弃或取消。旧请求迟到不得污染其他会议。跨会跳转用待办携带的会议元数据及现有分页加载目标，不依赖首页 50 条。按本会 `GET /meetings/{meeting_id}/utterances` 加载、选 Tab、滚动并高亮真实 ID，缺失或已删时提示，不伪造跳转。
2. 按 D-5，短报只从当前已保存纪要的非行动章节和当前结构化未完成项本机组装一次。待核对项单列、模拟及回放来源明示，完成和取消项不再列入未完成。无结构化数据提示未提取或无待办，不猜测。草稿未保存、章节无法安全拆分时先提示，禁止拼接整份旧行动段造成重复。**彻底删除关键词阈值推测（`REV-H-06`）**：明确**彻底删除** `HistoryPage.tsx:926-941` 的关键词硬编码阈值推测分支（覆盖 `prd_review` 及全部 3 套非 PRD 模板）。剪贴板成功、拒绝和不可用给出真实反馈。全程不调 LLM 或 IM。
3. MD/CSV 仅本机生成，禁外部引用加载。两种格式采用相同字段白名单，按 D-5 只含会议名、会议日期、任务、负责人快照、截止原文、优先级、状态、原句时间、证据状态和数据来源标识。不导出引文正文、内部 ID 或请求信息。**MD 导出转义（`REV-H-04`）**：将单元格内换行转为空格并转义 `|`、`\`、`[`、`]`、`(`、`)`、`<`、`>`、`` ` ``，防止破坏表格或注入 HTML/链接。CSV 使用 UTF-8 BOM、`text/csv; charset=utf-8`、标准库 `csv.writer`、CRLF 记录分隔和规范字段引用，MD 为 `text/markdown; charset=utf-8`。**CSV 公式防护（`REV-H-04`）**：对每个不可信文本单元格（含会议名、姓名和期限）检查两种条件：原始值以 Tab/CR/LF 起始，或**跳过前导 Unicode 空白及 `Cc`/`Cf` 控制符（含 BOM 与零宽字符 `\u200b`）后**以 `= + - @` 之一开头，均在**原始值最前**加单引号。不得仅靠 CSV 引号。嵌入换行、逗号和双引号需解析回读验证。
4. 复用 `routes_v1enh.py:57-71`，文件名清理 CR/LF、路径和控制符，扩展名只取格式白名单。示例 `Content-Disposition: attachment; filename="action-items.csv"; filename*=UTF-8''%E5%BE%85%E5%8A%9E.csv`。在 `main.py:331-338` 对已有允许来源显式暴露 `Content-Disposition`，不放宽来源、方法和密钥策略。客户端仍保留安全备用名。
5. **三出口全状态码访问日志脱敏（`REV-H-04`、`NEW-L-02`）**：`main.py:403-408` 启用访问日志，现有 `core/logging.py:27-79` 不会自动清洗 `q/owner`。查询串剥离必须在 `SecretRedactingFilter` 中实现（统一覆盖 `stderr`、`DailyRotatingFileHandler`、`RecentErrorBufferHandler` 三处出口），对 `/api/v1/action-items`（含可选尾斜杠及 `/export`、`/{item_id}` 等子路径出现 `?` 时）的**全部 HTTP 状态码（含 `401/405/422/500`）**生效，覆盖 URL 编码、重复参数与错误路径。仅留必要 ID、计数、耗时和错误分类。禁止在日志、错误消息、请求回执和证据中写正文、密钥或上游回显。
6. **MCP 旧工具隔离（S10-A）**。`mcp/tools.py:36–62,230–250` 的原八工具保持 `mode=ro + query_only=ON`、显式列及原返回键。`get_summary` 可按上限返回原纪要中的行动段，`get_usage` 可返回原聚合。八工具禁止查询行动项、请求表或删除标记，禁止返回模板或内部版本、拼接看板内容。
7. **D-4 B 独立扩展（S10-B）**。按 24 号裁决及 [CCR-025 §6](CCR-025-mcp-readonly-action-items-draft.md#6-人工-cto-裁决记录)，`list_action_items` 默认关闭，满足准入条件并显式选择后只读已结束 live 会议的非模拟项。可跨会，默认查未完成，按状态和负责人筛选。十字段含负责人和截止原文，默认 20 条、最多请求 100 条，每页 JSON ≤ 4,000 字符。旧工具、REST、导出各自隔离。CCR-024 不授予 MCP 实现写入权。

### 4.5 模块与发布边界

业务规则及严格模型在 `domain/v1enh`，仓储在 `storage`，路由仅鉴权、解析与序列化。`main.py` 注入运行态回调，禁止跨领域导入、API 直连 SQLite、Provider 导入 API 及渲染层直接调用 Node/Electron。仅经现有本地 REST、浏览器能力或 `window.copilotBridge`。不增加第三方依赖、密钥存储面、监听地址、WS 事件或桌面常驻进程。

**桌面核心发布与开关策略（方案 A，2026-12-25 人工 CTO 确认，`REV-M-04`）**：桌面核心能力在后续隔离专题分支完成核心全量验收（S1～S6、S8、S9、S10-A、S11～S13）后再整体合入 `develop`，**不新增桌面运行期开关或新环境变量**；未验收代码不合入 `develop`、不打入生产包。既有纪要行为保持可用，v8 迁移与生产启用须另获批准。

## 5. 回滚与放行（G1-10）

- **升级前**。在授权的离线副本上先演练。实际升级时停止相关写者，识别外部 MCP 读者，使用 SQLite 在线备份 API 或停写并完成 WAL 检查点后的完整一致副本。验证 `integrity_check`、`foreign_key_check`、版本、行数及关键快照可恢复，失败不迁移。副本按本地敏感数据管理，禁止只复制正在写入的主文件。已同步修订 [部署 Runbook](../../docs/09-deployment/01-上线部署Runbook-v1.0.md) §7，彻底替代“直接安装旧版本即可回滚”的笼统描述。
- **业务降级**。如有获准的 MCP 扩展，先按 CCR-025 §5 停用并复验八工具，再关闭新入口和写入，排空在途任务并另存 v8 一致副本。按 FE-001 → BE-003 → BE-002 → BE-001 逆依赖撤回，保留必要的 v8 兼容读写保护。不得让仍依赖新 Provider 的版本单独失去该方法。**不自动删除新增表或列，不自动覆盖现有数据库。**
- **兼容边界**。v7 的 `database.py:494-501` 只补版本行，`v1enh_repo.py:157-167,214-280` 按已知列读取可忽略新列，但旧 UPSERT 会把七节正文写入短报且保留旧模板，旧 PUT 不推进版本。旧安装包也无法自行执行 v8 写保护。**未经兼容验证的旧版本不得写入 v8；无安全兼容版本时停止写入。** 裸 v7 读写只在隔离副本做反例。重新升级核验版本、模板、正文及人工状态，异常隔离，禁止猜测修复。
- **灾难恢复**。物理恢复升级前副本会丢失之后的新增、编辑和删除，可能恢复用户已删内容。列出差异和时间窗，取得明确恢复授权后才执行，保留可逆副本，复核隐私及数据一致性。禁止清空用户目录或自动覆盖当前主库。

## 6. 人工 CTO 裁决记录

**2026-12-25 · 人工 CTO · OD-044 CLOSED · D-4 选 B，其余全部选 A · 暂不授权开工。** A、B 列保留原备选含义，仅“选择”列生效。D-4 B 的后续裁决已独立登记为 OD-045 CLOSED，M-1～M-4 全部选 A。

| 编号 | 选择 | 裁决事项 | A 方案 | B 方案及影响 | 关键验收 |
|---|---|---|---|---|---|
| D-1 | A | 独立待办及本地存储范围 | 同意第五个详情 Tab、跨会待办、手工 CRUD 与 v8。批准 §2 的模板、版本、请求去重及 D-7 允许的删除标记，随会清除 | 维持 Markdown 和现行 Schema，撤下依赖结构化存储的功能，模板持久化另审 | S1、S4、S5、S13 |
| D-2 | A | 提取与纪要生成的依赖 | 独立 POST，互不阻塞，分别处理失败 | 同步串联，须重新评估时延、事务与失败影响 | S2、S4、S11 |
| D-3 | A | 内置模板范围 | 四套，PRD 为首次默认，按语义校验，保留 19 号禁令 | 先做 PRD 和短报两套，其他 ID 不接受 | S6、S12 |
| D-4 | B | MCP 暴露范围 | 严守现有 8 工具和原返回键，不开放新增业务表 | 另立增量裁决和独立 CCR 审议 MCP 只读行动项查询，当前不实施，不给旧工具扩权 | S10-A、S10-B |
| D-5 | A | 新增待办导出及本机短报 | 明确扩展 20 号的导出类别，按 §4.4 字段白名单导出全部匹配行，短报只在本机复制 | 保留现有二类导出，待办导出及短报暂缓 | S5、S8、S12 |
| D-6 | A | 触发、隐私告知与计费 | 仅用户主动提取，明确发送数据、额外费用，按 §3.5 汇总已知消耗 | 另审自动触发的同意方式、默认关闭、去重与成本上限，未批准不触发 | S2、S9、S11 |
| D-7 | A | 删除后重提取及全部替换 | 普通提取防同键复活，最小删除标记保留至删会或有效全替换。版本绑定二次确认，合法空结果不删旧项 | 不保留标记，明确告知后续可能再出现，另定空结果与全替换策略 | S2、S4、S5 |
| D-8 | A | 证据等级和责任人 | 已定位仅代表可核对原文，不能证明承诺。歧义待核对，缺依据不指派 | 所有 AI 候选统一待核对，另审是否需要人工确认流程 | S3、S12 |
| D-9 | A | 模板覆盖及旧写入兼容 | 每会一个当前版本，强制重生确认，版本化 PUT。明确接受旧无版本覆盖写入受限及客户端同步升级 | 暂停覆盖式切换，先解决旧客户端迁移。多版本留存需另立范围 | S4、S6、S8、S13 |
| D-10 | A | 排期与发布范围 | 认可会后执行优先，OD-031/032/035/041/042 保持 OPEN。OPS-001 独立放行或顺延 | 按 WORK_STATE 原优先级重排，重审本波范围与资源 | S7、计划 §2、§4 |

**例外与影响**。D-4 只批准另立裁决和 CCR，后续 24 号已确定只读查询规则。现行八工具不扩权。D-9 接受旧写入受限。D-10 保留五个 OPEN 项，OPS 独立。D-1、D-7、D-9 影响 Schema，D-2、D-3、D-5、D-6、D-8 与版本写入涉及 Contract 01/05、客户端及验收矩阵，技术契约审签见 §7。**开工授权尚未取得。**

## 7. 技术契约批准与复审整改记录（2026-12-25，G1-01～G1-10 & G1-DOC）

**当前状态：`技术契约已按复审整改待终审`（原 2026-12-25 CTO 批准基线已按独立复审结论完成全部整改；未授权业务开发、迁移、合并、生产启用或发布）。**

| 审批项 | 批准与复审整改内容 | 落文位置 |
|---|---|---|
| G1-01 | Schema v8 增量结构（3 列 3 表 **7 个显式索引**，含 `action_item_requests` `state` 含 `'joined'` 与活跃提取部分唯一索引）与 `isolation_level=None` + 唯一 `BEGIN IMMEDIATE` 事务幂等迁移（`REV-B-02`、`NEW-B-01`、`REV-H-01`、`REV-H-02`、`REV-L-01`） | 本文 §2.1–2.2、[03-database §4.3](../../docs/03-database/README.md#43-schema-v8wave-22-目标契约ccr-024技术契约已按复审整改待终审--未实施) |
| G1-02 | 10 个行动项一致性/版本号保护触发器的有限例外（`trim(evidence_quote)`、失效触发器刷新 `updated_at`、明文禁泛化）与 4 步重聚类恢复顺序（`REV-H-02`、`REV-M-05`） | 本文 §2.2、§2.4、[03-database §4](../../docs/03-database/README.md#4-初始化与迁移约定)、[08-engineering §7](../../docs/08-engineering/README.md#7-契约变更流程ccr) |
| G1-03 | `action_item_requests` 主从态（leader `'pending'` / 同进程 joiner `'joined'`）、进程租约（15–30s 续租 / ≤300s / 仅过期或确认本机旧实例退出时原子将 `('pending','joined')` 转 `unknown`）、DB 部分唯一索引互斥、输入快照含 `(speaker_id, name)`、`PATCH` 不调 LLM 降标、`keep_edited` / `replace_all` 人工保护及删除标记防复活（`REV-B-02`、`NEW-B-01`、`REV-H-05`） | 本文 §3.3–3.4、[Contract 05 §1.7.3](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) |
| G1-04 | LLM 非流式 `complete_chat_response` / `LLMCompletionResponse`、严禁 `RemoteProtocolError` 重放（仅建连前错误重试）、`min(60s, remaining_total_300s)` 与每窗前检查总预算 `504`、单次去 `response_format` 兼容重试（`REV-H-03`） | 本文 §3.1、[Contract 01 §3.5](../../docs/04-api/01-Local-Core-Contract-v0.1.md#35-服务连通性测试)、[Contract 05 §1.7.1](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) |
| G1-05 | 6,000 字分窗、**20 窗上限**（超限 422、调用前告知预估窗数）、100 项/256 KiB 上限、严格 JSON v1 校验、`task_span` 出现 ≠ 1 降标清三字段、连续子串 ≤400 字不拼 `...`（`REV-H-05`） | 本文 §3.2–3.3、[Contract 05 §1.7.2](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) |
| G1-06 | `run_id` 唯一单条用量结算、`POST /summary` 同事务记账与部分失败/`409` 结算已知消耗、删会 `404` 零补账、崩溃 `unknown`（`REV-H-06`） | 本文 §3.5、§4.2、[Contract 05 §1.4](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md#14-本地用量与费用估算prd-9-成本--wave-14-17-号增量裁决) |
| G1-07 | 四套内置模板、标题归一化、`SummaryGenerateRequest`/`SummaryUpdateRequest` `extra="forbid"`、版本保护与旧无版本覆盖 422 限制、彻底删除 `HistoryPage.tsx:926-941`（`REV-H-06`） | 本文 §4.1–4.2、§4.4、[Contract 05 §1.1 & §3.1](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) |
| G1-08 | 新增 7 个行动项 REST 接口、`act_<32-hex>` ID、静态 `/export` 非 GET 返 `405`（附 `Allow: GET`）、`format: str` 返 `400` 禁回显原值、7 值 `details.reason` 枚举、不存在 `meeting_id` 返 `200` 空、手工原句纯前缀 ≤400 字（`REV-H-04`、`REV-M-01`、`REV-L-02`） | 本文 §4.3、[Contract 01 §2.3](../../docs/04-api/01-Local-Core-Contract-v0.1.md#23-m1-标准错误码)、[Contract 05 §3.5–3.6](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) |
| G1-09 | 本机 MD/CSV 导出（10,000 行上限、跳过 Unicode 空白与 `Cc`/`Cf` 含 BOM/`\u200b` 公式防护、MD 换行转空格并转义 `|\[]()<>` 与反引号）、剪贴板短报去重、`SecretRedactingFilter` 三出口全状态码剥离查询串（`REV-H-04`） | 本文 §4.4、[Contract 01 §1](../../docs/04-api/01-Local-Core-Contract-v0.1.md#1-进程启动与发现约定electron--python)、[Contract 05 §1.7.4](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) |
| G1-10 | 方案 A（隔离专题分支全量验收后整体合入 `develop`，不新增桌面运行期开关）、Runbook §3 日志更正与 §7 v8 WAL 一致性备份/禁旧版盲写/灾难恢复二次授权（`REV-M-03`、`REV-M-04`） | 本文 §4.5、§5、[上线部署 Runbook §3 & §7 & §10](../../docs/09-deployment/01-上线部署Runbook-v1.0.md#7-升级与回滚) |
| G1-DOC | 限定保护基线同步与核心 7 张 Issue 卡建卡（`REV-B-01`）：`03-database/README.md`、`Contract 01`（GOV-001 段）、`Contract 05`、`UI v1.2`、`07-testing/README.md`（S1～S13 含 S10-A）、`08-engineering/README.md`、`Runbook v1.0` 及 `planning/issues/wave-22/M22-{GOV-001,BE-001,BE-002,BE-003,FE-001,OPS-001,QA-001}.md` | 见 [GOV_001_002_REWORK_SUMMARY.md](../progress/2026-12-25/wave-22/GOV_001_002_REWORK_SUMMARY.md) |

**六种状态边界**：文档完成（复审整改待终审） / 技术契约批准（待下一轮独立对抗式复审后报 CTO 终审） / 代码实施（未开工） / 测试通过（全部 `NOT_EXECUTED`） / 生产启用（未授权） / 正式发布（未授权）。

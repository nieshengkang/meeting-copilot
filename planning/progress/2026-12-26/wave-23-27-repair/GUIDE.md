# Wave 23～27 本地候选使用和回退

2026-12-26 · [裁决与边界](../../../ccr/CCR-028-wave23-27-remediation.md) · [评审](REVIEW.md) · [门禁](GATES.md)

## 两个交付单元

| 源码包 | 基线 | 独立验收范围 |
|---|---|---|
| `Wave23.zip` | `b35d638bb39d6b5257d3319b2ac7a5750c1d4668` | 常规解释、查历史、纪要、计量、删会和双窗兼容。即使以 review 模式构建也没有会后候选。 |
| `Wave24-27.zip` | 应用第一包后的 `c431167be7aff8094ee0bdc16f3491b4418a0efd` | 只增加会后历史页评审、本地规则和 MCP 提示。普通生产构建不展示评审入口。 |

两个压缩包与相邻的 `.sha256` 校验文件位于工作区 `tools/eval/out/w23-27-repair/`。均为源码补丁，不含可安装程序、业务数据库、凭据、依赖缓存或用户录音。每包的 manifest 列出目标相对于最初基线的全部路径，第二包的补丁只包含第二阶段自身差量。包中上一轮状态快照、原有数量及使用说明仅作追溯，当前边界以本次记录为准。

在空白独立副本执行下列操作。先解压到工作树外，核对完整 ZIP 摘要及包内补丁 SHA-256，确保当前索引和工作树无待保留改动。`$p1`、`$p2` 分别为两份解压补丁的绝对路径。

~~~powershell
git read-tree b35d638bb39d6b5257d3319b2ac7a5750c1d4668
git apply --cached --check --whitespace=error-all $p1
git apply --cached --whitespace=error-all $p1
git write-tree
~~~

仅验证第一包就在空工作目录执行 `git checkout-index --all`。验证第二包另建空白副本，重做上面步骤并先核对首包树，再继续。

~~~powershell
git apply --cached --check --whitespace=error-all $p2
git apply --cached --whitespace=error-all $p2
git write-tree
git diff --cached --check HEAD
git checkout-index --all
~~~

第二包目标树为 `223bb653f45bcdb74c1e7ea13266881153c2a98a`。树 ID 用于核对内容。两个包都没有发布标签。常规安装包应从第一包的干净副本重建前后端，分别清理构建缓存，禁止复用含会后候选的 dist。合并树普通模式只核验入口关闭和评审懒加载块未生成。Vite 源码映射可能携带条件源码，PyInstaller 收集 app 模块时也可能打入未启用的 review_mcp，安装包内容需另行验收。

## 历史页评审

用 `npm --prefix frontend run build:renderer -- --mode review` 构建隔离候选。历史会议中切到需求评审，选择一场主会议、可选早期会议与主动选择的对照版本，跨会需输入主题。多个关键词按空格分隔，要求在同一条有效表述中全部出现，英文按标识符匹配。无命中请调整主题。预算、请求超时或来源失效会明确中止，不能把未能完成分析解释成“没有变化”。

在需求对照中看旧值、原话、业务缺口与风险。决策追踪区分决定、改动、撤回和未决问题。研发与测试只给检查建议、条件和草稿，未扫描工程、执行测试或提交待办。会前提纲来自本次选定的资料，关闭后不保存。原文预览和复制前复读来源，已删或换版不得继续。复制是用户主动动作，复制后由系统剪贴板管理。

## MCP 独立候选

仅在可信本机 MCP 客户端中单独配置工作目录 `backend`、已有数据库的 `MC_DATA_DIR` 及命令 `python -m app.review_mcp --enable-review`。不传开关则无提示。标准入口 `python -m app.mcp_server` 不变。**八个原工具仍能独立读取其获准数据，包括转写和纪要。** 预览门槛只保护两个新提示。请勿将进程接给不可信客户端。

1. 调用 `prompts/list` 可见 `prepare_meeting` 和 `trace_requirement`。只提供 `keyword` 时，查最近 20 条记录中符合已结束、live、非模拟纪要和有效时间的场次。只返回行号、时间、会议 ID 与覆盖提示，不返回原文。
2. 指定 1～8 个会议 ID 后只在所选范围内找线索。每份检索前 4,000 字内首个匹配的安全正文行，每行至多 240 字。`more_lines` 提示还有后文，`source_clipped` 提示可能截断，`truncated` 表示响应预算省略条目。能关联的相邻修订一起预览，不能确定归属或原文可能被截断则仅给出处。不能据此认定最终决议。
3. 以下为示意请求。仅当有合格原文且本机预览不超过 1,400 字时，显式选会的返回才包含 `preview_id`。在同一进程用相同参数追加该凭证，触发 Windows 本机确认。默认拒绝。凭证一次性、120 秒有效，新请求会替代旧预览。拒绝、换范围、超时、来源变化和无法确认均不提供摘录。确认后交给客户端，客户端可能转发其他服务。

~~~json
{"jsonrpc":"2.0","id":1,"method":"prompts/get","params":{"name":"trace_requirement","arguments":{"keyword":"退款 上限","meeting_ids":"mtg_example1,mtg_example2"}}}
~~~

## 回退

- 会后候选独立停用。退出评审、停掉候选 stdio 进程、恢复普通构建。需要移除增量时回到已核验的第一包。不迁移数据。
- 普通 Wave 23 回退须停止新投递，成套回退后端、前端和两窗桥接版本。旧版本缺少本轮防护，不能启用未核验降级。已送达的模型请求、已复制内容和既有费用无法撤回。保留历史问答和人工纪要。
- 本地签收不构成 S14、真实客户端、真机确认框、安装包、启用、合入或发布许可。J4 仅有[待审草案](../../../ccr/CCR-029-confirmed-memory-draft.md)，无迁移或写入口。

# M21-FE-007 数据发送范围核对矩阵（逐项）

- 日期：2026-12-22 · 任务：M21-FE-007「明确云端数据发送范围」· 证据类型：静态源码字段核对（`REAL` source ↔ UI 文案；未做真实网络抓包）
- 核对基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`
- 说明：以下「实际请求字段」列逐项对照当前代码中构造的 prompt/请求输入；我们的 UI 文案 `buildDataSendScopeRows()`（`frontend/src/components/meeting/PrivacyConsentModal.tsx:222`）逐项使用同一类别与内容。

| 类别 | 触发点 | 实际请求字段 / 内容（源码） | 接收方 | UI 文案落点 |
|---|---|---|---|---:|
| 音频流 | 开始/恢复实时监听，双路 PCM 帧 | 16 kHz / 16 bit / 单声道 PCM、40 ms 帧；`ingest_pcm_frame` 逐帧送当前 ASR 会话（`backend/app/domain/realtime/service.py:1098` 及 `asr_provider.create_session(... hotwords=...)` 1303-1310） | 当前语音识别服务（`settings.asr.provider`；`mock` 为本地模拟） | `privacy-send-scope-audio-stream`「音频流」；`kb-import-scope-card` / 帮助中心全表同列 |
| 热词 | `settings.asr.hotwords_enabled=true` 时开会建连 | 最多 100 词、单条 2–32 字：① 启用术语表词条 ② 会议标题 ③ 关联启用知识库文档名/`heading_path`；**绝不读取 `kb_chunks.content`**（`backend/app/domain/v1enh/service.py:655-689`；`backend/app/domain/realtime/service.py:1253-1282`） | 当前语音识别服务（仅 ASR） | `privacy-send-scope-hotwords`「热词」：热词增强开启/关闭两态；明确「此链路不发送文档正文」而非全链路 |
| 文档分块 | 上传（`kb/service.py:743-744`）、重建索引（595-596）、重新解析（919-920）；检索测试查询文本（1081） | `_embed_input_for_chunk(heading_path, content)`（120-121）→ `provider.embed_texts(embed_inputs)`：每块正文全文（含章节路径/表格复写表头）；查询文本 | 当前 Embedding 服务（`settings.embedding.provider/base_url`） | `privacy-send-scope-document-chunks`「文档分块」；`kb-import-scope-card` / 首次导入对话框；`settings-send-scope-document-chunks` |
| 问题 | 会中追问 `ask_question` | `asker.py:68-74`：`会议主题`、`所在段原文`、`划词选中内容`、`会议滚动上下文`、`知识库检索结果`、`用户追问`（`question`） | 当前解释大模型（`settings.llm.primary_profile_id`） | `privacy-send-scope-questions`「问题」；`settings-send-scope-questions` |
| 证据 | 解释 / 追问的 RAG 检索命中 | `build_prompt_kb_block`（`backend/app/domain/explain/evidence.py:1054`）→ `知识库检索结果`（`explainer.py:324`、`asker.py:73`）：命中的文档名/版本/章节路径/原文摘录/`[#编号]` | 当前解释大模型 | `privacy-send-scope-evidence`「证据」 |
| 转写 / 阶段摘要 | 解释 / 生成纪要（含 Map-Reduce） | 解释：`当前发言原文`（`explainer.py:325`）、`前序上下文`（323）、`build_rolling_context`（178-218，最近 3 段原文 + 更早段摘要 ~600 字）、说话人/会议主题/详略；纪要：`summary.py:468` 阶段发言记录、`summary.py:514-518` `会议记录/阶段摘要` 与会议主题/开始时间/时长/未答推荐问题；`_collect_window_items` 全量转写 | 当前解释大模型 | `privacy-send-scope-transcript-stage-summary`「转写 / 阶段摘要」 |
| 术语抽取 | 术语表「自动抽取」（`POST /api/v1/kbs/{id}/terms/extract`） | `glossary.py:206-225`：`[chunk_id] 《doc_name › heading_path》` + `content[:500]` 片段，总预算 6000 字 → LLM；`extract_terms_with_llm` | 当前解释大模型 | `privacy-send-scope-term-extraction`「术语抽取」；`kb-import-scope-card` |

## 当前服务配置 → 目标 label 规则（`PrivacyConsentModal.tsx:48-220`）

- `mock` → 「演示模式（本地模拟，不外发）」
- 回环地址（`localhost` / `127.*` / `::1` / `0.0.0.0`）→ 「本机服务 · host」
- 已知云厂商域名（dashscope.aliyuncs.com / api.deepseek.com / generativelanguage.googleapis.com）及云 ASR provider → 「云端」
- 其它用户填写的 Base URL → 「自定义地址 · host」（不冒充本地/云端）
- host 只取 `URL.hostname` + port；**不渲染 username/password/query**（隐私凭据读取自 URL 时被剥离）
- 总配置分类：cloud/local/mixed/custom/mock/unset。

## 本地保存 vs 外部处理

- 「转写记录、声纹特征与知识库文件保存在本机，不做云端同步或多人共享」是存储事实（SSOT §4.5 本地存储）；**不等于**处理都在本地。
- 每个 UI 面板写明「本地保存不等于本地处理」，并指向当前服务配置目标；不存在「仅本机处理」或「只发送识别片段」的旧承诺。

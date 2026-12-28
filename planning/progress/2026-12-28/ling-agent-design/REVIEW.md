# 小聆 Wave 23 评审助手扩展设计复核

2026-12-28 · 工作树 feat/wave23-agent-trust-core · 设计评审用

[效果图与交互总览](../../../../design-system/meeting-copilot/ling-agent/index.html)　·　[使用说明](../../../../design-system/meeting-copilot/ling-agent/README.md)　·　[单文件原型](../../../../design-system/meeting-copilot/ling-agent/Ling-Agent.html)　·　[完整包](../../../../design-system/meeting-copilot/ling-agent.zip)

## 范围和证据

- 依据用户指定的 [Wave 23 原型](../../../../design-system/meeting-copilot/ling-wave23/index.html)。源目录保持原状，新增平行的 ling-agent 设计目录与交付包。未改正式前后端、音频、配置、依赖、接口、Schema、记忆权限、模型调用或项目台账。
- 在 Edge 无头浏览器和 Playwright 中用合成数据验证。独立原型在 1440 × 900、960 × 640 检查，内嵌单文件版在 1280 × 760 检查。17 场景 × 3 档共 51 项，场景就绪、图片解码、主体横向溢出与页面错误检查通过。装饰性伪元素、比例尺端点和溢出的连接箭头不计入主体宽度。小窗口内容区允许滚动。17 张画面按 2 倍像素比导出。
- 交互覆盖会前勾选、会中发言定位、散会前核对与结束二次确认、会议后进入核查、切换材料、编辑建议、反例、待确认提纲、用例筛选、模拟文件、交接编辑与复制前预览、业务复习与深浅切换。没有写入实际剪贴板。
- 单文件离线模式对照 2 版修订稿 × 3 种订单 × 3 种支付状态 × 7 个时点共 126 个模拟期望结果。0、14、15、18、29、30、35 分钟覆盖两个边界。本轮脚本没有 HTTP、WebSocket 请求或页面错误。所有结果仅证明演示逻辑。
- 本机 18923 的静态页面已核对。总览在 1440、960、390、320 像素宽度均无页面横向溢出，分类、搜索和场景跳转正常。桌面交互原型面向 Windows 桌面尺寸。
- 架构门禁 `python -X utf8 tools/check-architecture.py` 5/5，0 跳过。未运行产品全量前后端测试、云端、真实音频、受管迁移或发布验收。

## 框架建议

[LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) 适合先验证会后 PRD 三方核查。仅跑本地进程内的合成资料，保留原有 Provider、网络策略与证据判定。建议用内存检查点处理[人工复核](https://docs.langchain.com/oss/python/langgraph/interrupts)，不连托管服务。中断后重入的节点应可安全重复执行。源版本改变即废弃旧结果，恢复前重新核验。评估时同一组用例也跑原有方案，对照耗时、错误引用、错误销案和打包影响。

[Pydantic AI](https://ai.pydantic.dev/agents/) 可用于单任务结构化输出。[OpenAI Agents SDK](https://openai.github.io/openai-agents-python/models/) 可评估工具协作，须先核对 [Tracing](https://openai.github.io/openai-agents-python/tracing/) 并关闭外部追踪。当前 [非流式兼容接口](../../../../backend/app/providers/openai_compat.py#L865) 仅透传 role 和 content，工具调用回合需要单独适配。引入框架、真实模型调用、持久化或新增工具均须独立审查。未安装这些框架，未做 Windows 冻结包兼容性验证。

移除设计目录和压缩包即可撤回预览，不涉及业务数据回滚。

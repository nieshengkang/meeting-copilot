# Wave29.5 · 离线桌面原型检查

2026-12-29　·　[原型入口](../../../../design-system/meeting-copilot/ling-wave29-5/index.html)　·　[评审路径与截图](../../../../design-system/meeting-copilot/ling-wave29-5/README.md)　·　[立项范围](REGISTRATION.md)

**结论仅适用于设计预览。** HTML 中的交互使用合成材料及本页内存状态。产品 32 项保持 NOT_EXECUTED。未运行 Meeting Copilot、FastAPI、Electron、候选包、产品测试、真实库、设备或外部模型。

## 一　检查环境与复现

使用 Windows 本机 Python 3.13、Playwright 和 Edge 159.0.4402.78。以 `python -X utf8 -` 运行内存检查，浏览器参数为 `channel="msedge", headless=True`，独立上下文设置 `offline=True, reduced_motion="reduce"`。无应用构建或产品脚本。单文件复制到空临时目录后独立打开，记录 pageerror 和外部请求。运行中 0 个脚本异常、0 个 HTTP、HTTPS 或 WebSocket 请求。未做 Windows 物理屏幕缩放或原生壳层验证。

从仓库根目录在 PowerShell 中可复看关键状态。

```powershell
$prototype = (Resolve-Path -LiteralPath 'design-system/meeting-copilot/ling-wave29-5/index.html').Path
Start-Process -FilePath $prototype
```

在 Edge 中按原型左栏逐项打开。平常使用 1440 × 900，窄窗可调至 960 × 640。也可直接打开附带截图。无数据写入，刷新或“重置场景”即可复原。

## 二　操作映射与观察

| 参考入口及约束 | 原型操作 | 观察结果 |
|---|---|---|
| AuditView · 条款选择、原文定位 | 选第 1 条，分别打开两版 PRD 和会议原话，按 Esc | 两个时间点一起呈现。弹窗关闭后焦点回到触发按钮 |
| AuditView · 等待与保留 | 筛待核，跳至第 7 条，保留。另在单条 7、120 场景用 Enter | 常规保留两条，独立样本各保留一条，均未转为确认 |
| MaterialPicker / AuditFlow · 切换材料 | v3 → 重新选材 → v4 → 开始核查，再看第 4 条 | 切换时旧证据撤下。模拟旧回复迟到后仍为 v4。时序仍缺乏明确约定 |
| AuditFlow · 暂停、取消、过期 | 分别在保留中与核查中取消。另选等待已过期，重选并发起 | 取消后无旧结果回填，过期页无旧证据。重新核查后才显示结果 |
| PrepareFlow · 选择与发言守卫 | 0 项跳过、6 项确认、模拟第 7 项、切换个人发言选项 | 0 项确认不可用，6 项可继续，越界提示保留原选择。个人发言默认关闭 |
| Workspace · 候选开关与正常流程 | 未启用时进入常规会议示例。切场景、切主题、折叠侧栏、打开说明 | 无核查数据、无录音。旧轮模拟回复不会覆盖新场景。无效场景能重置 |

## 三　布局记录

7 个场景 × 浅色、深色 × 6 个 CSS 视口（1920×1080、1440×900、1280×760、1152×720、960×640、854×507）共 84 组。自动检查文档、壳层、内容面板、按钮、工具栏和标题的横向溢出，以及非滚动区的垂直遮挡。修正首屏选中第 7 条导致第 1 条状态滚出的问题后复测，未发现以上异常。1440×900 与 960×640 默认核查三栏均完整可见，854×507 作为额外压力样本使用分区滚动。截图由浏览器实际渲染导出。

只有设计稿检查，不对业务并发、真实 120 秒截止、用户材料授权、打包能力或 M29-QA-002 作判断。

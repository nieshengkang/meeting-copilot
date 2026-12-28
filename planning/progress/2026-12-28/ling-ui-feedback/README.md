# 小聆 UI 对齐第三轮 · 2026-12-28

基于 develop 70af32c，在 feat/ling-ui-feedback 本地工作树实施。仅前端呈现、通知和相关测试。未改 API、WS、Schema、业务开关、录音控制或安装包。

[交互式截图对照](file:///C:/Users/Lenovo/.codex/artifacts/visual-ab/meeting-copilot/20261228T081029Z/index.html) · [逐场景结论](file:///C:/Users/Lenovo/.codex/artifacts/visual-ab/meeting-copilot/20261228T081029Z/report.md) · [证据清单](file:///C:/Users/Lenovo/.codex/artifacts/visual-ab/meeting-copilot/20261228T081029Z/manifest.json)

## 范围和结论

两处 Toaster 统一成 LingToaster。主窗底部居中，普通提示 2550ms，纪要查看 7000ms。未命名时省略标题，长标题仅在界面提示中缩短，跳转始终沿用会议 ID。保存、标疑、选库和同场纪要更新使用稳定 ID，独立事件允许并存，避免丢失可操作提示。收起胶囊独立适配左侧空间，保留防共享和右侧控制。统一高频提示语，保留服务错误、费用和数据披露。调整会议、知识库、历史、设置、用量、悬浮窗布局。

Edge 合成数据和启动页截图，40 组同尺寸配对，1 个配置同步状态没有同状态原型。与上次相同原型哈希的 38 组中，35 组差异下降，3 组持平。新增浅暗纪要提示在 1440×900 下均为 250×45.6875 CSS px，距底 46px。两种主题点击进入历史页。补测配置欢迎、长标题、失败、浮窗及胶囊。胶囊对暂停、展开、返回做 Playwright trial 点击。41 项报告导航、80 张配对截图哈希验证通过。截图使用本机离线样例，未调用云端、未实录或验证 Windows 系统通知，未重新打包。

严格 1:1 未通过。保留四处结构或流程差异：首次监听完整披露、胶囊防共享与暂停、会中勾选即时选库、后台纪要非阻塞。其余配对仍有局部文字、数据或视觉差异。第 34 项仅记录实现。无功能授权变更。回退仅需撤销本分支本轮前端实现与对应测试。

## 验证

在独立工作树执行，日志在上方本机证据目录。
- `python -X utf8 tools/check-architecture.py` 5/5。
- `../meeting-copilot/backend/.venv/Scripts/python.exe -X utf8 -m pytest backend/tests -q` 1664 通过，Starlette 弃用警告 1 条。
- `npm --prefix frontend run typecheck` 通过。初次发现未使用解构变量，已移除。
- `npm --prefix frontend test -- --maxWorkers=4 --testTimeout=30000` 95 文件 1168 通过。第一轮与长标题调整并行，旧结果一条不通过，重跑全套通过。
- `npm --prefix frontend run build` 通过，Vite 大块警告保留。
- `git diff --check` 通过。

截图脚本 all.py、notice.py、extra.py、capsule.py，差异计算 compare.py，生成报告 report.py，校验 check.py。使用已有 frontend/node_modules 目录联接和开发机 Python 虚拟环境。上一轮原型文件参照 20261228T054009Z。

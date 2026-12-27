# 小聆产品介绍与帮助中心核查

[打开明暗模式实拍对照](index.html)　·　[桌面结果](electron-results.txt)　·　[复现用例](guide-smoke.cjs)

2026-12-27 从 origin 重新获取 develop，核对提交 `3b8d9643e894f2faa8d83b66344ba3148fe7db14`。小聆分支 `feat/wave23-ling-desktop-ui` 在 `1c35952` 的基础上提交 `34c29cb`。仅移植产品介绍、说明和相应入口，保留当前分支的品牌、版本号、后端与功能开关。已安装的 1.15.0 客户端与该分支的 1.14.1 开发构建是不同程序，未覆盖安装。

## 核查范围

主智能体负责逐页对比、实现与 Windows 验证。三名子智能体分别核查入口和内容、首次引导和设置、全局快捷键和隐私。以下各项对应本次发现与复测。

| 用户路径 | 变更及核查 |
| --- | --- |
| F1 → 产品导览 | 替换旧版六张 SVG 的运行时引用。使用随主题变化的操作示例，包含设备准备、会中三栏、知识库、监听确认、查证原文、纪要与行动项。旧 SVG 留在仓库供历史清单验证，运行包未引用。 |
| 版本更新与重看 | 保留升级提示。首次通过帮助或导航进入设置不会连弹。结束会议后自动返回与手动重看使用不同提示。会中隐藏无效的欢迎页重看入口。 |
| Ctrl+K、F1、方向键 | 可检索“产品介绍”“小聆”，帮助重开回到导览。导览期间不叠加命令和帮助弹窗，保留跨页 Ctrl+Shift+M。 |
| 快捷键与系统设置 | 补充 6 组默认全局快捷键和应用内组合。连接桌面接口前或读取失败时禁用编辑并标注真实状态。允许定向进入外观快捷键、发送范围、音频和服务商，重复定位保持设置草稿。 |
| 声音与隐私 | 按输出设备 ID 或系统默认标志识别设备，模拟设备和缺失设备不算可用。说明关闭麦克风、启用热词和主动确认提取行动项的发送条件。 |
| 状态与帮助 | 移除未核验的实时链路就绪和混合检索就绪提示。没有热词统计时不显示虚构的零值。 |
| 版面 | 编译后的 Electron 分别检查常用浅色窗口和 960 × 640 暗色窗口。知识库示例原有 13 像素额外滚动，压缩行距后 12 个示例全部通过边界检查，下一步和完成按钮均可见。 |

## 验证

以下 PowerShell 命令从新工作树根目录运行。桌面验证使用本机已安装的 Playwright、独立临时目录、空数据库、生产配置和 `MC_REAL_AUDIO_CAPTURE=0`。图册的 15 个本地链接和图片解码通过。所有操作示例为合成内容。

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
$env:PYTHONUTF8 = '1'
$env:LING_PY = (Resolve-Path backend/.venv/Scripts/python.exe).Path
$env:NODE_PATH = "$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
python -X utf8 tools/check-architecture.py
& $env:LING_PY -m pytest backend/tests -q --tb=short
npm --prefix frontend run typecheck
npm --prefix frontend run build
node planning/progress/2026-12-27/ling-product-guide/guide-smoke.cjs
npm --prefix frontend test -- --maxWorkers=4 --minWorkers=1
npm --prefix frontend run build:renderer -- --mode review --outDir ../tmp/review-build
```

- 架构 5 项通过。后端 1,463 项通过，Starlette TestClient 有一条弃用警告。
- 前端 86 文件 816 项通过，新增 17 项。首轮发现导览拦截跨页悬浮窗快捷键和重复跳转测试超时。保留快捷键并将两个设置目标拆开验证，最终完整测试限制为 4 个并行进程，未延长超时或删减断言。
- TypeScript、常规构建与独立 review 构建通过。主 JS 1,198.98 kB，gzip 342.37 kB，Vite 仍提示大于 500 kB。
- Windows 客户端核查了本地引擎、快捷命令搜索、六步翻页、隐私与快捷键跳转、重看欢迎页和音频设置。未使用真实声卡或云端 Key，未对其他应用抢占系统快捷键做实机验收，未提交安装包。

回退产品改动可执行 `git revert 34c29cb` 后重新构建。无数据迁移、接口变更或开关回退。

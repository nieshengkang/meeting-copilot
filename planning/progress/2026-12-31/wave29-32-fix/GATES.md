# 2026-12-31 · Wave 29–32 修复复验

基线 `511275e`，修复分支 `fix/wave29-32-integration-review`。运行位置为修复工作树根目录。测试依赖使用本机已有的前端依赖和 Python 3.13 虚拟环境，补充系统已有的 LangGraph 包。没有安装依赖或访问真实用户库。

## 仓内门禁

| 命令 | 结果 |
| --- | --- |
| `python -X utf8 tools/check-architecture.py` | 5 条架构规则，0 跳过、0 违规 |
| `python -X utf8 -m pytest -q backend/tests` | 1,769 通过，474.93 秒 |
| `python -X utf8 -m unittest discover -s tools -p 'test_*.py'` | 63 通过 |
| `python -X utf8 -m pytest -q tools/test_w32_results.py` | 7 通过，单独列出，不与上项相加 |
| `npm.cmd --prefix frontend run typecheck` | 浏览器端和 Electron 端 TypeScript 检查通过 |
| `npm.cmd --prefix frontend test -- --maxWorkers=2 --testTimeout=15000` | 124 个文件、1,403 项测试全部通过，438.96 秒 |
| `npm.cmd --prefix frontend run build` | Vite 生产构建和 Electron 编译通过。主包超过 500 kB 的既有体积提示仍存在 |
| `git diff --cached --check` | 通过 |

最终测试使用 2 个 worker 和 15 秒单测执行时限，断言及 DOM 等待时限未放宽。开发过程的重叠运行出现过懒加载和配置测试超时，也发现了过期提示被撤权提示覆盖的问题。已修正过期分类，并将候选视图改为受编译开关约束的独立懒加载模块。部分历史测试仍打印 React `act()` 提示，互斥开关用例会故意触发 Vite 配置拒绝。

## 修复专项

- [前端跨波次回归](../../../../frontend/tests/crosswave.test.tsx) 含父页面选材、HTTP 成功但任务失效、迟到许可、10 秒边界、否定词、空格空行、反复预览、条目上限、200 句摘要和幂等请求。配合 [跨会选区回归](../../../../frontend/tests/lineage-workspace.test.tsx) 验证实际客户端和合成 fetch 之间的状态传递。所有剪贴板测试使用替身。
- `node --experimental-vm-modules frontend/tests/check-agent-build.mjs w32 production w29 w30 w31 w31-files w32-files review j4`。实际生产模式内存构建后用 jsdom 加载入口和异步模块。六种候选模式从历史页进入需求评审，分别触发一次能力探测，合计点击 32 个页签。普通版、J4 及 review 均为零探测，产物不含 Agent 工作区及交接复制控件。记录见 [modes.jsonl](modes.jsonl)。
- `python -X utf8 e2e/w31_materials.py`。用临时合成材料执行选材、变更、撤权及后端请求核对。未打开旁路文件，后端禁入内容 0 字节。归档仅保留文件名，见 [w31-materials.json](w31-materials.json)。
- `node planning/progress/2026-12-31/wave29-32-fix/electron-smoke.cjs`。Electron 34.5.8 的两个隐藏主窗分别加载 W31 和 W28+W31 的专用 preload。用主进程撤权函数和真实 IPC 验证渲染层清除文件名、片段和行号，保留业务依据。使用合成授权，未操作系统锁屏、休眠或真实文件对话框。见 [electron-smoke.json](electron-smoke.json)。
- `node planning/progress/2026-12-31/wave29-32-fix/handoff-contract.cjs`。前端生成摘要和候选，传入 Python 内存 ASGI 与 LangGraph 流程，再由前端校验返回值。空版本、V2.1、V3、V4、V4.2 五种文档元数据均经历人工等待态并取得 10 秒许可。错版保持待确认，见 [handoff-contract.json](handoff-contract.json)。
- `python -X utf8 e2e/w32_gate.py --all`。51 条 UI 记录、10 类禁发哨兵、7 种后端变体通过校验，39/39 个变异被检出。冻结包均为 `NOT_EXECUTED`。见 [w32-gate.json](w32-gate.json)。
- `python -X utf8 e2e/w32_mcp_compat.py`。10/10 通过，临时数据库未变化。使用真实本机 stdio 子进程和受控确认替身，未连接外部客户端。

未执行真实音频、云端密钥、实际安装包、真实资料留出评审、合并、推送或发布。回退范围见 [PR_DRAFT.md](PR_DRAFT.md)。

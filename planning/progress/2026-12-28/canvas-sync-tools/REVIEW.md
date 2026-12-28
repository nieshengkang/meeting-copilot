# 全景同步工具独立验证

在独立 Windows 副本以 develop dcd6cd0 为基线，使用独立的 LOCALAPPDATA，未安装守护或注册登录任务。

- `python -B -X utf8 -m unittest discover -s scripts -p test_ledger_review.py` 通过 12 项。
- `python -I -B -X utf8 tools/check-architecture.py` 通过全部 5 条规则。
- 对 docs/diagram/canvas 的 JS 及 scripts/canvas_lan.cjs 运行 node --check，PowerShell Parser 解析 Manage-CanvasSync.ps1，均无语法错误。
- `python -I -B -X utf8 scripts/sync_canvas.py once` 退出码 0。解析 HTML 数据核对默认 latest 7f54666 和 develop dcd6cd0 均为 Wave 27、140 项，main b99784c 为 Wave 22、119 项，本地视角为 Wave 27，提示词 14 步。独立副本未继承私有核账记录，因此默认视角按原始台账显示 117 项完成。
- 上述验证未调用 apply 或 publish，未跨设备验证局域网页，未进行实云或音频测试。未提交生成的快照或本机设置。

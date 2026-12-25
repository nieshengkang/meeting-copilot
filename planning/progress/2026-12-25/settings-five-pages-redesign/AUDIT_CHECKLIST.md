# 系统设置五分类页「AI 味」审计清单与共用版式规范

- **日期**：2026-12-25
- **分支**：`feat/manual-explain-default-and-mcp-panel`（按用户裁决在当前分支开发，不新建 Issue / worktree，不触碰已有未提交的无关文件）
- **范围**：`网络` / `音频与采集` / `解释与分段` / `外观与快捷键` / `系统诊断与安全`（不动 `模型与服务商` 与 `MCP / 智能体接入`）
- **设计依据**：`docs/02-architecture/03-企业级UI设计规范-v1.2.md` §1 / §5-07 / §9、`design-system/meeting-copilot/MASTER.md`、`frontend/src/index.css`、`frontend/tailwind.config.js`、`xiaoqi-ui-design` 技能（`design-system/meeting-copilot/pages/` 当前不存在，待本次补建）
- **核实结论（热词开关）**：`SettingsPage.tsx:2457-2473` 的「启用业务术语与关联知识库热词增强」位于 `activeCategory === 'providers'` → `advancedMode`（`Advanced 1: ASR`）下，**不属于**本次五个分类页之一，依约束**严禁改动**。
- **参考图说明**：本地未安装 `gemini-api` CLI 且未配置 `GEMINI_API_KEY`，无法直接调用 `gemini-nano-banana-3` CLI，已改用宿主内置 `image-generator` 子智能体生成参考概念图。

---

## 一、五页共用详情页版式规范（飞书 / 钉钉柔和办公风 + 大厂克制感）

1. **页头（Category Header）**：右侧详情画布顶部统一展示 `18px / 24px font-semibold` 分类标题 + 1 行 `12.5px text-ink-secondary` 简短业务说明（与 `SETTINGS_CATEGORIES` 同步），右侧仅放本页最多 1 个次级辅助操作或主操作。
2. **容器层级（No Card-in-Card）**：
   - 每个分类页面**同一区域最多 1 层 `bg-surface` 容器**（`rounded-[12px] border border-hairline bg-surface`）。
   - 容器内部**禁止再嵌带边框或带阴影的子卡片**；子分组用 **分组标题（`13px font-semibold text-ink-primary`）+ `1px` 分割线（`border-t border-hairline`）+ `16px / 24px` 留白** 表达。
   - 严禁渐变背景、发光阴影（glow）、装饰性毛玻璃、每标题必配装饰图标、emoji。
3. **标准设置行（Setting Row）**：
   - 采用统一左右分布：`flex items-center justify-between gap-6 py-[14px]`（行间 `divide-y divide-hairline`）。
   - 左侧：标签（`13.5px font-medium text-ink-primary`）+ 简短辅助说明（`12px text-ink-secondary`，控制在 1~1.5 行内）。
   - 右侧：右对齐控件（开关 / 下拉 / 输入 / 滑块+数值 / 按钮），保持统一高度（`32px` 紧凑 / `36px` 标准）。
4. **配色与 60-30-10**：
   - 全量使用 `index.css` / `tailwind.config.js` 语义令牌（`bg-canvas` / `bg-surface` / `bg-subtle` / `bg-brand-soft` / `bg-callout` / `border-hairline` / `border-border-soft` / `text-ink-primary` / `text-ink-secondary` / `text-ink-muted` / `bg-success-soft` / `bg-warning-soft` / `bg-danger-soft` / `border-callout-border` / `border-border-danger-soft`），杜绝新硬编码 Hex 色值。
   - 品牌蓝仅用于主按钮、选中态与焦点环；语义色仅用于小圆点、状态标签和关键告警。每屏最多 1 个主蓝 CTA。
5. **文案去黑话与测试兼容**：
   - 普通分类页（`providers` / `network` / `audio` / `explain` / `appearance`）不得出现 `DPAPI`、`safeStorage`、`WS`、`127.0.0.1`、`is_mock` 等工程术语。
   - `diagnostics` 页保留 `safeStorage` 与 `DPAPI`（符合 `03-企业级UI设计规范-v1.2.md:14` 与 `m6Phase2SettingsHub.test.tsx:73-74` 断言）。
   - 所有 `data-testid` 锚点原样保留；行为与契约零改动。
6. **组件拆分（纯搬移不改逻辑）**：
   - `frontend/src/components/settings/SettingsSectionLayout.tsx`（五页共用的页头、分组、设置行、键值行等极简排版原语）
   - `frontend/src/components/settings/NetworkSettingsPanel.tsx`（原地重排）
   - `frontend/src/components/settings/AudioSettingsPanel.tsx`（自 `SettingsPage.tsx` 拆出）
   - `frontend/src/components/settings/ExplainSettingsPanel.tsx`（自 `SettingsPage.tsx` 拆出）
   - `frontend/src/components/settings/AppearanceSettingsPanel.tsx`（自 `SettingsPage.tsx` 拆出）
   - `frontend/src/components/settings/GlobalShortcutsCard.tsx`（原地重排，融入外观页层级）
   - `frontend/src/components/settings/DiagnosticsSettingsPanel.tsx`（自 `SettingsPage.tsx` 拆出）

---

## 二、逐页「AI 味」问题清单与整改对照

### 0. 壳层与左侧 `206px` 分类卡（`SettingsPage.tsx`）

| 行号 | 问题类型 | 现状问题 | 处理说明 |
|---|---|---|---|
| `90-146` | 文案混杂/术语外露 | `explain.shortDesc` 写「90 字切分阈值」（与默认 `max_chars=150` 易混）；`appearance.shortDesc` 露出 `Alt+Shift+*`；五项 `description` 偏长 | 精炼五个分类的 `description` / `shortDesc` 为简洁业务语言 |
| `1480, 1499, 1502, 1505, 1532, 1560, 1562, 1584, 1596, 1600, 1616-1641` | 硬编码色值 | 大量 `#F4F7FC` / `#E2E9F5` / `#BFD4F7` / `#F1F5F9` / `#D1E3FE` / `#EDF4FF` / `#1D4ED8` / `#2563EB` / `#F8FAFC` / `#475569` | 替换为 `bg-canvas` / `bg-surface` / `border-hairline` / `border-border-soft` / `bg-brand-soft` / `text-brand` 等双主题语义令牌 |
| `1499, 1616, 1641` | 装饰/阴影冗余 | 顶部搜索框轻微毛玻璃 `backdrop-blur-sm`；左侧激活态叠加阴影 + 图标 + 右侧 6px 蓝点 | 左侧 `206px` 分类卡保留结构，移除多余阴影与蓝点装饰，统一柔和扁平选中态 |
| `1645, 1656` | 缺少页头/留白不一 | 右侧无统一的「页面标题 + 一行简述」；容器间距 `space-y-[14px]` 与规范 `16px`/`24px` 不一致 | 五页内部统一使用 `SettingsPageHeader`；外层留白对齐 `16px / 24px` |

### 1. 网络（`NetworkSettingsPanel.tsx`）

| 行号 | 问题类型 | 现状问题 | 处理说明 |
|---|---|---|---|
| `258, 290-332, 368-412, 416-531, 586-638` | 卡片套卡片（最多 3 层） | 主卡内嵌 4 张带框模式卡、「Windows 系统代理」子卡（内再嵌带框结果条）、「自定义代理」子卡；诊断结果又另起大卡内嵌 7 行带框小卡 | 改为单层主容器 + `1px` 分割线分组：模式选择用扁平分段/列表单选行，系统代理/自定义代理/直连列表直接以分组呈现，无子卡片嵌套 |
| `262, 286, 30, 40, 360, 373-375, 439, 528, 542, 546, 622-629` | 工程黑话与长说明 | 出现 `HTTP_PROXY`/`HTTPS_PROXY`、`Electron`、`Chromium session.resolveProxy`、`WinINET/PAC`、`127.0.0.1`、`::1`、`IP/CIDR`、`NETWORK_PROXY_FAILED`；说明长达 2~3 行 | 改为简洁业务语言，去除普通说明中的 `127.0.0.1`、`Electron`、`session.resolveProxy`、`HTTP_PROXY` 等词（仅诊断报错项保留真实 `check.code` 以兼容 `networkSettings.test.tsx:133`） |
| `335-365` vs `585-639` | 信息重复 | `networkDiagnostics` 同时渲染了顶部摘要条和底部详情卡两份内容 | 合并为单一「连通性诊断结果」分组，行间用 `1px` 分割线，语义色仅作圆点/文字标签 |
| `313, 340, 88, 91, 396, 399, 526, 578` | 硬编码色值 | `#C9CDD4` / `#4B5263` / `#059669` / `#34D399` 及 Tailwind 默认 `emerald-*`/`rose-*`/`amber-*` | 全部切换为 `border-border-soft`、`bg-success-soft`、`bg-danger-soft`、`bg-warning-soft`、`text-status-*` |
| `419-544` | 对齐与可访问性 | `<label>` 缺失 `htmlFor`；`<select>` 缺少统一焦点环；用户名/密码 2 列网格因下方状态行导致基线不齐；按钮混用原生 `<button>` 与 `<Button>` | 改用左标签+右控件标准设置行，补全 `htmlFor`/`id` 与统一 `<Button>`/`focus` 样式 |
| `269-282, 550-572` | 动作位置与文案混杂 | 主操作「一键网络诊断」与底栏「重启引擎使系统代理生效」语义分散 | 页头右侧放「网络诊断」次级按钮；底栏仅保留简洁保存状态与「重启引擎」操作 |

### 2. 音频与采集（原 `SettingsPage.tsx:3041-3363` → `AudioSettingsPanel.tsx`）

| 行号 | 问题类型 | 现状问题 | 处理说明 |
|---|---|---|---|
| `3042-3045, 3160-3175, 3248-3299, 3307-3340` | 卡片套块/视觉杂乱 | 单卡内混入设备、开关灰块、声纹空态/条目灰块、蓝字胶囊滑块值，层次不统一 | 拆出 `AudioSettingsPanel.tsx`，单层白卡内用 `1px` 分割线分为「采集设备」「说话人声纹」「识别断句」三组 |
| `3049, 3055, 3075, 3104, 3134, 3181, 3184, 3269-3270, 3334, 3357` | 工程黑话与硬编码状态 | 标题直铺 `WASAPI` / `CAM++`；硬编码绿色「`16kHz / 40ms PCM 正常`」；说明堆砌 `Loopback`、`Mic`、`SQLite`、`192 维不可逆归一化特征向量`、`ASR` | 改用业务语言（如「扬声器回采（他人）」「麦克风（我）」「多人声纹识别」「停顿断句时长」）；移除伪造状态的固定「正常」徽标 |
| `3187-3237` | 控件主次混杂 | 刷新图标、红色纯文字「清空全部声纹」、总开关挤在同一个 `flex` 行右侧，易误触 | 开关与分组标题对齐（标准开关行）；「刷新」「清空全部」作为声纹列表的子操作与列表头分开 |
| `3098-3158, 3303-3360` | 布局不一 | 下拉与滑块使用顶部标签两列堆叠，未与标准设置行对齐 | 统一为左侧标签+简短说明、右侧右对齐控件（下拉 / 滑块+等宽数值） |
| `3261, 3081, 3092, 3241` | 硬编码色值 | 回退色 `#14B8A6` 及默认 `amber-*`/`rose-*` | 改用 `var(--speaker-teal)` 与 `bg-warning-soft`/`bg-danger-soft`/`text-status-*` |

### 3. 解释与分段（原 `SettingsPage.tsx:3368-3510` → `ExplainSettingsPanel.tsx`）

| 行号 | 问题类型 | 现状问题 | 处理说明 |
|---|---|---|---|
| `3371, 3380-3440` | 容器样式割裂与套娃 | 旧式 `p-5 shadow-soft` 与他页不同；3 张详略卡带 `ring`；「自动解释」带边框蓝底，「解释我」无框灰底，视觉重量不一 | 拆出 `ExplainSettingsPanel.tsx`，与其余四页共用单层白卡、`1px` 分割线与标准设置行 |
| `3373-3440` | 字段顺序倒置 | 先选详略再定是否自动生成解释，逻辑反直觉 | 按用户裁决重组为三组：「触发方式（自动生成人话解释 / 同时解释我的发言）」→「解释详略（简洁 / 标准 / 详细）」→「分段触发阈值」 |
| `3414, 191-201` | 长说明文案 | 「自动生成人话解释」说明超 70 字且暴露 `Alt+Shift+E`；三档描述略显营销 | 压缩至 1~1.5 行简洁说明（保留「默认关闭」与手动点击触发语义） |
| `3448-3507` | 滑块轨道过宽 | 3 个滑块占满整卡宽度（>1000px），缺少短说明与右对齐数值节奏 | 改为标准设置行：左侧名称+短说明，右侧定宽滑块（`w-[240px]`~`w-[280px]`）+ 等宽纯文本数值 |

### 4. 外观与快捷键（原 `SettingsPage.tsx:3515-3636` → `AppearanceSettingsPanel.tsx` + `GlobalShortcutsCard.tsx`）

| 行号 | 问题类型 | 现状问题 | 处理说明 |
|---|---|---|---|
| `3520, 3597, 3599` | 多卡堆叠与套娃 | 3 张独立大卡 + 内部 3 张带框主题卡 + 灰底开关块，4 种行样式混用 | 拆出 `AppearanceSettingsPanel.tsx`；合并外观（主题+侧栏）与两类快捷键为统一视觉语言的单层容器 + `1px` 分割线分组（保留 `global-shortcuts-card` 测试锚点） |
| `3522` | 文案事实错误 | 标题误写「外观主题与窗口防误退策略」，实际并无防误退控件 | 更正为「外观」/「界面外观」分组 |
| `214, 220` | 竞品名/AI 味 | 浅色描述写「飞书柔和暖灰浅色办公界面（默认）」（暴露竞品且色板实为冷灰蓝） | 精炼为「柔和浅色（默认）」「低眩光深色」「跟随系统外观」 |
| `3534-3537` | 硬编码色值 | 色块预览硬编码 `#F5F6F8` / `#1C1F26` / `#DFE3EA` / `#C9CDD4` | 改用现有令牌或 CSS 变量预览 |
| `GlobalShortcutsCard.tsx:39, 176, 179, 242, 248` | 术语与竞品名 | `OS 冲突检测`、写死「腾讯会议」、「盲操」口语、状态徽标 `w-[74px]` 硬宽；与下方应用内快捷键键帽样式不一致 | 改为「全局快捷键」「焦点在其他应用时同样生效」「标记最新卡片为重点」；统一键帽组件与状态指示样式 |
| `SettingsPage.tsx:236-240, 3601` | 装饰图标/别名混淆 | 标题前单独挂 `<Keyboard>`；应用内快捷键列 `Ctrl+Shift+M/Q` 易与全局 `Alt+Shift+M/Q` 混淆 | 移除装饰标题图标；注明「兼容别名」或仅清晰标注应用内/全局作用范围 |

### 5. 系统诊断与安全（原 `SettingsPage.tsx:3641-4010` → `DiagnosticsSettingsPanel.tsx`）

| 行号 | 问题类型 | 现状问题 | 处理说明 |
|---|---|---|---|
| `3647-4008` | 5 卡堆叠 + 3 层嵌套 | 5 张旧式 `shadow-soft` 独立卡；「数据发送范围」内再套 `DataSendTargetSummaryList`（边框+底色）与 7 个独立带框 `<li>`（3 层边框！） | 拆出 `DiagnosticsSettingsPanel.tsx`；在 `PrivacyConsentModal.tsx` 为两个列表组件增加可选 `variant="rows"`（零影响弹窗默认外观），诊断页内以单层容器 + `1px` 分割线平铺展示 |
| `3653, 3678, 3764, 3818, 3898` | 装饰图标泛滥 | 5 个标题前全部挂图标，其中 `ShieldCheck` 重复 2 次 | 全部移除标题前装饰图标，靠留白和字重区分层级 |
| `3844, 3967` | 主按钮过载 | 导出诊断包、立即重启安装、顶栏保存更改同时使用蓝色主按钮 | 仅保留单一主强调色层级，诊断导出与更新操作克制使用次级/语义按钮 |
| `3647-4008` | 信息排序倒置 | 「数据发送范围」置顶压过日常高频排查的「运行状态 / 日志 / 密钥」 | 重组为清晰顺序：「引擎运行状态」→「日志与诊断包」→「密钥安全与管理」→「数据发送范围」→「客户端更新」（保留全部 `data-testid` 与文案断言） |
| `3662-3671, 3865-3868, 4004-4007` | 长文案与内部变量 | 大段说明文字墙；`MC_UPDATE_URL` 构建变量暴露给用户；`DPAPI`/`safeStorage` 在徽标与正文重复出现两次 | 精炼说明至 1~1.5 行；去除 `MC_UPDATE_URL` 暴露；仅保留一处 `safeStorage` / `DPAPI` 说明以满足规范 v1.2 §1 与 `m6Phase2SettingsHub.test.tsx:73-74` |
| `3702-3717, 3783-3808` | 键值行无分割/原值裸露 | `<dl>` 行间无分割线；`dataDir` 无 `title` 悬停；`wsState`/`mode` 直接显示英文原值 | 统一为带 `1px` 分割线的键值行，`dataDir` 补 `title`，状态/模式补中文说明 |

# 系统设置五分类页 · 页面级设计覆盖规则（pages/settings.md）

> 适用范围：「网络」「音频与采集」「解释与分段」「外观与快捷键」「系统诊断与安全」。
> 不适用于「模型与服务商」与「MCP / 智能体接入」（保持原有布局）。
> 优先级高于 `../MASTER.md`，与 `docs/02-architecture/03-企业级UI设计规范-v1.2.md` §1 / §5-07 / §9 一致。

## 1. 通用骨架（`SettingsSectionLayout.tsx`）

- **左侧 `206px` 浮空分类卡**：扁平 `rounded-[14px] border border-hairline bg-surface p-2`，激活项使用 `bg-brand-soft text-brand`（无阴影、无右侧装饰圆点、无硬编码 Hex）。
- **右侧页头（`SettingsPageHeader`）**：分类标题 `18/24 Semibold` + 1 行 `12.5/18` 业务简述；右侧最多放置 1 个次级辅助操作按钮。
- **单层主容器（`SettingsSurface`）**：每页最多 1 层 `rounded-[12px] border border-hairline bg-surface`，禁止 Card-in-Card。
- **分组（`SettingsGroup`）**：组间 `1px` `border-hairline` 分割，内边距 `px-6 py-5`；标题 `13.5/20 Semibold`，**禁止**在分组标题前放置装饰性图标或 emoji。
- **设置行（`SettingsRow`）**：左侧标签（`13/19 Medium`）+ 简短辅助说明（`12/17`，不超过 1.5 行），右侧统一右对齐控件（下拉 / 输入默认 `320px` 宽、`34px` 高；滑块 `220px` 宽 + 等宽数值；开关；分段选择）。
- **扁平状态提示（`SettingsNoticeStrip`）**：使用 `bg-callout` / `bg-success-soft` / `bg-warning-soft` / `bg-danger-soft` 轻底色，不叠加外边框。
- **分段选择（`SettingsSegmented`）** 与 **键帽（`SettingsKeyCap`）**：全局复用，确保主题、详略档位、全局快捷键与应用内快捷键视觉完全一致。

## 2. 五页分组与文案边界

| 分类页 | 组件 | 分组顺序 | 文案边界 |
|---|---|---|---|
| 网络 | `NetworkSettingsPanel.tsx` | 连接方式 → 系统代理 / 代理服务器 → 直连例外 → 连通性诊断结果（按需） → 底栏保存状态与重启 | 去 `Electron` / `session.resolveProxy` / `HTTP_PROXY` / `NETWORK_PROXY_FAILED`；诊断错误项保留真实 `check.code` |
| 音频与采集 | `AudioSettingsPanel.tsx` | 采集设备 → 多人声纹识别 → 识别精度与断句 | 去 `WASAPI` / `CAM++` / `Loopback` / `Mic` / `SQLite` / `192 维`；移除固定假「正常」徽标 |
| 解释与分段 | `ExplainSettingsPanel.tsx` | 触发方式 → 解释详略 → 分段触发阈值 | 保留「自动生成人话解释」默认关闭；说明压至 1~1.5 行 |
| 外观与快捷键 | `AppearanceSettingsPanel.tsx` + `GlobalShortcutsCard.tsx` | 界面外观 → 全局快捷键（`embedded`） → 应用内快捷键 | 移除错误标题「窗口防误退策略」与竞品名；键帽统一 |
| 系统诊断与安全 | `DiagnosticsSettingsPanel.tsx` | 引擎运行状态 → 日志与诊断包 → 本机密钥安全 → 数据发送范围（`variant="rows"`） → 客户端更新 | 仅此页保留一处 `safeStorage` / `DPAPI`；去 `MC_UPDATE_URL`；移除标题前重复图标与嵌套边框 |

## 3. 配色与令牌约束

- 仅使用 `frontend/src/index.css` 与 `frontend/tailwind.config.js` 既有令牌，浅 / 暗双主题同步验证。
- 每屏克制 60-30-10：品牌蓝仅用于选中态、开关、焦点环及主确认动作；语义色仅用于圆点、轻标签与关键提示。

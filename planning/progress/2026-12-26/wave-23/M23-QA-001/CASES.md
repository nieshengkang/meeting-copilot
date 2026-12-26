# Wave 23 核心固定集 · 2026-12-26

按最终 10 文件专项和前端全量 JUnit 逐条汇总。实际执行 70 项，W23S04、W23S06 各需四个模板全部通过，合并为 64 个独立样例。组别 A、F、D、C、P、S 分别覆盖检索结果、引用事实、流式状态、上下文与来源、隐私和纪要。单个样例的输入、替身与断言见对应文件内同名编号。命令与验证边界见[主报告](../ACCEPTANCE_REPORT.md)。

| 编号 | 核对内容 | 可执行样例 | 结果 |
|---|---|---|---|
| W23A01 | 空库本地提示，0 向量和回答调用 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23A02 | 无有效命中，保留模拟来源且 0 回答调用 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23A03 | 超时只报检索失败 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23A04 | 网络故障不当无命中 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23A05 | 存储故障不泄漏正文 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23A06 | 已删除的显式库须报错 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23A07 | 有分块缺向量表须重建 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23A08 | 命中但模型空答须失败 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23F01 | 主体串值，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F02 | 主体串值，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F03 | 条件例外，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F04 | 条件例外，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F05 | 比较符，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F06 | 比较符，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F07 | 百分比，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F08 | 百分比，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F09 | 单位，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F10 | 单位，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F11 | 日期，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F12 | 日期，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F13 | 否定，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F14 | 否定，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F15 | 文档版本，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F16 | 文档版本，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F17 | 同表异列，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F18 | 同表异列，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F19 | 第二条及缺号，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F20 | 第二条及缺号，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F21 | 互补多引与跨源拼值，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F22 | 互补多引与跨源拼值，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F23 | 实际送模窗口，保留正确出处与完整断言 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23F24 | 实际送模窗口，整条拦截且不暴露错误前缀 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23D01 | 跨包小数和引用编号 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23D02 | 独立尾随编号 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23D03 | 超长未闭合单元仅一次提示 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23D04 | 已核事实先显，未核错误全程隐藏 | [test_wave23_evidence.py](../../../../../backend/tests/test_wave23_evidence.py) | PASS |
| W23D05 | 错误先于 202 仍然失败 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23D06 | 终稿先于 202，迟到增量不倒退 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23D07 | 重连短终稿及失败覆盖旧长文本 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23D08 | 同段重生跨窗复位并保旧 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23C01 | 长段保留最后一句 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23C02 | 超长尾片标记截断 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23C03 | 历史段不读未来 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23C04 | 重生成不并入新段且失败保旧 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23C05 | 悬浮单卡绑定原卡 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23C06 | 悬浮多卡绑定原卡 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23C07 | 主窗解除划词及原卡 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23C08 | 切会隔离迟到响应 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23P01 | 主备和向量目标告知一致 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23P02 | 未知地址不当本机，敏感参数不展示 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23P03 | 事件日志无原始正文 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23P04 | 旧增量拒绝未标记内容 | [wave23Trust.test.tsx](../../../../../frontend/tests/wave23Trust.test.tsx) | PASS |
| W23P05 | 上游原文隔离且部分消耗结算 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23P06 | 拒答仍按原始输出计费 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23P07 | 收到请求后断流不重发 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23P08 | SSE 错误不回传上游消息 | [test_wave23_core.py](../../../../../backend/tests/test_wave23_core.py) | PASS |
| W23S01 | 完整匹配有证才消项 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |
| W23S02 | 旧记录及缺号候选不得补引 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |
| W23S03 | 仅绑定第二条，问题项替换 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |
| W23S04 | 四模板虚构来源隔离 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |
| W23S05 | 跨窗编号与被删证据不得复活 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |
| W23S06 | 汇总不对调编号 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |
| W23S07 | 无法隔离时保人工稿及结算 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |
| W23S08 | 生成中来源失效则停止 | [test_wave23_summary_evidence.py](../../../../../backend/tests/test_wave23_summary_evidence.py) | PASS |

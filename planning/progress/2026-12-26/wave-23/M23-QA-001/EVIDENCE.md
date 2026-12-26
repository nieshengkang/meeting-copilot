# M23-QA-001 · 冻结样例和评分器

2026-12-26 · [任务卡](../../../../issues/wave-23/M23-QA-001.md) · S01～S10、S13 · REVIEW

| 核对项 | 本机离线记录 |
|---|---|
| 输入 | 从后端、前端实际 JUnit 提取带冻结编号的记录。对每条记录依次移除、标失败、标错误、标跳过和替换所属文件。 |
| 期望 | 每个编号都要执行。两项模板题分别要求四个模板齐全。改变任一记录必须使评分不通过。 |
| 实际 | 70 条执行记录对应 64 个独立编号，逐项通过。350 份临时变体均被识别，其中缺项 70、失败或错误或跳过 210、错文件 70。未改原始报告与评分器。 |
| 证据 | [64 条逐项期望](CASES.md) · [评分器](../../../../../tools/eval/check_wave23.py) · [全拒、全放、跨卡错配](../../../../../tools/test_wave23_cases.py) |

本卡对应[交付核查](../M23-QA-002/EVIDENCE.md)的工具单测、后端、前端、冻结集和下方反向验证。受测 Git 树 `d87fc8a01ee881a0e50863f69bc79fd66c92c19e`。各卡可共用同一次运行，计数不累加。S14 未执行。

## 反向验证

在仓库根目录用项目 Python 执行。以实际 JUnit 为输入，每次只变动一条记录的一个属性。临时副本不作为正向证据。检查覆盖记录缺失、四模板缺一、失败、错误、跳过与测试文件不匹配。350 次均发现了预期问题。该数字不表示新增 350 个业务样例。

```python
from pathlib import Path
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
sys.path.insert(0, "tools/eval")
from check_wave23 import CASE_ID, load_manifest, score

reports = Path("tools/eval/out/w23-r1-delivery/clean")
paths = [reports / f"{name}.xml" for name in ("be", "fe")]
suite = ET.Element("testsuite")
for path in paths:
    for node in ET.parse(path).iter("testcase"):
        if CASE_ID.search(node.get("name", "")):
            suite.append(node)
assert len(suite) == 70
assert all(v == "PASS" for v in score(paths).values())
ids = load_manifest()
probes = Counter()
with tempfile.TemporaryDirectory() as tmp:
    target = Path(tmp) / "probe.xml"
    for i, node in enumerate(list(suite)):
        key, = CASE_ID.findall(node.get("name"))
        for mutation in ("missing", "failure", "error", "skipped", "suite"):
            copy = ET.fromstring(ET.tostring(suite))
            if mutation == "missing":
                copy.remove(copy[i])
            elif mutation == "suite":
                copy[i].set("classname", "wrong_file")
            else:
                ET.SubElement(copy[i], mutation)
            ET.ElementTree(copy).write(target, encoding="utf-8")
            try:
                result = score([target])
            except ValueError as exc:
                assert mutation == "suite" and str(exc) == f"{key} belongs to another suite"
            else:
                assert mutation != "suite"
                assert result[key] == ("MISSING" if mutation == "missing" else "FAIL")
                assert sum(v == "PASS" for v in result.values()) == len(ids) - 1
            probes[mutation] += 1
print("Rejected", dict(probes), sum(probes.values()))
```

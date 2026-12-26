"""Manifest and scoring tests. The application fixtures are executed separately."""
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from eval.check_wave23 import REQUIRED_VARIANTS, load_manifest, score


class Wave23Scoring(unittest.TestCase):
    def test_scores_distinct_ids_and_fails_closed(self):
        cases = load_manifest()
        with tempfile.TemporaryDirectory() as d:
            report = Path(d) / "scores.xml"
            suite = ET.Element("testsuite")

            def results():
                ET.ElementTree(suite).write(report)
                return score([report])

            nodes = {}
            for key, entry in cases.items():
                for variant in REQUIRED_VARIANTS.get(key, ("",)):
                    name = f"{key}[{variant}]" if variant else key
                    nodes[key] = ET.SubElement(suite, "testcase", name=name, classname=entry["test"])
            self.assertEqual(list(results().values()), ["PASS"] * 64)
            suite.remove(nodes["W23S06"])
            self.assertEqual(results()["W23S06"], "MISSING")
            suite.append(nodes["W23S06"])
            # A reject-all implementation fails positives; allow-all fails negatives.
            for parity in (1, 0):
                changed = [ET.SubElement(nodes[f"W23F{i:02d}"], "failure")
                           for i in range(1, 25) if i % 2 == parity]
                self.assertEqual(list(results().values()).count("FAIL"), 12)
                for node in nodes.values():
                    for child in changed:
                        if child in node:
                            node.remove(child)
            ET.SubElement(nodes["W23C06"], "failure")
            self.assertEqual(results()["W23C06"], "FAIL")
            ET.SubElement(nodes["W23S04"], "skipped")
            ET.SubElement(suite, "testcase", name="W23S04", classname=cases["W23S04"]["test"])
            self.assertEqual(results()["W23S04"], "FAIL")
            suite.remove(nodes["W23P08"])
            self.assertEqual(results()["W23P08"], "MISSING")

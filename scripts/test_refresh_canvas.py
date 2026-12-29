"""Offline regressions for snapshot-local Wave rendering and the three-view index."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import refresh_canvas as canvas


class WaveProgressTests(unittest.TestCase):
    def test_newer_ledger_replaces_stale_phase_and_next_step(self):
        state = {"CURRENT_PHASE": "WAVE_28_STEP_08", "NEXT_PHASE": "请人工 CTO 批准开工 Wave 28"}
        tasks = [
            dict(id="M29-QA-002", wave="29", status="DONE"),
            dict(id="M30-QA-001", wave="30", status="CANDIDATE"),
            dict(id="M31-FE-001", wave="31", status="SUPERSEDED"),
        ]
        closed = canvas.wave_progress(state, tasks)
        self.assertEqual(closed, dict(wave=29, step=14, basis="closed"))
        tasks += [
            dict(id="M29-GOV-501", wave="29.5", status="READY", d=["按批次同步 · DEV-I 已批准，前置已满足"]),
            dict(id="M29-QA-501", wave="29.5", status="BACKLOG"),
            dict(id="M29-BE-501", wave="29.5", status="BLOCKED"),
        ]
        progress = canvas.wave_progress(state, tasks)
        self.assertEqual(progress, dict(wave=29.5, step=14, basis="approved"))
        self.assertEqual(canvas.wave_attention(state, progress), "auto")
        self.assertEqual(sum(t["status"] == "DONE" for t in tasks), 1)

    def test_ready_does_not_authorize_and_next_phase_cannot_select_a_future_wave(self):
        state = {"CURRENT_PHASE": "WAVE_29_COMPLETE", "NEXT_PHASE": "Wave 99 开工"}
        tasks = [dict(id="M32-BE-501", wave="32.25", status="READY")]
        progress = canvas.wave_progress(state, tasks)
        self.assertEqual(progress, dict(wave=32.25, step=13, basis="ready"))
        self.assertEqual(canvas.wave_attention(state, progress), "start")
        tasks.append(dict(id="M33-QA-001", wave="33", status="IN_PROGRESS"))
        self.assertEqual(canvas.wave_progress(state, tasks), dict(wave=33, step=14, basis="ledger"))

    def test_explicit_planning_and_review_phases_survive(self):
        tasks = [dict(id="M32-FE-001", wave="32", status="DONE")]
        for phase in ("WAVE_32_5_PENDING_FINAL_REVIEW", "Wave 32.5 待终审"):
            state = {"CURRENT_PHASE": phase, "NEXT_PHASE": "Wave 32.5 请人工 CTO 终审"}
            progress = canvas.wave_progress(state, tasks)
            self.assertEqual(progress, dict(wave=32.5, step=10, basis="phase"))
            self.assertEqual(canvas.wave_attention(state, progress), "final")
        self.assertEqual(canvas.wave_progress({"CURRENT_PHASE": "W1_PLANNING"}, tasks)["step"], 3)


class CanvasSnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = "planning/progress/2027-01-01/wave30-5-contract/"
        (self.root / self.folder).mkdir(parents=True)
        self.raw = (",".join(canvas.wave_catalog().FIELDS) + "\n"
                    "M30-QA-001,复核,qa,30,P0,DONE,,plan,proof,\n")
        (self.root / "planning/ISSUE_CATALOG.csv").write_text(self.raw, encoding="utf-8")
        (self.root / "WORK_STATE.md").write_text(
            "- **CURRENT_PHASE** · WAVE_28_COMPLETE\n- **NEXT_PHASE** · 旧波次的下一步\n", encoding="utf-8")
        (self.root / self.folder / "TASKS.csv").write_text(
            "候选 ID,批次,任务,角色,P,硬依赖,用例数,文件范围,禁止,命令及门禁\n"
            "M30-BE-501,I,实现,Backend,P0,M30-QA-001,1,app,前端,pytest\n", encoding="utf-8")
        git = patch.object(canvas, "run_git", side_effect=OSError)
        git.start()
        self.addCleanup(git.stop)

    def build(self, **kw):
        return canvas.build_data(self.root, self.root, canvas.DEFAULT_TEMPLATE_DIR, **kw)

    def test_projection_is_read_only_and_supplied_ledger_is_authoritative(self):
        data = self.build()
        self.assertEqual(data["view"], "local")
        self.assertEqual(data["waveProgress"]["wave"], 30.5)
        self.assertEqual(data["tasks"][-1]["ev"][0][:2], [self.folder + "TASKS.csv", 2])
        self.assertNotIn("旧波次", data["state"]["NEXT_PHASE"])
        self.assertEqual((self.root / "planning/ISSUE_CATALOG.csv").read_text(encoding="utf-8"), self.raw)
        supplied = self.build(ledger=self.raw)
        self.assertEqual(supplied["waveProgress"]["wave"], 30)
        self.assertEqual(supplied["counts"], {"DONE": 1})
        self.assertEqual(supplied["dashboard"]["done"][-1], 1)
        with self.assertRaises(ValueError):
            self.build(ledger=self.raw + self.raw.splitlines()[1] + "\n")

    def test_remote_views_are_independent_of_local_projection(self):
        remote = {name: dict(sha="a" * 40, ci="success", done=[], total=0) for name in ("develop", "main")}
        remote.update(ahead=1, behind=0)
        views = {name: self.build(view=name, remote=remote) for name in ("develop", "main")}
        self.assertTrue(all(v["waveProgress"]["wave"] == 30 for v in views.values()))
        data = self.build()
        data.update(views=views, remote=remote, activity=dict(trees=[], prs=None))
        markdown = canvas.render_markdown(data)
        self.assertIn("默认显示当前研发", markdown)
        self.assertIn("Wave 30.5 · 完成 0 / 1", markdown)
        self.assertIn("Wave 30 · 完成 1 / 1", markdown)
        self.assertEqual(markdown.count("台账完成 1 / 1"), 2)
        self.assertEqual(markdown.count("台账完成 1 / 2"), 1)


if __name__ == "__main__":
    unittest.main()

"""Synthetic-data unit tests for the M16-BE-003 VAD gating spike prototype.

Run (repository root)::

    python scripts/acceptance/test_vad_gating_spike.py
    python -m unittest discover -s scripts/acceptance -p "test_*.py"

These tests are deliberately **not** part of the product gates: they only exercise the
experiment prototype in ``vad_gating_spike.py`` with synthetic data (no audio on disk, no
network, no secrets, no real provider sessions).
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vad_gating_spike as spike  # noqa: E402


def _record_frames(mapper: spike.EngineTimelineMapper, timelines: list[int]) -> None:
    for timeline_ms in timelines:
        mapper.record(spike.FRAME_BYTES, timeline_ms)


def _flags(segments: list[tuple[int, bool]]) -> list[bool]:
    out: list[bool] = []
    for count, is_speech in segments:
        out.extend([is_speech] * count)
    return out


class EngineTimelineMapperTests(unittest.TestCase):
    def test_identity_without_gaps(self) -> None:
        mapper = spike.EngineTimelineMapper()
        _record_frames(mapper, [i * spike.FRAME_MS for i in range(10)])
        self.assertEqual(len(mapper.segments), 1)
        for engine_ms in (0, 1, 39, 40, 200, 399):
            value, clamped = mapper.to_meeting(engine_ms)
            self.assertEqual(value, engine_ms)
            self.assertFalse(clamped)
        self.assertEqual(mapper.naive_to_meeting(200), 200)

    def test_piecewise_with_gap(self) -> None:
        mapper = spike.EngineTimelineMapper()
        _record_frames(mapper, [0, 40, 80, 400, 440, 480])
        self.assertEqual(len(mapper.segments), 2)
        self.assertEqual(mapper.to_meeting(119), (119, False))
        self.assertEqual(mapper.to_meeting(120), (400, False))
        self.assertEqual(mapper.to_meeting(239), (519, False))
        self.assertEqual(mapper.to_meeting(240), (520, False))
        self.assertEqual(mapper.to_meeting(241), (520, True))
        self.assertEqual(mapper.to_meeting(-5), (0, True))
        self.assertEqual(mapper.to_engine(400), (120, False))
        self.assertEqual(mapper.to_engine(399), (120, True))
        self.assertEqual(mapper.to_engine(519), (239, False))
        # current production formula is 280 ms early for the first frame after the gap
        self.assertEqual(mapper.naive_to_meeting(120), 120)
        self.assertEqual(mapper.spans_gap(0, 239), 280)
        self.assertEqual(mapper.spans_gap(0, 119), 0)
        self.assertEqual(mapper.spans_gap(120, 239), 0)

    def test_interval_mapping_snaps_small_backward_excursions(self) -> None:
        mapper = spike.EngineTimelineMapper()
        _record_frames(mapper, [0, 40, 80, 400, 440, 480])
        start, end, flags = mapper.map_interval(100, 130)
        self.assertEqual((start, end), (400, 410))
        self.assertTrue(flags["snapped_start"])
        self.assertEqual(flags["spans_gap_ms"], 0)

        start, end, flags = mapper.map_interval(130, 200)
        self.assertEqual((start, end), (410, 480))
        self.assertFalse(flags["snapped_start"])

        start, end, flags = mapper.map_interval(0, 239, snap_tolerance_ms=0)
        self.assertEqual((start, end), (0, 519))
        self.assertEqual(flags["spans_gap_ms"], 280)

    def test_late_result_and_reset(self) -> None:
        mapper = spike.EngineTimelineMapper()
        _record_frames(mapper, [0, 40, 80])
        _record_frames(mapper, [400, 440, 480])
        _record_frames(mapper, [800, 840])
        # a second-pass final for engine time 130..200 arrives 3 segments later
        start, end, flags = mapper.map_interval(130, 200)
        self.assertEqual((start, end), (410, 480))
        self.assertEqual(flags["spans_gap_ms"], 0)
        mapper.reset()
        self.assertEqual(mapper.engine_ms, 0)
        self.assertEqual(mapper.to_meeting(10), (0, True))
        _record_frames(mapper, [5000])
        self.assertEqual(mapper.base_ms, 5000)
        self.assertEqual(mapper.to_meeting(40), (5040, False))


class SpeechGateTests(unittest.TestCase):
    def test_preroll_hangover_and_keepalive(self) -> None:
        cfg = spike.GateConfig(preroll_ms=300, hangover_ms=700, keepalive_ms=10_000)
        gate = spike.SpeechGate(cfg)
        flags = _flags([(10, False), (5, True), (300, False), (5, True), (300, False)])
        sent: list[int] = []
        for idx, is_speech in enumerate(flags):
            for timeline_ms, _frame in gate.process(idx * spike.FRAME_MS, spike.DUMMY_FRAME, is_speech=is_speech):
                sent.append(timeline_ms)

        self.assertEqual(sent, sorted(sent))
        self.assertEqual(len(sent), len(set(sent)))
        self.assertEqual(gate.processed_frames, len(flags))
        self.assertEqual(gate.sent_frames, len(sent))
        self.assertEqual(gate.gated_frames, len(flags) - len(sent))
        self.assertEqual(gate.open_events, 2)

        speech_timelines = {i * spike.FRAME_MS for i, flag in enumerate(flags) if flag}
        self.assertTrue(speech_timelines.issubset(set(sent)))
        self.assertEqual([tl for tl in sent if tl < 10 * spike.FRAME_MS], [i * spike.FRAME_MS for i in range(2, 10)])
        self.assertEqual(len([tl for tl in sent if 15 * spike.FRAME_MS <= tl < 33 * spike.FRAME_MS]), cfg.hangover_frames)
        self.assertEqual([tl for tl in sent if 300 * spike.FRAME_MS <= tl < 315 * spike.FRAME_MS], [i * spike.FRAME_MS for i in range(307, 315)])
        self.assertEqual(gate.keepalive_frames, 2)

    def test_short_gaps_are_never_gated(self) -> None:
        cfg = spike.GateConfig(preroll_ms=300, hangover_ms=700)
        gate = spike.SpeechGate(cfg)
        flags = _flags([(5, True)] + [(10, False), (5, True)] * 20)
        for idx, is_speech in enumerate(flags):
            gate.process(idx * spike.FRAME_MS, spike.DUMMY_FRAME, is_speech=is_speech)
        self.assertEqual(gate.gated_frames, 0)
        self.assertEqual(gate.keepalive_frames, 0)
        self.assertEqual(gate.open_events, 1)

    def test_keepalive_on_pure_silence(self) -> None:
        cfg = spike.GateConfig(preroll_ms=300, hangover_ms=700, keepalive_ms=10_000)
        gate = spike.SpeechGate(cfg)
        sent: list[int] = []
        for idx in range(1000):
            for timeline_ms, _frame in gate.process(idx * spike.FRAME_MS, spike.DUMMY_FRAME, is_speech=False):
                sent.append(timeline_ms)
        self.assertEqual(sent, [249 * spike.FRAME_MS, 499 * spike.FRAME_MS, 749 * spike.FRAME_MS, 999 * spike.FRAME_MS])
        self.assertEqual(gate.keepalive_frames, 4)

    def test_gate_never_drops_speech_for_all_profiles(self) -> None:
        for profile in spike.PROFILES:
            flags, _bursts = spike.generate_pattern(120_000, profile, seed=1)
            run = spike.run_gate(flags, spike.GateConfig())
            self.assertTrue(all(run.sent_flags[i] for i, flag in enumerate(flags) if flag), profile.name)
            self.assertEqual(run.gate.sent_frames + run.gate.gated_frames, len(flags))
            self.assertEqual(sum(run.sent_flags), run.gate.sent_frames)

    def test_hangover_recommendation(self) -> None:
        values = [spike.recommend_hangover_ms(v) for v in (250, 500, 800, 1200)]
        self.assertEqual(values, sorted(values))
        for silence, hangover in zip((250, 500, 800, 1200), values):
            self.assertGreaterEqual(hangover, silence + spike.FRAME_MS)
            self.assertLessEqual(hangover, 1500)
        self.assertEqual(spike.recommend_hangover_ms(500), 700)
        self.assertEqual(spike.recommend_hangover_ms(1200), 1400)
        self.assertEqual(spike.recommend_hangover_ms(5000), 1400)  # input is clamped to 1200 first


class MappingSimulationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = spike.GateConfig(preroll_ms=300, hangover_ms=spike.recommend_hangover_ms(500))
        self.flags, self.bursts = spike.generate_pattern(10 * 60_000, spike.PROFILES[0], seed=42)

    def test_audio_clock_is_exact_and_naive_drifts(self) -> None:
        metrics = spike.evaluate_mapping(self.flags, self.bursts, self.cfg)
        self.assertEqual(metrics["interval"]["max_abs"], 0)
        self.assertEqual(metrics["point"]["max_abs"], 0)
        self.assertEqual(metrics["clamped"], 0)
        self.assertEqual(metrics["gate_misses"], 0)
        self.assertEqual(metrics["spans"], 0)
        self.assertGreater(metrics["naive"]["max_abs"], 1000)
        self.assertLessEqual(metrics["naive"]["max_abs"], metrics["gated_ms"])

    def test_jitter_is_bounded_by_jitter(self) -> None:
        metrics = spike.evaluate_mapping(self.flags, self.bursts, self.cfg, jitter_ms=30)
        self.assertLessEqual(metrics["interval"]["max_abs"], 30)
        self.assertEqual(metrics["spans"], 0)

    def test_lookahead_within_preroll_is_absorbed(self) -> None:
        metrics = spike.evaluate_mapping(self.flags, self.bursts, self.cfg, lookahead_ms=200)
        self.assertLessEqual(metrics["interval"]["max_abs"], 200)
        self.assertEqual(metrics["snapped"], 0)
        self.assertEqual(metrics["spans"], 0)

    def test_lookahead_beyond_preroll_is_only_partially_correctable(self) -> None:
        metrics = spike.evaluate_mapping(self.flags, self.bursts, self.cfg, lookahead_ms=500)
        self.assertGreater(metrics["snapped"], 0)
        self.assertEqual(metrics["spans"], 0)
        # words that lie entirely before the run start (look-ahead > pre-roll + word length)
        # are attributed to the previous run; no mapper can recover them without calibration
        self.assertGreater(metrics["interval"]["max_abs"], 500)
        self.assertGreater(metrics["point"]["max_abs"], 500)

    def test_preroll_covering_lookahead_bounds_the_error(self) -> None:
        cfg = spike.GateConfig(preroll_ms=600, hangover_ms=spike.recommend_hangover_ms(500))
        metrics = spike.evaluate_mapping(self.flags, self.bursts, cfg, lookahead_ms=500)
        self.assertLessEqual(metrics["interval"]["max_abs"], 500)
        self.assertEqual(metrics["snapped"], 0)
        self.assertEqual(metrics["spans"], 0)

    def test_wall_clock_engine_is_wrong_for_audio_mapper_but_detected(self) -> None:
        wall = spike.evaluate_mapping(self.flags, self.bursts, self.cfg, engine_clock="wall")
        self.assertGreater(wall["interval"]["max_abs"], 1000)
        drift = spike.evaluate_drift_detector(self.flags, self.bursts, self.cfg, engine_window_ms=500)
        self.assertLessEqual(drift["audio_clock_drift_max"], 0)
        self.assertGreater(drift["wall_clock_drift_max"], 1000)
        self.assertIsNotNone(drift["wall_clock_alarm_at_meeting_ms"])


class SpanCheckTests(unittest.TestCase):
    def test_server_window_longer_than_hangover_merges_across_gap(self) -> None:
        flags = _flags([(10, True), (200, False), (10, True)])
        bursts = [(0, 400), (8400, 8800)]
        cfg = spike.GateConfig(preroll_ms=300, hangover_ms=700)
        ok = spike.evaluate_span_check(flags, bursts, cfg, engine_window_ms=500)
        self.assertEqual(ok["crossing_gated_gap"], 0)
        self.assertEqual(ok["merged_bursts"], 0)
        bad = spike.evaluate_span_check(flags, bursts, cfg, engine_window_ms=2000)
        self.assertEqual(bad["merged_bursts"], 1)
        self.assertEqual(bad["crossing_gated_gap"], 1)
        self.assertGreater(bad["max_crossed_gap_ms"], 6000)


class CostTests(unittest.TestCase):
    def test_saving_matches_gap_formula(self) -> None:
        cfg = spike.GateConfig(preroll_ms=300, hangover_ms=700)
        flags = _flags([(125, True), (250, False), (125, True), (250, False), (125, True)])
        row = spike.cost_ab(flags, cfg)
        expected_saved = 2 * (250 - cfg.hangover_frames - cfg.preroll_frames) * spike.FRAME_MS
        self.assertEqual(row["saved_ms"], expected_saved)
        self.assertEqual(row["timeline_ms"], len(flags) * spike.FRAME_MS)
        self.assertEqual(row["sent_ms"] + row["saved_ms"], row["timeline_ms"])
        self.assertEqual(row["keepalive_frames"], 0)
        self.assertEqual(row["open_events"], 3)


class RmsVadTests(unittest.TestCase):
    def test_rms_vad_detects_synthetic_speech(self) -> None:
        flags, _ = spike.generate_pattern(60_000, spike.PROFILES[0], seed=3)
        metrics = spike.rms_vad_validation(flags, threshold=spike.SILENCE_MONITOR_RMS, seed=11)
        self.assertIn(metrics["rms_source"], {"product", "local"})
        self.assertGreaterEqual(metrics["recall_pct"], 95.0)
        self.assertLessEqual(metrics["onset_delay_max_ms"], 120)
        self.assertLessEqual(metrics["false_open_frames"], 5)

    def test_soft_speech_is_missed_by_fixed_threshold(self) -> None:
        flags, _ = spike.generate_pattern(60_000, spike.PROFILES[0], seed=3)
        metrics = spike.rms_vad_validation(flags, threshold=0.003, seed=11, speech_rms=0.002)
        self.assertLess(metrics["recall_pct"], 50.0)


class CliTests(unittest.TestCase):
    def test_run_all_is_deterministic(self) -> None:
        first = spike.run_all(duration_min=2, seed=5, rms_minutes=1)
        second = spike.run_all(duration_min=2, seed=5, rms_minutes=1)
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))

    def test_cli_writes_only_requested_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "metrics.json"
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                rc = spike.main(["--duration-min", "1", "--seed", "5", "--json", str(out)])
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("profiles", data)
            self.assertIn("rms_vad", data)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["metrics.json"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

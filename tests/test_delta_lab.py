"""Comprehensive automated unit & integration tests for RL Delta-Curve Lab."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from urllib import request
import zipfile

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from build_windows_bundle import build_bundle
from rl_curve_lab.curves import (
    VALID_CURVE_FAMILIES,
    CurveConfig,
    apply_deadzone_2d,
    evaluate_curve_1d,
    evaluate_stick_2d,
    speedflip_cone_status,
    steering_curvature,
    supersonic_ratio,
    torque_leakage_pct,
    turning_radius_uu,
)
from rl_curve_lab.delta_engine import DeltaCurveEngine
from rl_curve_lab.lut_compiler import LUT_SIZE, compile_lut, export_lut_bundle, sample_lut
from rl_curve_lab.sources import LaunchLogWatcher
from rl_curve_lab.supervisor import LabSupervisor
from rl_curve_lab.web_scope import WebScopeServer


class TestCurvesAndKinematics(unittest.TestCase):
    def test_odd_symmetry_deadzone_and_bounds_all_families(self) -> None:
        samples = (0.0, 0.02, 0.05, 0.08, 0.25, 0.5, 0.77, 0.99, 1.0)
        for family in VALID_CURVE_FAMILIES:
            cfg = CurveConfig(family=family, deadzone=0.05, exponent=1.35, sensitivity=1.0)
            self.assertEqual(evaluate_curve_1d(0.0, cfg), 0.0)
            self.assertEqual(evaluate_curve_1d(0.049, cfg), 0.0)
            self.assertEqual(evaluate_curve_1d(-0.049, cfg), 0.0)
            self.assertAlmostEqual(evaluate_curve_1d(1.0, cfg), 1.0, places=9)
            self.assertAlmostEqual(evaluate_curve_1d(-1.0, cfg), -1.0, places=9)
            for x in samples:
                pos = evaluate_curve_1d(x, cfg)
                neg = evaluate_curve_1d(-x, cfg)
                self.assertAlmostEqual(pos, -neg, places=9, msg=f"Asymmetry in {family} at x={x}")
                self.assertLessEqual(abs(pos), 1.0)

    def test_2d_deadzone_cross_vs_circle(self) -> None:
        # Cross clamps small axial component independently
        cx, cy = apply_deadzone_2d(0.04, 0.60, 0.05, shape="cross")
        self.assertEqual(cx, 0.0)
        self.assertGreater(cy, 0.5)

        # Circle preserves angle when radial magnitude exceeds deadzone
        rx, ry = apply_deadzone_2d(0.04, 0.60, 0.05, shape="circle")
        self.assertGreater(rx, 0.0)
        self.assertAlmostEqual(math.atan2(rx, ry), math.atan2(0.04, 0.60), places=9)

        # Inside circle deadzone returns true zero
        self.assertEqual(apply_deadzone_2d(0.03, 0.03, 0.05, shape="circle"), (0.0, 0.0))

        cfg = CurveConfig(deadzone=0.05, deadzone_shape="circle")
        sx, sy = evaluate_stick_2d(0.3, -0.7, cfg)
        nx, ny = evaluate_stick_2d(-0.3, 0.7, cfg)
        self.assertAlmostEqual(sx, -nx, places=9)
        self.assertAlmostEqual(sy, -ny, places=9)

    def test_rl_curvature_supersonic_leakage_and_speedflip_cone(self) -> None:
        self.assertAlmostEqual(steering_curvature(0.0), 0.00690, places=6)
        self.assertAlmostEqual(steering_curvature(1000.0), 0.00235, places=6)
        self.assertAlmostEqual(steering_curvature(2300.0), 0.00088, places=6)
        self.assertAlmostEqual(turning_radius_uu(0.0), 1.0 / 0.00690, places=4)
        self.assertGreater(turning_radius_uu(2300.0), turning_radius_uu(500.0))

        self.assertEqual(supersonic_ratio(2100.0), 0.0)
        self.assertAlmostEqual(supersonic_ratio(2250.0), 0.5, places=9)
        self.assertEqual(supersonic_ratio(2400.0), 1.0)

        self.assertEqual(torque_leakage_pct(0.0, 0.0, 0.0), 0.0)
        self.assertAlmostEqual(torque_leakage_pct(0.6, 0.8, 0.0), 0.0, places=9)
        self.assertAlmostEqual(torque_leakage_pct(0.6, 0.8, 1.0), 50.0, places=9)

        # 35 deg diagonal at mag ~1.0 is inside cone
        s = math.sin(math.radians(35.0))
        p = math.cos(math.radians(35.0))
        self.assertTrue(speedflip_cone_status(s, p, 0.50)["in_cone"])
        self.assertTrue(speedflip_cone_status(-s, p, 0.50)["in_cone"])
        # Too small magnitude fails dodge deadzone
        self.assertFalse(speedflip_cone_status(0.2 * s, 0.2 * p, 0.50)["in_cone"])
        # 15 deg is outside 30-42 deg cone
        self.assertFalse(speedflip_cone_status(math.sin(math.radians(15.0)), math.cos(math.radians(15.0)), 0.50)["in_cone"])


class TestDeltaEngine(unittest.TestCase):
    def test_exact_dt_invariance_across_tick_rates(self) -> None:
        total_t = 0.1
        tau_s = 0.02
        results: dict[int, float] = {}
        expected = 1.0 - math.exp(-total_t / tau_s)
        for hz in (60, 120, 240, 1000):
            eng = DeltaCurveEngine(CurveConfig(family="power", deadzone=0.0, exponent=1.0), tau_s=tau_s)
            dt = total_t / hz
            last = None
            for _ in range(hz):
                last = eng.step(1.0, 0.0, 0.0, 1200.0, dt_override_s=dt)
            assert last is not None
            results[hz] = last.smooth_steer
            self.assertLess(abs(last.smooth_steer - expected), 1e-10, f"Mismatch at {hz} Hz")

        base = results[1000]
        for hz, val in results.items():
            self.assertLess(abs(val - base), 1e-10, f"dt invariance failed for {hz} Hz")

    def test_first_and_second_derivatives_with_dt(self) -> None:
        # Linear ramp y(t) = 2*t -> dy/dt = 2.0, d2y/dt2 = 0.0
        eng_lin = DeltaCurveEngine(CurveConfig(deadzone=0.0, exponent=1.0), tau_s=0.0)
        dt = 0.01
        for k in range(1, 6):
            tel = eng_lin.step(2.0 * k * dt, 0.0, 0.0, 1000.0, dt_override_s=dt)
            if k >= 2:
                self.assertAlmostEqual(tel.d_steer_dt, 2.0, places=9)
                self.assertAlmostEqual(tel.d2_steer_dt2, 0.0, places=9)

        # Quadratic ramp y(t) = 5 * t^2 -> discrete second diff is exactly 2*5 = 10.0
        eng_quad = DeltaCurveEngine(CurveConfig(deadzone=0.0, exponent=1.0), tau_s=0.0)
        for k in range(1, 6):
            tel = eng_quad.step(5.0 * (k * dt) ** 2, 0.0, 0.0, 1000.0, dt_override_s=dt)
            if k >= 3:
                self.assertAlmostEqual(tel.d2_steer_dt2, 10.0, places=7)

    def test_friction_bleed_trigger(self) -> None:
        eng = DeltaCurveEngine(CurveConfig(deadzone=0.0, exponent=1.0), tau_s=0.0)
        tel_low = eng.step(0.95, 0.0, 0.0, 2100.0, dt_override_s=0.004)
        self.assertFalse(tel_low.friction_bleed)
        tel_hi = eng.step(0.95, 0.0, 0.0, 2280.0, dt_override_s=0.004)
        self.assertTrue(tel_hi.friction_bleed)


class TestLUTCompiler(unittest.TestCase):
    def test_4096_lut_accuracy_determinism_and_exports(self) -> None:
        for family in VALID_CURVE_FAMILIES:
            cfg = CurveConfig(family=family, deadzone=0.05, exponent=1.35)
            lut = compile_lut(cfg, size=LUT_SIZE)
            self.assertEqual(lut.size, 4096)
            self.assertEqual(len(lut.values), 4096)
            self.assertLess(lut.max_abs_error, 1e-4, f"LUT error too high for {family}: {lut.max_abs_error}")
            if family == "power":
                self.assertLess(lut.max_abs_error, 1e-5, f"Power LUT error too high: {lut.max_abs_error}")
            lut2 = compile_lut(cfg, size=LUT_SIZE)
            self.assertEqual(lut.checksum_sha256, lut2.checksum_sha256)
            self.assertAlmostEqual(sample_lut(lut.values, 0.0), 0.0, places=6)

        with tempfile.TemporaryDirectory() as tmp:
            lut = compile_lut(CurveConfig(family="power", deadzone=0.05, exponent=1.35))
            written = export_lut_bundle(lut, Path(tmp))
            names = {p.name for p in written}
            self.assertEqual(
                names,
                {"curve_lut_4096.json", "curve_lut_4096.hpp", "curve_lut_4096.rs", "curve_lut_4096.lua"},
            )
            j = json.loads((Path(tmp) / "curve_lut_4096.json").read_text(encoding="utf-8"))
            self.assertEqual(j["size"], 4096)
            self.assertEqual(len(j["values"]), 4096)
            self.assertEqual(j["checksum_sha256"], lut.checksum_sha256)
            self.assertIn("constexpr float RL_CURVE_LUT[4096]", (Path(tmp) / "curve_lut_4096.hpp").read_text(encoding="utf-8"))
            self.assertIn("pub const RL_CURVE_LUT: [f32; 4096]", (Path(tmp) / "curve_lut_4096.rs").read_text(encoding="utf-8"))
            self.assertIn("M.SIZE = 4096", (Path(tmp) / "curve_lut_4096.lua").read_text(encoding="utf-8"))


class TestLogWatcherWebAndBundle(unittest.TestCase):
    def test_launch_log_watcher_transitions_and_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "Launch.log"
            log_file.write_text("Init: Rocket League started\nLoadMap: DFHStadium_P\n", encoding="utf-8")
            watcher = LaunchLogWatcher(log_path=log_file)
            st = watcher.poll()
            self.assertTrue(st["exists"])
            self.assertEqual(st["map_name"], "DFHStadium_P")
            self.assertEqual(st["match_state"], "IN_MATCH")

            # Append training transition
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("Log: Freeplay LoadMap: Park_P\n")
            st2 = watcher.poll()
            self.assertEqual(st2["map_name"], "Park_P")
            self.assertEqual(st2["match_state"], "TRAINING")

            # Simulate log rotation / truncation
            log_file.write_text("LoadMap: Menu_Main_P\n", encoding="utf-8")
            st3 = watcher.poll()
            self.assertEqual(st3["map_name"], "Menu_Main_P")
            self.assertEqual(st3["match_state"], "MENU")

    def test_web_scope_routes_and_sse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sup = LabSupervisor(root_dir=tmp, mode="sim", enable_tui=False, enable_web=False)
            sup.engine.step(0.5, 0.7, 0.1, 1800.0, dt_override_s=0.004)
            server = WebScopeServer(
                get_state=sup.get_state_snapshot,
                apply_config=sup.apply_config,
                export_lut=sup.export_current_lut,
                host="127.0.0.1",
                port=0,
                stream_interval_s=0.03,
            )
            url = server.start()
            try:
                html = request.urlopen(f"{url}/", timeout=3).read().decode("utf-8")
                self.assertIn("RL Delta-Curve Lab", html)

                st = json.loads(request.urlopen(f"{url}/api/state", timeout=3).read().decode("utf-8"))
                old_hash = st["lut"]["checksum_sha256"]

                req = request.Request(
                    f"{url}/api/config",
                    data=json.dumps({"family": "s_curve", "exponent": 1.8, "tau_ms": 20}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                updated = json.loads(request.urlopen(req, timeout=3).read().decode("utf-8"))
                self.assertEqual(updated["config"]["family"], "s_curve")
                self.assertNotEqual(updated["lut"]["checksum_sha256"], old_hash)

                exp_req = request.Request(f"{url}/api/export-lut", data=b"", method="POST")
                exported = json.loads(request.urlopen(exp_req, timeout=3).read().decode("utf-8"))
                self.assertEqual(len(exported["files"]), 4)

                # Verify SSE emits a valid data: JSON frame
                with request.urlopen(f"{url}/api/stream", timeout=3) as resp:
                    line = resp.readline().decode("utf-8")
                    self.assertTrue(line.startswith("data: "), f"Unexpected SSE line: {line!r}")
                    frame = json.loads(line[6:])
                    self.assertIn("lut", frame)
            finally:
                server.stop()
                sup.logger.close()

    def test_supervisor_headless_run_and_bundle_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sup = LabSupervisor(
                root_dir=tmp,
                mode="sim",
                maneuver="speedflip",
                target_hz=120,
                enable_tui=False,
                enable_web=False,
                duration_s=0.45,
            )
            summary = sup.run()
            self.assertGreater(summary["stats"]["tick_count"], 20)
            self.assertTrue(Path(summary["summary_path"]).is_file())
            jsonl = Path(tmp) / "logs" / "delta_telemetry.jsonl"
            self.assertTrue(jsonl.is_file())
            lines = jsonl.read_text(encoding="utf-8").strip().splitlines()
            self.assertGreater(len(lines), 20)

        bundle_path, expected_sha, count = build_bundle(ROOT_DIR)
        self.assertTrue(bundle_path.is_file())
        self.assertGreater(count, 8)
        text = bundle_path.read_text(encoding="utf-8")
        m_sha = re.search(r'\$ExpectedSha256 = "([0-9a-f]{64})"', text)
        m_b64 = re.search(r'\$PayloadBase64 = @"\s*(.*?)\s*"@', text, flags=re.DOTALL)
        self.assertIsNotNone(m_sha)
        self.assertIsNotNone(m_b64)
        raw_zip = base64.b64decode(re.sub(r"\s+", "", m_b64.group(1)))
        self.assertEqual(hashlib.sha256(raw_zip).hexdigest(), expected_sha)
        self.assertEqual(m_sha.group(1), expected_sha)
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            names = set(zf.namelist())
            for req_file in (
                "launch_rl_delta_lab.py",
                "bootstrap_windows.ps1",
                "rl_curve_lab/curves.py",
                "rl_curve_lab/delta_engine.py",
                "rl_curve_lab/lut_compiler.py",
                "rl_curve_lab/web_scope.py",
            ):
                self.assertIn(req_file, names)


if __name__ == "__main__":
    unittest.main()

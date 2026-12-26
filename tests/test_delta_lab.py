"""Comprehensive automated unit & integration tests for RL Delta-Curve Lab."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
from pathlib import Path
import re
import socket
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
    eval_newton_polynomial,
    evaluate_curve_1d,
    evaluate_stick_2d,
    newton_divided_differences,
    speedflip_cone_status,
    steering_curvature,
    supersonic_ratio,
    torque_leakage_pct,
    turning_radius_uu,
)
from rl_curve_lab.delta_engine import DeltaCurveEngine
from rl_curve_lab.lut_compiler import LUT_SIZE, compile_lut, export_lut_bundle, sample_lut
from rl_curve_lab.newton_euler import (
    NewtonEulerParams,
    NewtonEulerSolver,
    aerodynamic_drag_force,
    aerodynamic_drag_power,
    terminal_velocity,
)
from rl_curve_lab.sources import LaunchLogWatcher
from rl_curve_lab.supervisor import LabSupervisor
from rl_curve_lab.telemetry_bridge import TelemetryBridge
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
            jsonl = Path(tmp) / "logs" / "delta_telemetry.json"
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
                "rl_curve_lab/rl_physics.py",
                "rl_curve_lab/tainput_sync.py",
                "rl_curve_lab/replay_pipeline.py",
                "rl_curve_lab/benchmark.py",
                "windows_dx_hud/RLDeltaDxHud.cs",
                "windows_dx_hud/launch_dx_hud.ps1",
                "windows_dx_hud/RLReplayBridge.ps1",
            ):
                self.assertIn(req_file, names)
            for fname in names:
                self.assertFalse(fname.endswith(".exe"), f"Binary exe leaked into bundle: {fname}")
                self.assertFalse(fname.endswith(".replay"), f"Replay leaked into bundle: {fname}")


class TestNewtonAndBridge(unittest.TestCase):
    def test_newton_divided_differences_exactness_and_lut(self) -> None:
        xs = [0.0, 0.25, 0.5, 0.75, 1.0]
        ys = [x**3 - 0.5 * x**2 + 0.5 * x for x in xs]
        coeffs = newton_divided_differences(xs, ys)
        for x, y in zip(xs, ys):
            self.assertLess(abs(eval_newton_polynomial(x, xs, coeffs) - y), 1e-12)
        for test_x in (0.12, 0.37, 0.63, 0.88):
            expected = test_x**3 - 0.5 * test_x**2 + 0.5 * test_x
            self.assertLess(abs(eval_newton_polynomial(test_x, xs, coeffs) - expected), 1e-12)

        cfg = CurveConfig(family="newton_poly", deadzone=0.05)
        self.assertEqual(evaluate_curve_1d(0.0, cfg), 0.0)
        self.assertAlmostEqual(evaluate_curve_1d(0.6, cfg), -evaluate_curve_1d(-0.6, cfg), places=9)
        lut_dz = compile_lut(cfg, size=LUT_SIZE)
        self.assertLess(lut_dz.max_abs_error, 1e-4)
        lut_smooth = compile_lut(CurveConfig(family="newton_poly", deadzone=0.0), size=LUT_SIZE)
        self.assertLess(lut_smooth.max_abs_error, 1e-6)

    def test_newton_euler_zero_gyro_and_dt_invariant_damping(self) -> None:
        iso = NewtonEulerParams(
            mass=100.0,
            inertia=(40.0, 40.0, 40.0),
            torque_gain=(200.0, 200.0, 200.0),
            damping=(8.0, 8.0, 8.0),
            max_omega=10.0,
            side_slip_scale=0.2,
        )
        solver = NewtonEulerSolver(params=iso)
        solver.reset(wx=1.2, wy=-0.8, wz=0.5)
        st = solver.step(steer=0.4, pitch=0.3, roll=-0.2, speed_uu=1200.0, force_net=0.0, dt_s=0.005)
        self.assertAlmostEqual(st.gyro_x, 0.0, places=12)
        self.assertAlmostEqual(st.gyro_y, 0.0, places=12)
        self.assertAlmostEqual(st.gyro_z, 0.0, places=12)

        total_t = 0.2
        zeta = 6.0
        expected = 3.0 * math.exp(-zeta * total_t)
        for hz in (60, 120, 240, 1000):
            p = NewtonEulerParams(
                mass=180.0,
                inertia=(55.0, 75.0, 85.0),
                torque_gain=(380.0, 180.0, 460.0),
                damping=(zeta, zeta, zeta),
                max_omega=5.5,
                side_slip_scale=0.18,
            )
            s = NewtonEulerSolver(params=p)
            s.reset(wx=3.0, wy=3.0, wz=3.0)
            dt = total_t / hz
            for _ in range(hz):
                out = s.step(0.0, 0.0, 0.0, 1500.0, 0.0, dt)
            self.assertLess(abs(out.wx - expected), 1e-10, f"Damping drift at {hz} Hz")
            self.assertLess(abs(out.wz - expected), 1e-10, f"Damping drift at {hz} Hz")

    def test_telemetry_bridge_udp_and_atomic_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            recv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            recv.bind(("127.0.0.1", 0))
            recv.settimeout(2.0)
            udp_port = recv.getsockname()[1]
            state_file = Path(tmp) / "newton_bridge_state.json"
            bridge = TelemetryBridge(state_path=state_file, udp_host="127.0.0.1", udp_port=udp_port, min_interval_s=0.0)
            try:
                payload = {"ts": "12:00:00", "event": "TICK", "engine": True, "curve_family": "newton_poly"}
                self.assertTrue(bridge.publish(payload, force=True))
                raw_pkt, _ = recv.recvfrom(4096)
                decoded_pkt = json.loads(raw_pkt.decode("utf-8"))
                self.assertEqual(decoded_pkt["curve_family"], "newton_poly")
                self.assertTrue(state_file.is_file())
                decoded_file = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertEqual(decoded_file["event"], "TICK")
                self.assertEqual(decoded_file["engine"], True)
            finally:
                bridge.close()
                recv.close()

    def test_web_scope_engine_toggle_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sup = LabSupervisor(root_dir=tmp, mode="sim", enable_tui=False, enable_web=False, udp_port=0)
            server = WebScopeServer(
                get_state=sup.get_state_snapshot,
                apply_config=sup.apply_config,
                export_lut=sup.export_current_lut,
                set_engine_enabled=sup.set_engine_enabled,
                get_replays=sup.replay_pipeline.status,
                scan_replays=sup.scan_replays_now,
                host="127.0.0.1",
                port=0,
            )
            url = server.start()
            try:
                off_req = request.Request(
                    f"{url}/api/engine",
                    data=json.dumps({"enabled": False}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                off_res = json.loads(request.urlopen(off_req, timeout=3).read().decode("utf-8"))
                self.assertFalse(off_res["engine_enabled"])
                bridge_json = json.loads((Path(tmp) / "logs" / "newton_bridge_state.json").read_text(encoding="utf-8"))
                self.assertEqual(bridge_json["event"], "PAUSED")
                self.assertFalse(bridge_json["engine"])

                on_req = request.Request(
                    f"{url}/api/engine",
                    data=json.dumps({"enabled": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                on_res = json.loads(request.urlopen(on_req, timeout=3).read().decode("utf-8"))
                self.assertTrue(on_res["engine_enabled"])

                rep = json.loads(request.urlopen(f"{url}/api/replays", timeout=3).read().decode("utf-8"))
                self.assertIn("parsed_count", rep)
                scan_req = request.Request(f"{url}/api/replays/scan", data=b"{}", method="POST")
                scan_res = json.loads(request.urlopen(scan_req, timeout=3).read().decode("utf-8"))
                self.assertIn("newly_processed", scan_res)
            finally:
                server.stop()
                sup.bridge.close()
                sup.logger.close()

    def test_pure_lua_module_has_symbolic_math_and_no_injection_tokens(self) -> None:
        lua_path = ROOT_DIR / "lua" / "newton_curve_bridge.lua"
        self.assertTrue(lua_path.is_file())
        content = lua_path.read_text(encoding="utf-8")
        for symbol in (
            "M.divided_differences",
            "M.eval_newton_poly",
            "M.step_newton_euler",
            "M.sample_lut",
            "M.eval_exponential",
            "M.eval_speed_exp",
            "M.rl_throttle_accel",
            "M.step_rl_air_control",
        ):
            self.assertIn(symbol, content)
        for forbidden in ("SendInput", "SetWindowsHookEx", "keybd_event", "mouse_event", "WriteProcessMemory"):
            self.assertNotIn(forbidden, content)

    def test_newton_aero_drag_and_power_laws(self) -> None:
        rho, cd, area = 1.225, 0.32, 2.1
        v = 15.0
        f1 = aerodynamic_drag_force(v, rho, cd, area)
        f2 = aerodynamic_drag_force(2.0 * v, rho, cd, area)
        self.assertLess(abs(f2 - 4.0 * f1), 1e-10)
        self.assertLess(abs(aerodynamic_drag_force(-v, rho, cd, area) + f1), 1e-10)

        p1 = aerodynamic_drag_power(v, rho, cd, area)
        p2 = aerodynamic_drag_power(2.0 * v, rho, cd, area)
        self.assertLess(abs(p2 - 8.0 * p1), 1e-10)

        f_drive = 450.0
        vt = terminal_velocity(f_drive, rho, cd, area)
        self.assertLess(abs(aerodynamic_drag_force(vt, rho, cd, area) - f_drive), 1e-10)

        params = NewtonEulerParams.default_preset()
        solver = NewtonEulerSolver(params=params)
        st = solver.step(steer=0.6, pitch=-0.3, roll=0.2, speed_uu=2000.0, force_net=600.0, dt_s=0.004)
        v_si = 2000.0 * params.unit_scale
        expected_rot = st.tau_x * st.wx + st.tau_y * st.wy + st.tau_z * st.wz
        expected_total = st.net_force_n * v_si + expected_rot
        self.assertLess(abs(st.mechanical_power - expected_total), 1e-10)
        self.assertGreater(st.drag_force_n, 0.0)
        self.assertGreater(st.drag_power_w, 0.0)

        from rl_curve_lab.web_scope import WEB_SCOPE_HTML

        self.assertIn("speed_exp", WEB_SCOPE_HTML)
        self.assertIn("FIXED 0..12", WEB_SCOPE_HTML)
        self.assertIn("visibilitychange", WEB_SCOPE_HTML)


def _pack_fstring(s: str) -> bytes:
    raw = s.encode("latin-1") + b"\x00"
    return __import__("struct").pack("<i", len(raw)) + raw


def _pack_prop(name: str, ptype: str, payload: bytes, size_override: int | None = None) -> bytes:
    import struct

    sz = len(payload) if size_override is None else size_override
    return _pack_fstring(name) + _pack_fstring(ptype) + struct.pack("<Q", sz) + payload


def _build_synthetic_ue3_replay() -> bytes:
    import struct

    goal_item = (
        _pack_prop("frame", "IntProperty", struct.pack("<i", 450))
        + _pack_prop("PlayerName", "StrProperty", _pack_fstring("TesterA"))
        + _pack_prop("PlayerTeam", "IntProperty", struct.pack("<i", 0))
        + _pack_fstring("None")
    )
    player_item = (
        _pack_prop("Name", "StrProperty", _pack_fstring("TesterA"))
        + _pack_prop("Platform", "ByteProperty", _pack_fstring("OnlinePlatform") + _pack_fstring("OnlinePlatform_Steam"))
        + _pack_prop("Team", "IntProperty", struct.pack("<i", 0))
        + _pack_prop("Score", "IntProperty", struct.pack("<i", 620))
        + _pack_prop("Goals", "IntProperty", struct.pack("<i", 1))
        + _pack_prop("Assists", "IntProperty", struct.pack("<i", 0))
        + _pack_prop("Saves", "IntProperty", struct.pack("<i", 2))
        + _pack_prop("Shots", "IntProperty", struct.pack("<i", 3))
        + _pack_prop("bBot", "BoolProperty", struct.pack("<B", 0))
        + _pack_fstring("None")
    )
    props = (
        _pack_prop("MapName", "NameProperty", _pack_fstring("DFHStadium_P"))
        + _pack_prop("PlayerName", "StrProperty", _pack_fstring("TesterA"))
        + _pack_prop("ReplayName", "StrProperty", _pack_fstring("V2Test"))
        + _pack_prop("Date", "StrProperty", _pack_fstring("2026-12-23 18-00-00"))
        + _pack_prop("MatchType", "NameProperty", _pack_fstring("Online"))
        + _pack_prop("TeamSize", "IntProperty", struct.pack("<i", 1))
        + _pack_prop("Team0Score", "IntProperty", struct.pack("<i", 1))
        + _pack_prop("Team1Score", "IntProperty", struct.pack("<i", 0))
        + _pack_prop("NumFrames", "IntProperty", struct.pack("<i", 900))
        + _pack_prop("RecordFPS", "FloatProperty", struct.pack("<f", 30.0))
        + _pack_prop("Goals", "ArrayProperty", struct.pack("<I", 1) + goal_item)
        + _pack_prop("PlayerStats", "ArrayProperty", struct.pack("<I", 1) + player_item)
        + _pack_fstring("None")
    )
    header = struct.pack("<III", 868, 32, 7) + _pack_fstring("TAGame.Replay_Soccar_TA") + props
    body_payload = (
        struct.pack("<I", 1)
        + _pack_fstring("DFHStadium_P")
        + struct.pack("<I", 2)
        + struct.pack("<fII", 0.0, 0, 0)
        + struct.pack("<fII", 15.0, 450, 128)
        + struct.pack("<I", 16)
        + (b"\xAB" * 16)
    )
    return struct.pack("<II", len(header), 0x12345678) + header + struct.pack("<II", len(body_payload), 0x87654321) + body_payload


class TestV20PhysicsTAInputReplaysAndDx(unittest.TestCase):
    def test_exponential_and_speed_exp_curves(self) -> None:
        from rl_curve_lab.curves import effective_speed_exp_k, eval_exponential, eval_speed_exp

        # Smooth linear limit at k = 0
        for a in (0.0, 0.25, 0.5, 0.75, 1.0):
            self.assertAlmostEqual(eval_exponential(a, 0.0), a, places=12)
            self.assertAlmostEqual(eval_exponential(a, 1e-8), a, places=6)

        # Positive k bows below linear; negative k bows above linear
        self.assertLess(eval_exponential(0.5, 3.0), 0.5)
        self.assertGreater(eval_exponential(0.5, -3.0), 0.5)

        # Speed coupling increases k monotonically with speed
        k_low = effective_speed_exp_k(0.0, 1.0, 3.0)
        k_hi = effective_speed_exp_k(2300.0, 1.0, 3.0)
        self.assertGreater(k_hi, k_low)
        self.assertLess(eval_speed_exp(0.5, 2300.0, 1.0, 3.0), eval_speed_exp(0.5, 0.0, 1.0, 3.0))

        # Odd symmetry & LUT accuracy for both new families
        for fam in ("exponential", "speed_exp"):
            cfg = CurveConfig(family=fam, deadzone=0.05, exp_k=2.5, speed_coupling=2.5)
            self.assertAlmostEqual(evaluate_curve_1d(0.6, cfg), -evaluate_curve_1d(-0.6, cfg), places=9)
            lut = compile_lut(cfg, size=LUT_SIZE)
            self.assertLess(lut.max_abs_error, 1e-4)

    def test_rl_physics_throttle_boost_lift_damping_and_flip_cancel(self) -> None:
        from rl_curve_lab.rl_physics import (
            RLPhysicsEngine,
            RLPhysicsParams,
            clamp_spherical_omega,
            exact_linear_damped_step,
            rl_throttle_accel,
        )

        p = RLPhysicsParams.default_preset()
        self.assertEqual(p.gravity_z, -650.0)
        self.assertAlmostEqual(rl_throttle_accel(0.0, 1.0, False, False, p), 1600.0, places=4)
        self.assertAlmostEqual(rl_throttle_accel(1400.0, 1.0, False, False, p), 160.0, places=4)
        self.assertAlmostEqual(rl_throttle_accel(1410.0, 1.0, False, False, p), 0.0, places=4)
        self.assertAlmostEqual(rl_throttle_accel(1500.0, 1.0, True, False, p), 991.6667, places=3)
        self.assertAlmostEqual(rl_throttle_accel(1000.0, 0.0, False, True, p), -3500.0, places=4)
        self.assertAlmostEqual(rl_throttle_accel(1000.0, 0.0, False, False, p), -525.0, places=4)

        # Exact dt-invariance across 60 / 120 / 240 / 1000 Hz
        total_t = 0.15
        tr, dr = p.air_torque[0], p.air_damping[0]
        expected = (tr / dr) * (1.0 - math.exp(-dr * total_t))
        for hz in (60, 120, 240, 1000):
            w = 0.0
            dt = total_t / hz
            for _ in range(hz):
                w = exact_linear_damped_step(w, tr, dr, dt)
            self.assertLess(abs(w - expected), 1e-10)

        # Spherical cap ||omega|| <= 5.5
        wx, wy, wz = clamp_spherical_omega(5.0, 5.0, 5.0, 5.5)
        self.assertAlmostEqual(math.sqrt(wx * wx + wy * wy + wz * wz), 5.5, places=10)

        # Boost economy burns 100/3 per s -> empty after 3.0s (360 ticks @ 120 Hz) and disables thrust on next tick
        eng = RLPhysicsEngine(params=p)
        for _ in range(360):
            st = eng.step(0.0, 0.0, 0.0, 2300.0, throttle=1.0, boost=True, dt_s=1.0 / 120.0)
        self.assertAlmostEqual(st.boost_amount, 0.0, places=4)
        self.assertGreater(st.boost_wasted_at_supersonic, 99.0)
        st_empty = eng.step(0.0, 0.0, 0.0, 2300.0, throttle=1.0, boost=True, dt_s=1.0 / 120.0)
        self.assertEqual(st_empty.boost_amount, 0.0)
        self.assertFalse(st_empty.boost_active)

        # Fast-aerial jump lift + second jump + vertical boost projection vs -650 gravity
        eng.reset(boost_amount=100.0)
        s1 = eng.step(0.0, 0.0, 0.0, 1000.0, jump=True, dt_s=0.01)
        self.assertFalse(s1.grounded)
        self.assertGreater(s1.vel_z_uu, 280.0)
        eng.step(0.0, 0.0, 0.0, 1000.0, jump=False, dt_s=0.05)
        s2 = eng.step(0.0, 0.0, 0.0, 1000.0, jump=True, boost=True, dt_s=0.01)
        self.assertEqual(s2.jumps_used, 2)
        self.assertGreater(s2.pos_z_uu, 0.0)

        # Flip Cancel zeroes wy while preserving roll wx
        eng.reset(boost_amount=100.0)
        eng.step(0.6, 0.8, 0.5, 1400.0, jump=True, dt_s=0.01)
        eng.step(0.6, 0.8, 0.5, 1400.0, jump=False, dt_s=0.01)
        eng.step(0.6, 0.8, 0.5, 1400.0, jump=True, dodge=True, dt_s=0.01)
        sc = eng.step(0.2, -0.95, 0.8, 1600.0, jump=False, dodge=False, dt_s=0.01)
        self.assertTrue(sc.flip_cancel_active)
        self.assertEqual(sc.wy, 0.0)

    def test_tainput_sync_readonly_and_pro_profile_loader(self) -> None:
        from rl_curve_lab.tainput_sync import TAInputSyncWatcher, export_sync_snippet, load_pro_profile_json

        sample_ini = """[TAGame.PlayerInput_TA]
GamepadDeadzone=0.08
DodgeInputThreshold=0.62
SteeringSensitivity=1.45
AerialSensitivity=1.30
KeyboardInputAccelerationTime=0.00
KeyboardAerialSafety=False
PCBindings=( Action="ThrottleForward", Key="W" )
PCBindings=( Action="Boost", Key="LeftMouseButton" )
PCBindings=( Action="Jump", Key="RightMouseButton" )
"""
        with tempfile.TemporaryDirectory() as tmp:
            ini_path = Path(tmp) / "TAInput.ini"
            ini_path.write_text(sample_ini, encoding="utf-8")
            orig_bytes = ini_path.read_bytes()

            watcher = TAInputSyncWatcher(custom_path=ini_path)
            changed, prof = watcher.poll()
            self.assertTrue(changed)
            assert prof is not None
            self.assertTrue(prof.exists)
            self.assertAlmostEqual(prof.gamepad_deadzone, 0.08)
            self.assertAlmostEqual(prof.dodge_deadzone, 0.62)
            self.assertAlmostEqual(prof.steering_sensitivity, 1.45)
            self.assertAlmostEqual(prof.aerial_sensitivity, 1.30)
            self.assertEqual(prof.pc_bindings.get("Boost"), ["LeftMouseButton"])

            patch = watcher.to_curve_patch(prof)
            self.assertEqual(patch["deadzone"], 0.08)
            self.assertEqual(patch["tau_ms"], 0.0)

            snip = export_sync_snippet(CurveConfig(family="speed_exp"), 0.0, prof, Path(tmp) / "exports")
            self.assertTrue(snip.is_file())
            self.assertIn("GamepadDeadzone=0.0500", snip.read_text(encoding="utf-8"))

            # Source TAInput.ini must remain byte-for-byte untouched
            self.assertEqual(ini_path.read_bytes(), orig_bytes)

            # Missing file reports exists=False honestly
            missing = TAInputSyncWatcher(custom_path=Path(tmp) / "missing.ini")
            _, mprof = missing.poll()
            assert mprof is not None
            self.assertFalse(mprof.exists)

        loaded = load_pro_profile_json(ROOT_DIR / "profiles" / "pro_profile_template.json")
        self.assertIn("patch", loaded)
        self.assertEqual(loaded["patch"]["family"], "speed_exp")

    def test_replay_pipeline_verified_move_parse_and_exports(self) -> None:
        from rl_curve_lab.replay_pipeline import ReplayPipelineWatcher

        raw_replay = _build_synthetic_ue3_replay()
        expected_sha = hashlib.sha256(raw_replay).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            demos = Path(tmp) / "Demos"
            archive = Path(tmp) / "archive"
            exports = Path(tmp) / "exports"
            demos.mkdir()
            src = demos / "sample_match.replay"
            src.write_bytes(raw_replay)

            watcher = ReplayPipelineWatcher(
                demos_dir=demos,
                archive_dir=archive,
                exports_dir=exports,
                action="move",
                settle_polls=2,
            )
            # First poll records stability signature; does not move yet
            self.assertEqual(watcher.scan_once(), [])
            self.assertTrue(src.is_file())

            # Second poll verifies SHA-256, moves to archive, parses header/body, exports JSON+CSV
            moved = watcher.scan_once()
            self.assertEqual(len(moved), 1)
            self.assertFalse(src.exists())
            archived = archive / "sample_match.replay"
            self.assertTrue(archived.is_file())
            self.assertEqual(hashlib.sha256(archived.read_bytes()).hexdigest(), expected_sha)

            item = moved[0]
            self.assertTrue(item["header_ok"])
            self.assertEqual(item["map_name"], "DFHStadium_P")
            self.assertEqual(item["player_name"], "TesterA")
            self.assertEqual(item["team0_score"], 1)
            self.assertEqual(item["num_frames"], 900)
            self.assertAlmostEqual(item["duration_s"], 30.0, places=2)
            self.assertEqual(item["keyframes_count"], 2)
            self.assertEqual(item["netstream_bytes"], 16)
            self.assertFalse(item["netstream_decoded"])

            self.assertTrue((exports / "sample_match.json").is_file())
            self.assertTrue((exports / "sample_match_players.csv").is_file())
            self.assertTrue((exports / "sample_match_goals.csv").is_file())
            self.assertTrue((exports / "replays_index.json").is_file())
            self.assertTrue((exports / "replays_summary.csv").is_file())

    def test_zero_fake_values_in_live_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sup = LabSupervisor(
                root_dir=tmp,
                mode="live",
                enable_tui=False,
                enable_web=False,
                udp_port=0,
                tainput_path=Path(tmp) / "no_tainput.ini",
                demos_dir=Path(tmp) / "no_demos",
                duration_s=0.15,
            )
            summary = sup.run()
            last = summary["stats"]["last"]
            self.assertIsNotNone(last)
            # On headless VM with no hardware input, live mode reports genuine 0.0 idle (never fake sine waves)
            self.assertEqual(last["raw_steer"], 0.0)
            self.assertEqual(last["speed_uu"], 0.0)
            self.assertNotIn("sim:", last["source_name"])
            self.assertFalse(summary["tainput"]["exists"])

    def test_windows_dx_hud_and_ps_scripts_ascii_cs5_and_safety(self) -> None:
        files = [
            ROOT_DIR / "bootstrap_windows.ps1",
            ROOT_DIR / "windows_dx_hud" / "RLDeltaDxHud.cs",
            ROOT_DIR / "windows_dx_hud" / "launch_dx_hud.ps1",
            ROOT_DIR / "windows_dx_hud" / "RLReplayBridge.ps1",
        ]
        forbidden = (
            "SendInput",
            "SetWindowsHookEx",
            "WriteProcessMemory",
            "CreateRemoteThread",
            "IDXGISwapChain",
            "OpenProcess",
            "keybd_event",
            "mouse_event",
        )
        for path in files:
            self.assertTrue(path.is_file(), f"Missing {path}")
            raw = path.read_bytes()
            non_ascii = [b for b in raw if b > 127]
            self.assertEqual(non_ascii, [], f"Non-ASCII bytes found in {path.name}")
            txt = raw.decode("ascii")
            for tok in forbidden:
                self.assertNotIn(tok, txt, f"Forbidden token {tok} found in {path.name}")

        cs_txt = (ROOT_DIR / "windows_dx_hud" / "RLDeltaDxHud.cs").read_text(encoding="ascii")
        # Guard against C# 6+ syntax incompatible with .NET Framework 4.x csc.exe
        for bad_cs in ('$"', "?.", "out var ", "nameof("):
            self.assertNotIn(bad_cs, cs_txt, f"C# 6+ syntax {bad_cs!r} found in RLDeltaDxHud.cs")
        # Guard against shell execution inside the DirectX HUD process
        for bad_exec in ("Process.Start", "cmd.exe", "powershell"):
            self.assertNotIn(bad_exec.lower(), cs_txt.lower(), f"Disallowed shell token {bad_exec!r} in RLDeltaDxHud.cs")
        self.assertIn("CultureInfo.InvariantCulture", cs_txt)
        self.assertIn("RenderCapability.Tier", cs_txt)

        from rl_curve_lab.web_scope import WEB_SCOPE_HTML

        for token in ("REC ACTIONS", "LUAJIT CONSOLE", "MISTAKE"):
            self.assertIn(token, cs_txt, f"Missing {token!r} in RLDeltaDxHud.cs")
            self.assertIn(token, WEB_SCOPE_HTML, f"Missing {token!r} in WEB_SCOPE_HTML")

    def test_mistake_diagnostics_and_scoped_session_recorder(self) -> None:
        from rl_curve_lab.diagnostics import MistakeDiagnosticsEngine, SessionActionRecorder

        diag = MistakeDiagnosticsEngine()
        # 1. Supersonic boost waste (>= 0.15s held at >= 2200 uu/s)
        for i in range(20):
            diag.analyze_tick(
                {"dt_ms": 10.0, "speed_uu": 2300.0, "rl_boost_amount": 80.0, "rl_boost_wasted": 5.0},
                raw_boost=True,
                now_s=1.0 + i * 0.01,
            )
        # 2. Friction bleed + jitter spike
        diag.analyze_tick(
            {"dt_ms": 15.0, "speed_uu": 2280.0, "raw_steer": 0.95, "friction_bleed": True},
            target_hz=240,
            now_s=2.0,
        )
        # 3. Speedflip cone MISS (15 deg)
        diag.analyze_tick(
            {
                "dt_ms": 4.0,
                "speed_uu": 1500.0,
                "smooth_steer": 0.25,
                "smooth_pitch": 0.95,
                "rl_dodge_active": True,
                "speedflip_in_cone": False,
                "speedflip_angle_deg": 15.0,
            },
            raw_dodge=True,
            now_s=3.0,
        )
        diag.analyze_tick({"dt_ms": 4.0, "speed_uu": 1500.0}, raw_dodge=False, now_s=3.05)
        # 4. Speedflip cone HIT (35 deg) + Flip Cancel OK
        diag.analyze_tick(
            {
                "dt_ms": 4.0,
                "speed_uu": 1600.0,
                "smooth_steer": 0.57,
                "smooth_pitch": 0.82,
                "rl_dodge_active": True,
                "speedflip_in_cone": True,
                "speedflip_angle_deg": 35.0,
                "rl_flip_cancel": True,
            },
            raw_dodge=True,
            now_s=4.0,
        )
        snap = diag.snapshot()
        counts = snap["mistake_counts"]
        self.assertGreaterEqual(counts.get("SUPERSONIC_BOOST_WASTE", 0), 1)
        self.assertGreaterEqual(counts.get("FRICTION_BLEED", 0), 1)
        self.assertGreaterEqual(counts.get("JITTER_SPIKE", 0), 1)
        self.assertGreaterEqual(counts.get("SPEEDFLIP_CONE_MISS", 0), 1)
        self.assertEqual(snap["cone_hits"], 1)
        self.assertEqual(snap["cone_misses"], 1)
        codes = {e["code"] for e in snap["events"]}
        self.assertIn("FLIP_CANCEL_OK", codes)

        with tempfile.TemporaryDirectory() as tmp:
            rec = SessionActionRecorder(Path(tmp) / "sessions", Path(tmp) / "exports")
            st = rec.start()
            self.assertTrue(st["recording"])
            rec.record_tick(
                {"tick_index": 1, "dt_ms": 4.1, "source_name": "sim:speedflip", "raw_steer": 0.5, "raw_pitch": 0.8, "speed_uu": 1500.0},
                {"throttle": 1.0, "boost": True, "brake": False, "jump": True, "dodge": False},
                [],
            )
            done = rec.stop(snap)
            self.assertFalse(done["recording"])
            self.assertEqual(done["ticks_recorded"], 1)
            self.assertTrue(Path(done["jsonl_path"]).is_file())
            self.assertTrue(Path(done["csv_path"]).is_file())
            lua_report = Path(done["lua_report_path"])
            self.assertTrue(lua_report.is_file())
            lua_txt = lua_report.read_text(encoding="ascii")
            self.assertIn("session_id =", lua_txt)
            self.assertIn("recent_events =", lua_txt)

            # Verify new WebScopeServer endpoints (/api/record, /api/luajit-console, /api/diagnostics/clear)
            sup = LabSupervisor(root_dir=tmp, mode="sim", enable_tui=False, enable_web=False, udp_port=0)
            server = WebScopeServer(
                get_state=sup.get_state_snapshot,
                apply_config=sup.apply_config,
                export_lut=sup.export_current_lut,
                set_engine_enabled=sup.set_engine_enabled,
                set_recording=sup.set_recording,
                launch_luajit_console=sup.launch_luajit_console,
                clear_diagnostics=sup.clear_diagnostics,
                host="127.0.0.1",
                port=0,
            )
            url = server.start()
            try:
                r1 = request.Request(
                    f"{url}/api/record",
                    data=json.dumps({"recording": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                d1 = json.loads(request.urlopen(r1, timeout=3).read().decode("utf-8"))
                self.assertTrue(d1["recording_status"]["recording"])

                r2 = request.Request(
                    f"{url}/api/record",
                    data=json.dumps({"recording": False}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                d2 = json.loads(request.urlopen(r2, timeout=3).read().decode("utf-8"))
                self.assertFalse(d2["recording_status"]["recording"])

                r3 = request.Request(f"{url}/api/luajit-console", data=b"{}", method="POST")
                d3 = json.loads(request.urlopen(r3, timeout=3).read().decode("utf-8"))
                self.assertIn("launched", d3)
                self.assertIn("rl_console_monitor.lua", d3["command"])

                r4 = request.Request(f"{url}/api/diagnostics/clear", data=b"{}", method="POST")
                d4 = json.loads(request.urlopen(r4, timeout=3).read().decode("utf-8"))
                self.assertEqual(d4["total_mistakes"], 0)
            finally:
                server.stop()
                sup.bridge.close()
                sup.logger.close()

    def test_benchmark_module_runs_cleanly(self) -> None:
        from rl_curve_lab.benchmark import run_benchmark

        report = run_benchmark(ticks=200)
        self.assertGreater(report["v1_2_baseline_power_newton"]["max_hz"], 1000.0)
        self.assertGreater(report["v2_0_direct_speed_exp_full_rl"]["max_hz"], 1000.0)
        self.assertLess(report["dt_invariance_60_to_1000hz"]["max_smoothing_err"], 1e-10)
        self.assertLess(report["dt_invariance_60_to_1000hz"]["max_rl_air_err"], 1e-10)

    def test_modular_lua_engine_bundle_safety_and_d_drive_default(self) -> None:
        lua_files = (
            "lua/rl_curves.lua",
            "lua/rl_physics.lua",
            "lua/tainput_parser.lua",
            "lua/rl_delta_engine.lua",
            "lua/rl_diagnostics.lua",
            "lua/rl_console_monitor.lua",
            "lua/newton_curve_bridge.lua",
            "lua/test_lua_engine.lua",
        )
        forbidden = (
            "SendInput",
            "SetWindowsHookEx",
            "keybd_event",
            "mouse_event",
            "WriteProcessMemory",
            "ffi.cdef",
            "OpenProcess",
        )
        for rel in lua_files:
            path = ROOT_DIR / rel
            self.assertTrue(path.is_file(), f"Missing {rel}")
            txt = path.read_text(encoding="utf-8")
            for tok in forbidden:
                self.assertNotIn(tok, txt, f"Forbidden token {tok} found in {rel}")
            # Ensure Lua 5.1 / LuaJIT compatibility (no Lua 5.3+ // operator or goto)
            self.assertNotRegex(txt, r"(?m)^\s*goto\s+", f"goto not portable in {rel}")
            # Check raw token balance excluding strings/comments
            stripped = re.sub(r"--[^\n]*", "", txt)
            stripped = re.sub(r'"[^"\n]*"', '""', stripped)
            stripped = re.sub(r"'[^'\n]*'", "''", stripped)
            self.assertNotIn("//", stripped, f"Lua 5.3 // operator not portable in {rel}")
            opens = len(re.findall(r"\b(?:function|if|for|while|repeat)\b", stripped))
            ends = len(re.findall(r"\b(?:end|until)\b", stripped))
            self.assertEqual(opens, ends, f"Unbalanced block keywords in {rel}: opens={opens} ends={ends}")

        bundle_path, _, _ = build_bundle(ROOT_DIR)
        btxt = bundle_path.read_text(encoding="ascii")
        self.assertIn('G:\\userfn-git\\repos\\rl-delta-curve-lab', btxt)
        m_b64 = re.search(r'\$PayloadBase64 = @"\s*(.*?)\s*"@', btxt, flags=re.DOTALL)
        assert m_b64 is not None
        raw_zip = base64.b64decode(re.sub(r"\s+", "", m_b64.group(1)))
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            names = set(zf.namelist())
            for rel in lua_files:
                self.assertIn(rel, names)

    def test_lua_runtime_and_python_parity(self) -> None:
        import shutil
        import subprocess

        lua_bin = shutil.which("lua5.4") or shutil.which("lua") or shutil.which("luajit")
        if not lua_bin:
            self.skipTest("No Lua runtime installed on PATH in this environment")

        from rl_curve_lab.curves import eval_exponential, eval_newton_polynomial, eval_speed_exp, newton_divided_differences
        from rl_curve_lab.rl_physics import RLPhysicsParams, exact_linear_damped_step, rl_throttle_accel

        proc = subprocess.run(
            [lua_bin, str(ROOT_DIR / "lua" / "test_lua_engine.lua")],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("LUA_TESTS_OK", proc.stdout)
        m = re.search(r"PARITY_JSON:(\{.*\})", proc.stdout)
        self.assertIsNotNone(m)
        assert m is not None
        data = json.loads(m.group(1))

        self.assertLess(abs(data["exp_val"] - eval_exponential(0.5, 2.5)), 1e-9)
        self.assertLess(abs(data["speed_exp_val"] - eval_speed_exp(0.5, 1800.0, 2.5, 2.5, 2300.0)), 1e-9)
        xs = [0.0, 0.25, 0.5, 0.75, 1.0]
        ys = [0.0, 0.14, 0.36, 0.66, 1.0]
        self.assertLess(abs(data["newton_val"] - eval_newton_polynomial(0.63, xs, newton_divided_differences(xs, ys))), 1e-9)

        p = RLPhysicsParams.default_preset()
        self.assertLess(abs(data["thr0"] - rl_throttle_accel(0.0, 1.0, False, False, p)), 1e-6)
        self.assertLess(abs(data["thr1400"] - rl_throttle_accel(1400.0, 1.0, False, False, p)), 1e-6)
        self.assertLess(abs(data["thr_boost"] - rl_throttle_accel(1500.0, 1.0, True, False, p)), 1e-4)

        wx_py = exact_linear_damped_step(0.5, p.air_torque[0] * 0.8, p.air_damping[0], 0.05)
        self.assertLess(abs(data["air_wx"] - wx_py), 1e-9)
        self.assertTrue(data["flip_cancel"])

        mon = subprocess.run(
            [lua_bin, str(ROOT_DIR / "lua" / "rl_console_monitor.lua"), "--self-test"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("LUA_CONSOLE_SELF_TEST_OK", mon.stdout)


class TestV221ArchitectureAndFixes(unittest.TestCase):
    def test_v221_hotpath_jitter_axes3d_and_config_keys(self) -> None:
        from rl_curve_lab.curves import evaluate_axes_3d

        for fam in VALID_CURVE_FAMILIES:
            cfg = CurveConfig(family=fam, deadzone=0.05, exponent=1.35, exp_k=2.5, speed_coupling=2.5)
            d = cfg.to_dict()
            self.assertFalse(any(k.startswith("_") for k in d.keys()), f"Private cache leaked in {fam}")
            self.assertEqual(len(d), 17)
            cx2, cy2 = evaluate_stick_2d(0.42, -0.71, cfg, speed_uu=1500.0)
            cz1 = evaluate_curve_1d(0.31, cfg, speed_uu=1500.0)
            cx3, cy3, cz3, _ = evaluate_axes_3d(0.42, -0.71, 0.31, cfg, speed_uu=1500.0)
            self.assertAlmostEqual(cx2, cx3, places=12)
            self.assertAlmostEqual(cy2, cy3, places=12)
            self.assertAlmostEqual(cz1, cz3, places=12)

        # Verify O(1) shifted jitter tracker matches reference std over 600 ticks
        eng = DeltaCurveEngine(CurveConfig(family="speed_exp"), tau_s=0.012)
        dts = [0.003 + 0.001 * math.sin(i * 0.27) for i in range(600)]
        last_tel = None
        for dt in dts:
            last_tel = eng.step(0.4, 0.5, 0.1, 1400.0, dt_override_s=dt)
        assert last_tel is not None
        win = dts[-256:]
        avg = sum(win) / len(win)
        ref_jit_us = math.sqrt(sum((x - avg) ** 2 for x in win) / len(win)) * 1_000_000.0
        self.assertLess(abs(last_tel.jitter_us - ref_jit_us), 1e-3)
        self.assertGreater(last_tel.ema_alpha, 0.0)
        self.assertLess(last_tel.ema_alpha, 1.0)

    def test_v221_all_five_maneuvers_visible_and_speedflip_cone_hits(self) -> None:
        from rl_curve_lab.ml_advisor import PassiveMLAdvisor
        from rl_curve_lab.sources import MANEUVER_PRESETS, ManeuverSimulator

        cfg = CurveConfig(family="speed_exp", deadzone=0.05, exp_k=2.5, speed_coupling=2.5)
        ml = PassiveMLAdvisor()
        for preset in MANEUVER_PRESETS:
            sim = ManeuverSimulator(preset=preset)
            eng = DeltaCurveEngine(config=cfg, tau_s=0.0)
            max_mag = 0.0
            cone_hits = 0
            for i in range(480):
                s = sim.sample(i / 240.0)
                tel = eng.step(
                    raw_steer=s.steer,
                    raw_pitch=s.pitch,
                    raw_roll=s.roll,
                    speed_uu=s.speed_uu,
                    dt_override_s=1.0 / 240.0,
                    source_name=s.source_name,
                    throttle=s.throttle,
                    boost=s.boost,
                    brake=s.brake,
                    jump=s.jump,
                    dodge=s.dodge,
                    airborne=s.airborne,
                    integrate_speed=False,
                )
                mag = math.hypot(tel.smooth_steer, tel.smooth_pitch)
                if mag > max_mag:
                    max_mag = mag
                if tel.speedflip_in_cone:
                    cone_hits += 1
                ml.observe_tick(tel.to_dict(), deadzone=0.05, current_k=2.5, current_kv=2.5, active_maneuver=preset)
            self.assertGreaterEqual(max_mag, 0.25, f"{preset} crushed under default speed_exp (max_mag={max_mag})")
            if preset == "speedflip":
                self.assertGreaterEqual(cone_hits, 1, "speedflip failed to hit 30-42 deg cone under default speed_exp")

        # Verify mapping block detection + arena zone mapping + skill verification matrix
        ml.observe_tick({"raw_steer": 0.03, "raw_pitch": 0.0, "smooth_steer": 0.0, "smooth_pitch": 0.0, "pos_x_uu": 4000.0, "pos_y_uu": 0.0, "rl_pos_z": 100.0})
        ml.observe_tick({"raw_steer": 0.25, "raw_pitch": 0.0, "smooth_steer": 0.04, "smooth_pitch": 0.0, "pos_x_uu": 0.0, "pos_y_uu": 5000.0, "rl_pos_z": 100.0})
        snap = ml.snapshot()
        self.assertEqual(snap["skill_verification"]["verified_count"], 5)
        self.assertGreaterEqual(snap["mapping_blocks"]["counts"]["deadzone_block"], 1)
        self.assertGreaterEqual(snap["mapping_blocks"]["counts"]["curve_crush_block"], 1)
        self.assertEqual(snap["arena_zone"]["current"], "GOAL_BOX")
        self.assertGreaterEqual(snap["arena_zone"]["counts"]["SIDE_WALL_BLOCK"], 1)

    def test_v221_kbm_focus_gate_and_rl_server_status(self) -> None:
        from rl_curve_lab.sources import TAInputKbmReader

        focused_flag = {"on": False}
        kbm = TAInputKbmReader(
            focus_gate=True,
            focus_checker=lambda: (focused_flag["on"], "Rocket League (64-bit, DX11, Cooked)" if focused_flag["on"] else "Chrome"),
        )
        # Force available on headless Linux for focus-gate contract test
        kbm._available = True
        kbm._user32 = type("_MockU32", (), {"GetAsyncKeyState": staticmethod(lambda _vk: 0x8000)})()
        self.assertIsNone(kbm.poll())  # Unfocused -> zero fake clicks/boost
        self.assertFalse(kbm.status()["rl_focused"])

        focused_flag["on"] = True
        kbm._last_focus_check_s = 0.0
        sample = kbm.poll()
        self.assertIsNotNone(sample)
        assert sample is not None
        self.assertTrue(sample.boost)
        self.assertTrue(kbm.status()["rl_focused"])

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "Launch.log"
            log_file.write_text(
                "ServerName=EU-12345 Region=EU Browse: 185.12.34.56:7777\nLoadMap: DFHStadium_P\n",
                encoding="utf-8",
            )
            watcher = LaunchLogWatcher(log_path=log_file)
            watcher.poll()
            rl = watcher.rl_status()
            self.assertTrue(rl["running_hint"])
            self.assertEqual(rl["map_name"], "DFHStadium_P")
            self.assertEqual(rl["match_state"], "IN_MATCH")
            self.assertEqual(rl["server_region"], "EU")
            self.assertEqual(rl["server_name"], "EU-12345")
            self.assertEqual(rl["server_endpoint"], "185.12.34.56:7777")

    def test_v221_four_layer_db_trunk_bridges_and_moving_point_logs(self) -> None:
        import sqlite3
        from rl_curve_lab.data_layers import DataLayerManager

        with tempfile.TemporaryDirectory() as tmp:
            dl = DataLayerManager(logs_dir=Path(tmp) / "logs", exports_dir=Path(tmp) / "exports", sample_stride=1)
            # Lazy open: SQLite file must not exist before flush()
            self.assertFalse(dl.l3_bridge.db_path.exists())
            eng = DeltaCurveEngine(CurveConfig(family="speed_exp"), tau_s=0.015)
            for i in range(8):
                tel = eng.step(0.5, 0.6, 0.1, 1500.0, dt_override_s=0.004)
                dl.ingest_tick(tel.to_dict(), [], mode="sim", curve_family="speed_exp", maneuver="speedflip", target_hz=240)
            st = dl.flush(write_gold_json=True)
            self.assertTrue(st["trunk_bridge"]["healthy"])
            self.assertEqual(st["trunk_bridge"]["connected_sub_bridges"], 4)
            self.assertEqual(st["l1_hot_ram"]["depth"], 8)
            self.assertEqual(st["l3_sqlite_wal"]["rows_samples"], 8)
            self.assertTrue((Path(tmp) / "exports" / "l4_analytics_latest.json").is_file())
            dl.close()

            conn = sqlite3.connect(str(dl.l3_bridge.db_path))
            try:
                cols = {row[1] for row in conn.execute("PRAGMA table_info(telemetry_samples)").fetchall()}
                for req_col in ("ema_alpha", "point_pull_delta", "effective_exp_k", "curvature_inv_uu"):
                    self.assertIn(req_col, cols)
                row_cnt = conn.execute("SELECT COUNT(*) FROM telemetry_samples").fetchone()[0]
                self.assertEqual(row_cnt, 8)
            finally:
                conn.close()

    def test_v221_rules_stream_algorithms_di_and_sim_only_injector(self) -> None:
        from rl_curve_lab.di_pipeline import (
            QuadBindingProfile,
            ServiceContainer,
            SyntheticSignalInjector,
            TelemetryHookPipeline,
        )
        from rl_curve_lab.runtime_rules import RuntimeRulesEngine
        from rl_curve_lab.sources import RawSample
        from rl_curve_lab.stream_algorithms import InterfacePacingSuite

        rules = RuntimeRulesEngine()
        audit = rules.audit_environment(host="127.0.0.1", udp_host="127.0.0.1")
        self.assertTrue(audit["compliant"])
        # passive_only cannot be turned off
        st = rules.update_rules({"passive_only": False, "max_sse_clients": 4})
        self.assertTrue(st["rules"]["passive_only"])
        self.assertEqual(st["policy_rejections"], 1)
        self.assertEqual(st["rules"]["max_sse_clients"], 4)

        algos = InterfacePacingSuite()
        algos.ingress.filter_axes(0.1, 0.0, 0.0, enabled=True)
        algos.ingress.filter_axes(0.95, 0.0, 0.0, enabled=True)
        out_s, _, _ = algos.ingress.filter_axes(0.1, 0.0, 0.0, enabled=True)
        self.assertAlmostEqual(out_s, 0.1)
        for _ in range(10):
            algos.jitter_buffer.push_dt_ms(4.16)
        self.assertEqual(algos.stability_grade(), "STABLE")

        sc = ServiceContainer()
        sc.register("rules", rules)
        self.assertIs(sc.resolve("rules"), rules)

        hooks = TelemetryHookPipeline()
        hooks.register_before_step("tag", lambda smp: smp)
        hooks.register_after_step("noop", lambda _td, _ev: None)
        inj = SyntheticSignalInjector()
        inj.configure("jitter_pulse", amplitude=0.5, duration_s=5.0)
        base_s = RawSample(0.0, 0.0, 0.0, 1000.0, "live:test")
        # Strictly untouched in live mode
        self.assertEqual(inj.apply(base_s, 0.1, mode="live").steer, 0.0)
        # Active in sim mode
        self.assertNotEqual(inj.apply(base_s, 0.1, mode="sim").steer, 0.0)

        qb = QuadBindingProfile()
        qb.set_slot("jump_btn", "double_tap", "fast_aerial_check")
        b_st = qb.status()
        self.assertTrue(b_st["passive_read_only"])
        self.assertEqual(len(b_st["slots_per_button"]), 4)
        self.assertEqual(b_st["bindings"]["jump_btn"]["double_tap"], "fast_aerial_check")

    def test_v221_logger_rotation_resilience_bridge_gating_and_web_shared_cache(self) -> None:
        from unittest.mock import patch
        from urllib import error as urlerror
        from rl_curve_lab.telemetry import TelemetryRingLogger

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Rotation resilience under simulated Windows WinError 32 / PermissionError
            lg = TelemetryRingLogger(log_dir=tmp, max_bytes=1024, flush_every=1)
            with patch.object(Path, "replace", side_effect=PermissionError("WinError 32 mock")):
                for i in range(40):
                    lg.record({"tick_index": i, "pad": "x" * 60})
            self.assertGreaterEqual(lg.rotation_recoveries, 1)
            self.assertFalse(lg._fh.closed)
            lg.close()

            # 2. TelemetryBridge disk gating (2 Hz vs force=True)
            br = TelemetryBridge(state_path=Path(tmp) / "br.json", udp_port=0, min_interval_s=0.0, file_interval_s=10.0)
            self.assertTrue(br.publish({"event": "T1"}))
            self.assertTrue(br.publish({"event": "T2"}))
            self.assertEqual(br.status()["state_writes"], 1)
            self.assertTrue(br.publish({"event": "FORCE"}, force=True))
            self.assertEqual(br.status()["state_writes"], 2)
            br.close()

            # 3. WebScopeServer shared cache, max_sse_clients 429, port auto-fallback & new routes
            sup = LabSupervisor(root_dir=tmp, mode="sim", enable_tui=False, enable_web=False, udp_port=0)
            blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            blocker.bind(("127.0.0.1", 0))
            blocker.listen(1)
            busy_port = blocker.getsockname()[1]

            server = WebScopeServer(
                get_state=sup.get_state_snapshot,
                apply_config=sup.apply_config,
                export_lut=sup.export_current_lut,
                get_data_layers=sup.data_layers.status,
                get_rules=sup.get_rules,
                update_rules=sup.update_rules,
                get_ml_advisor=sup.ml_advisor.snapshot,
                get_rl_status=sup.get_rl_status,
                get_algorithms=sup.algorithms.status,
                get_bindings=sup.get_bindings,
                update_bindings=sup.update_bindings,
                configure_injection=sup.configure_signal_injection,
                host="127.0.0.1",
                port=busy_port,
                max_sse_clients=1,
            )
            url = server.start()
            try:
                self.assertNotEqual(server.port, busy_port)
                self.assertGreater(server.port, 0)
                blocker.close()
                for ep in ("/api/data-layers", "/api/rules", "/api/ml-advisor", "/api/rl-status", "/api/algorithms", "/api/bindings"):
                    data = json.loads(request.urlopen(f"{url}{ep}", timeout=3).read().decode("utf-8"))
                    self.assertIsInstance(data, dict)

                # Shared SSE cache hit check
                f1 = server._get_shared_sse_frame()
                f2 = server._get_shared_sse_frame()
                self.assertEqual(f1, f2)
                self.assertGreaterEqual(server.status()["cache_hits"], 1)

                # Enforce max_sse_clients = 1 -> second client receives HTTP 429
                with request.urlopen(f"{url}/api/stream", timeout=3) as resp1:
                    first_line = resp1.readline().decode("utf-8")
                    self.assertTrue(first_line.startswith("data: "))
                    with self.assertRaises(urlerror.HTTPError) as ctx:
                        request.urlopen(f"{url}/api/stream", timeout=3)
                    self.assertEqual(ctx.exception.code, 429)
            finally:
                server.stop()
                sup.bridge.close()
                sup.logger.close()

            # 4. DX HUD overlay safety & visual modes tokens
            cs_txt = (ROOT_DIR / "windows_dx_hud" / "RLDeltaDxHud.cs").read_text(encoding="ascii")
            for tok in ("WS_EX_NOACTIVATE", "WS_EX_TOOLWINDOW", "STYLE: THERMAL", "STYLE: X-RAY", "DefaultConnectionLimit = 32"):
                self.assertIn(tok, cs_txt)


if __name__ == "__main__":
    unittest.main()

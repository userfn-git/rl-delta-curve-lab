#!/usr/bin/env python3
"""Measured v1.2.0 vs v2.0.0 performance, LUT accuracy, and dt-invariance benchmark."""

from __future__ import annotations

import json
import math
import time
from typing import Any

from .curves import CurveConfig, evaluate_stick_2d
from .delta_engine import DeltaCurveEngine
from .lut_compiler import LUT_SIZE, compile_lut, sample_lut
from .newton_euler import NewtonEulerSolver
from .rl_physics import RLPhysicsParams, exact_linear_damped_step


def _bench_v12_baseline(ticks: int) -> dict[str, float]:
    """Measure v1.2.0 workload: power curve + Newton-Euler only (no RL physics)."""
    cfg = CurveConfig(family="power", deadzone=0.05, exponent=1.35)
    solver = NewtonEulerSolver()
    dt = 1.0 / 240.0
    t0 = time.perf_counter_ns()
    acc = 0.0
    for i in range(ticks):
        phase = (i % 480) / 480.0
        rx = math.sin(phase * 2.0 * math.pi)
        ry = math.cos(phase * 2.0 * math.pi)
        cx, cy = evaluate_stick_2d(rx, ry, cfg)
        st = solver.step(cx, cy, 0.0, 1500.0 + 700.0 * phase, 300.0, dt)
        acc += st.wz + st.drag_force_n
    elapsed_s = (time.perf_counter_ns() - t0) * 1e-9
    us_per_tick = (elapsed_s * 1_000_000.0) / float(ticks)
    return {
        "ticks": ticks,
        "elapsed_s": round(elapsed_s, 4),
        "us_per_tick": round(us_per_tick, 3),
        "max_hz": round(1_000_000.0 / us_per_tick, 0) if us_per_tick > 0 else 0.0,
        "checksum": round(acc, 4),
    }


def _bench_v20_engine(ticks: int, family: str, use_lut: bool) -> dict[str, float]:
    """Measure v2.0.0 full DeltaCurveEngine (curve + RL physics + boost + lift + Newton-Euler)."""
    cfg = CurveConfig(family=family, deadzone=0.05, exp_k=2.5, speed_coupling=2.5)
    eng = DeltaCurveEngine(config=cfg, tau_s=0.0, use_lut=use_lut)
    dt = 1.0 / 240.0
    t0 = time.perf_counter_ns()
    acc = 0.0
    for i in range(ticks):
        phase = (i % 480) / 480.0
        rx = math.sin(phase * 2.0 * math.pi)
        ry = math.cos(phase * 2.0 * math.pi)
        tel = eng.step(
            raw_steer=rx,
            raw_pitch=ry,
            raw_roll=0.35 * rx,
            speed_uu=1200.0 + 1000.0 * phase,
            dt_override_s=dt,
            throttle=1.0,
            boost=(phase > 0.3 and phase < 0.7),
            jump=(i % 480 == 60),
            airborne=(phase > 0.15 and phase < 0.65),
            integrate_speed=False,
        )
        acc += tel.rl_omega_norm + tel.drag_force_n + tel.effective_exp_k
    elapsed_s = (time.perf_counter_ns() - t0) * 1e-9
    us_per_tick = (elapsed_s * 1_000_000.0) / float(ticks)
    return {
        "ticks": ticks,
        "elapsed_s": round(elapsed_s, 4),
        "us_per_tick": round(us_per_tick, 3),
        "max_hz": round(1_000_000.0 / us_per_tick, 0) if us_per_tick > 0 else 0.0,
        "checksum": round(acc, 4),
    }


def _bench_dt_invariance() -> dict[str, float]:
    total_t = 0.1
    tau_s = 0.02
    expected_smooth = 1.0 - math.exp(-total_t / tau_s)
    max_smooth_err = 0.0

    p = RLPhysicsParams.default_preset()
    tr, _, _ = p.air_torque
    dr, _, _ = p.air_damping
    expected_air = (tr / dr) * (1.0 - math.exp(-dr * total_t))
    max_air_err = 0.0

    for hz in (60, 120, 240, 1000):
        eng = DeltaCurveEngine(CurveConfig(family="power", deadzone=0.0, exponent=1.0), tau_s=tau_s)
        dt = total_t / hz
        last = None
        w = 0.0
        for _ in range(hz):
            last = eng.step(1.0, 0.0, 0.0, 1200.0, dt_override_s=dt)
            w = exact_linear_damped_step(w, tr, dr, dt)
        assert last is not None
        max_smooth_err = max(max_smooth_err, abs(last.smooth_steer - expected_smooth))
        max_air_err = max(max_air_err, abs(w - expected_air))

    return {
        "max_smoothing_err": max_smooth_err,
        "max_rl_air_err": max_air_err,
    }


def _bench_v221_live_pipeline(ticks: int) -> dict[str, float]:
    """Measure v2.2.1 full live tick pipeline: engine + diagnostics + ML advisor + L1/L4 ingest."""
    import tempfile
    from .data_layers import DataLayerManager
    from .diagnostics import MistakeDiagnosticsEngine
    from .ml_advisor import PassiveMLAdvisor

    cfg = CurveConfig(family="speed_exp", deadzone=0.05, exp_k=2.5, speed_coupling=2.5)
    eng = DeltaCurveEngine(config=cfg, tau_s=0.0, use_lut=False)
    diag = MistakeDiagnosticsEngine()
    ml = PassiveMLAdvisor()
    dt = 1.0 / 240.0
    acc = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        dl = DataLayerManager(logs_dir=tmp + "/logs", exports_dir=tmp + "/exports")
        t0 = time.perf_counter_ns()
        for i in range(ticks):
            phase = (i % 480) / 480.0
            rx = math.sin(phase * 2.0 * math.pi)
            ry = math.cos(phase * 2.0 * math.pi)
            tel = eng.step(
                raw_steer=rx,
                raw_pitch=ry,
                raw_roll=0.35 * rx,
                speed_uu=1200.0 + 1000.0 * phase,
                dt_override_s=dt,
                throttle=1.0,
                boost=(phase > 0.3 and phase < 0.7),
                jump=(i % 480 == 60),
                airborne=(phase > 0.15 and phase < 0.65),
                integrate_speed=False,
            )
            td = tel.to_dict()
            evs = diag.analyze_tick(td, raw_boost=(phase > 0.3 and phase < 0.7), deadzone=0.05, target_hz=240)
            dl.ingest_tick(td, evs, mode="sim", curve_family="speed_exp", maneuver="speedflip", target_hz=240)
            ml.observe_tick(td, deadzone=0.05, current_k=2.5, current_kv=2.5, active_maneuver="speedflip")
            acc += tel.rl_omega_norm + tel.drag_force_n + tel.effective_exp_k
        elapsed_s = (time.perf_counter_ns() - t0) * 1e-9
    us_per_tick = (elapsed_s * 1_000_000.0) / float(ticks)
    return {
        "ticks": ticks,
        "elapsed_s": round(elapsed_s, 4),
        "us_per_tick": round(us_per_tick, 3),
        "max_hz": round(1_000_000.0 / us_per_tick, 0) if us_per_tick > 0 else 0.0,
        "checksum": round(acc, 4),
    }


def run_benchmark(ticks: int = 20_000) -> dict[str, Any]:
    """Execute full measured v1.2.0 vs v2.0.0 vs v2.2.1 benchmark suite."""
    v12 = _bench_v12_baseline(ticks)
    v20_direct = _bench_v20_engine(ticks, family="speed_exp", use_lut=False)
    v20_lut = _bench_v20_engine(ticks, family="exponential", use_lut=True)
    v221_pipe = _bench_v221_live_pipeline(ticks)

    lut_errors: dict[str, float] = {}
    for fam in ("power", "exponential", "speed_exp", "newton_poly"):
        lut = compile_lut(CurveConfig(family=fam, deadzone=0.05, exponent=1.35, exp_k=2.5, speed_coupling=2.5), size=LUT_SIZE)
        # Keep deterministic check value
        _ = sample_lut(lut.values, 0.5)
        lut_errors[fam] = lut.max_abs_error

    dt_inv = _bench_dt_invariance()
    return {
        "ticks_per_case": ticks,
        "v1_2_baseline_power_newton": v12,
        "v2_0_direct_speed_exp_full_rl": v20_direct,
        "v2_0_lut4096_exp_full_rl": v20_lut,
        "v2_2_1_live_tick_pipeline": v221_pipe,
        "lut_4096_max_abs_error": lut_errors,
        "dt_invariance_60_to_1000hz": dt_inv,
    }


def main() -> int:
    report = run_benchmark(ticks=20_000)
    print(json.dumps(report, indent=2))
    print("\n| Workload | us / tick | Theoretical Max Hz | Overhead vs 240 Hz (4166 us) |")
    print("|---|---:|---:|---:|")
    for label, key in (
        ("v1.2.0 Baseline (`power` + Newton-Euler)", "v1_2_baseline_power_newton"),
        ("v2.0.0 Direct (`speed_exp` + Full RL Physics)", "v2_0_direct_speed_exp_full_rl"),
        ("v2.0.0 4096-LUT (`exponential` + Full RL Physics)", "v2_0_lut4096_exp_full_rl"),
        ("v2.2.1 Live Pipeline (Engine + Diag + ML + 4-Layer)", "v2_2_1_live_tick_pipeline"),
    ):
        row = report[key]
        pct = (row["us_per_tick"] / 4166.67) * 100.0
        print(f"| {label} | {row['us_per_tick']:.3f} | {row['max_hz']:.0f} | {pct:.2f}% |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

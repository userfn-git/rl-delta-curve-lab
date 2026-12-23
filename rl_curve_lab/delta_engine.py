"""Delta-time (dt)-invariant response-curve kinematic engine."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math
import threading
import time

from .curves import (
    CurveConfig,
    apply_deadzone_2d,
    clamp,
    evaluate_curve_1d,
    evaluate_stick_2d,
    speedflip_cone_status,
    steering_curvature,
    supersonic_ratio,
    torque_leakage_pct,
    turning_radius_uu,
)
from .lut_compiler import CompiledLUT, compile_lut, sample_lut
from .newton_euler import NewtonEulerParams, NewtonEulerSolver


@dataclass
class TickTelemetry:
    """Single delta-time evaluation sample."""

    timestamp_unix: float
    tick_index: int
    dt_s: float
    dt_ms: float
    effective_hz: float
    jitter_us: float
    raw_steer: float
    raw_pitch: float
    raw_roll: float
    curved_steer: float
    curved_pitch: float
    curved_roll: float
    smooth_steer: float
    smooth_pitch: float
    smooth_roll: float
    d_steer_dt: float
    d2_steer_dt2: float
    d_pitch_dt: float
    speed_uu: float
    curvature_inv_uu: float
    turn_radius_uu: float
    yaw_rate_rad_s: float
    heading_rad: float
    pos_x_uu: float
    pos_y_uu: float
    supersonic_ratio: float
    friction_bleed: bool
    torque_leakage_pct: float
    speedflip_angle_deg: float
    speedflip_in_cone: bool
    source_name: str
    map_name: str
    omega_x: float = 0.0
    omega_y: float = 0.0
    omega_z: float = 0.0
    slip_ratio: float = 0.0
    newton_power_w: float = 0.0
    drag_force_n: float = 0.0
    drag_power_w: float = 0.0
    linear_power_w: float = 0.0
    rotational_power_w: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class DeltaCurveEngine:
    """Thread-safe passive curve & dt-invariant exponential kinematics engine."""

    def __init__(
        self,
        config: CurveConfig | None = None,
        tau_s: float = 0.012,
        use_lut: bool = False,
        history_len: int = 256,
        newton_params: NewtonEulerParams | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._config = config if config is not None else CurveConfig()
        self._tau_s = max(0.0, float(tau_s))
        self._use_lut = bool(use_lut)
        self._lut: CompiledLUT = compile_lut(self._config)
        self._newton = NewtonEulerSolver(params=newton_params)

        self._tick_index = 0
        self._prev_ns: int | None = None
        self._prev_steer = 0.0
        self._prev_pitch = 0.0
        self._prev_roll = 0.0
        self._prev_d_steer_dt = 0.0
        self._prev_speed_uu = 0.0

        self._heading_rad = 0.0
        self._pos_x_uu = 0.0
        self._pos_y_uu = 0.0

        self._dt_window: deque[float] = deque(maxlen=max(8, int(history_len)))
        self._friction_bleed_count = 0
        self._cone_hit_count = 0
        self._last_telemetry: TickTelemetry | None = None

    @property
    def config(self) -> CurveConfig:
        with self._lock:
            return self._config

    @property
    def tau_s(self) -> float:
        with self._lock:
            return self._tau_s

    @property
    def lut(self) -> CompiledLUT:
        with self._lock:
            return self._lut

    @property
    def use_lut(self) -> bool:
        with self._lock:
            return self._use_lut

    def reset_state(self) -> None:
        """Reset kinematic state, derivatives, pose, and rolling dt window."""
        with self._lock:
            self._tick_index = 0
            self._prev_ns = None
            self._prev_steer = 0.0
            self._prev_pitch = 0.0
            self._prev_roll = 0.0
            self._prev_d_steer_dt = 0.0
            self._prev_speed_uu = 0.0
            self._heading_rad = 0.0
            self._pos_x_uu = 0.0
            self._pos_y_uu = 0.0
            self._dt_window.clear()
            self._friction_bleed_count = 0
            self._cone_hit_count = 0
            self._last_telemetry = None
            self._newton.reset()

    def update_config(self, updates: dict) -> CompiledLUT:
        """Thread-safely update CurveConfig / tau_s / use_lut and hot-recompile the 4096-LUT."""
        with self._lock:
            if "tau_s" in updates:
                self._tau_s = clamp(float(updates["tau_s"]), 0.0, 1.0)
            elif "tau_ms" in updates:
                self._tau_s = clamp(float(updates["tau_ms"]) / 1000.0, 0.0, 1.0)
            if "use_lut" in updates:
                self._use_lut = bool(updates["use_lut"])

            cfg_updates = {
                k: v
                for k, v in updates.items()
                if k not in ("tau_s", "tau_ms", "use_lut")
            }
            if cfg_updates:
                self._config = self._config.with_updates(cfg_updates)
                self._lut = compile_lut(self._config)
            return self._lut

    def sample_curve_points(self, count: int = 81) -> list[tuple[float, float]]:
        """Sample (x, f(x)) pairs across [-1.0, +1.0] for TUI/Web plots."""
        n = max(5, int(count))
        with self._lock:
            cfg = self._config
            lut_vals = self._lut.values
            use_lut = self._use_lut
        denom = float(n - 1)
        pts: list[tuple[float, float]] = []
        for i in range(n):
            x = -1.0 + (2.0 * i) / denom
            y = sample_lut(lut_vals, x) if use_lut else evaluate_curve_1d(x, cfg)
            pts.append((round(x, 5), round(y, 6)))
        return pts

    def _compute_jitter_us(self) -> float:
        if len(self._dt_window) < 2:
            return 0.0
        avg = sum(self._dt_window) / len(self._dt_window)
        var = sum((d - avg) ** 2 for d in self._dt_window) / len(self._dt_window)
        return math.sqrt(var) * 1_000_000.0

    def step(
        self,
        raw_steer: float,
        raw_pitch: float,
        raw_roll: float,
        speed_uu: float,
        dt_override_s: float | None = None,
        source_name: str = "sim",
        map_name: str = "Training",
    ) -> TickTelemetry:
        """Advance the kinematic curve engine by one delta-time tick."""
        now_ns = time.perf_counter_ns()
        with self._lock:
            if dt_override_s is not None:
                dt_s = clamp(float(dt_override_s), 1e-6, 0.25)
            elif self._prev_ns is None:
                dt_s = 1.0 / 240.0
            else:
                dt_s = clamp((now_ns - self._prev_ns) * 1e-9, 1e-6, 0.25)
            self._prev_ns = now_ns

            cfg = self._config
            if self._use_lut:
                # Apply configured 2D deadzone shape, then map normalized values through LUT
                # Wait: LUT already encodes cfg.deadzone, so for cross shape we can look up directly;
                # for circle shape we use radial deadzone with a zero-deadzone mapping fallback.
                if cfg.deadzone_shape == "circle":
                    dx, dy = apply_deadzone_2d(raw_steer, raw_pitch, cfg.deadzone, "circle")
                    c_steer, c_pitch = evaluate_stick_2d(dx, dy, cfg.with_updates({"deadzone": 0.0}))
                else:
                    c_steer = sample_lut(self._lut.values, raw_steer)
                    c_pitch = sample_lut(self._lut.values, raw_pitch)
                c_roll = sample_lut(self._lut.values, raw_roll)
            else:
                c_steer, c_pitch = evaluate_stick_2d(raw_steer, raw_pitch, cfg)
                c_roll = evaluate_curve_1d(raw_roll, cfg)

            # Exact dt-invariant exponential smoothing filter:
            # y_k = y_{k-1} + (1 - exp(-dt / tau)) * (x_k - y_{k-1})
            if self._tau_s <= 0.0:
                alpha = 1.0
            else:
                alpha = 1.0 - math.exp(-dt_s / self._tau_s)

            s_steer = self._prev_steer + alpha * (c_steer - self._prev_steer)
            s_pitch = self._prev_pitch + alpha * (c_pitch - self._prev_pitch)
            s_roll = self._prev_roll + alpha * (c_roll - self._prev_roll)

            d_steer_dt = (s_steer - self._prev_steer) / dt_s
            d_pitch_dt = (s_pitch - self._prev_pitch) / dt_s
            d2_steer_dt2 = (d_steer_dt - self._prev_d_steer_dt) / dt_s

            # Rocket League planar kinematics with RK2 midpoint integration
            v = clamp(float(speed_uu), 0.0, 2300.0)
            kappa = steering_curvature(v)
            radius = turning_radius_uu(v)
            yaw_rate = v * kappa * s_steer

            mid_heading = self._heading_rad + 0.5 * yaw_rate * dt_s
            self._pos_x_uu += v * math.cos(mid_heading) * dt_s
            self._pos_y_uu += v * math.sin(mid_heading) * dt_s
            self._heading_rad = (self._heading_rad + yaw_rate * dt_s + math.pi) % (2.0 * math.pi) - math.pi

            sup_ratio = supersonic_ratio(v)
            bleed = (abs(s_steer) > 0.8) and (sup_ratio > 0.5)
            leak_pct = torque_leakage_pct(s_steer, s_pitch, s_roll)
            cone = speedflip_cone_status(s_steer, s_pitch, cfg.dodge_deadzone)

            # Passive symbolic Newton-Euler step: F = m * dv/dt (SI), tau = I * dw/dt + w x (I w)
            force_net = self._newton.params.mass * (
                ((v - self._prev_speed_uu) * self._newton.params.unit_scale) / dt_s
            )
            self._prev_speed_uu = v
            ne = self._newton.step(
                steer=s_steer,
                pitch=s_pitch,
                roll=s_roll,
                speed_uu=v,
                force_net=force_net,
                dt_s=dt_s,
            )

            self._prev_steer = s_steer
            self._prev_pitch = s_pitch
            self._prev_roll = s_roll
            self._prev_d_steer_dt = d_steer_dt
            self._tick_index += 1
            self._dt_window.append(dt_s)
            if bleed:
                self._friction_bleed_count += 1
            if cone["in_cone"]:
                self._cone_hit_count += 1

            jitter_us = self._compute_jitter_us()
            tel = TickTelemetry(
                timestamp_unix=time.time(),
                tick_index=self._tick_index,
                dt_s=dt_s,
                dt_ms=dt_s * 1000.0,
                effective_hz=1.0 / dt_s,
                jitter_us=jitter_us,
                raw_steer=float(raw_steer),
                raw_pitch=float(raw_pitch),
                raw_roll=float(raw_roll),
                curved_steer=c_steer,
                curved_pitch=c_pitch,
                curved_roll=c_roll,
                smooth_steer=s_steer,
                smooth_pitch=s_pitch,
                smooth_roll=s_roll,
                d_steer_dt=d_steer_dt,
                d2_steer_dt2=d2_steer_dt2,
                d_pitch_dt=d_pitch_dt,
                speed_uu=v,
                curvature_inv_uu=kappa,
                turn_radius_uu=radius,
                yaw_rate_rad_s=yaw_rate,
                heading_rad=self._heading_rad,
                pos_x_uu=self._pos_x_uu,
                pos_y_uu=self._pos_y_uu,
                supersonic_ratio=sup_ratio,
                friction_bleed=bleed,
                torque_leakage_pct=leak_pct,
                speedflip_angle_deg=cone["angle_deg"],
                speedflip_in_cone=cone["in_cone"],
                source_name=source_name,
                map_name=map_name,
                omega_x=ne.wx,
                omega_y=ne.wy,
                omega_z=ne.wz,
                slip_ratio=ne.slip_ratio,
                newton_power_w=ne.mechanical_power,
                drag_force_n=ne.drag_force_n,
                drag_power_w=ne.drag_power_w,
                linear_power_w=ne.linear_power_w,
                rotational_power_w=ne.rotational_power_w,
            )
            self._last_telemetry = tel
            return tel

    def stats_snapshot(self) -> dict:
        """Return summary statistics over the rolling dt window and lifetime counters."""
        with self._lock:
            dts = list(self._dt_window)
            ticks = self._tick_index
            bleeds = self._friction_bleed_count
            cone_hits = self._cone_hit_count
            last = self._last_telemetry.to_dict() if self._last_telemetry else None

        if not dts:
            return {
                "tick_count": ticks,
                "window_samples": 0,
                "dt_avg_ms": 0.0,
                "dt_min_ms": 0.0,
                "dt_max_ms": 0.0,
                "dt_p99_ms": 0.0,
                "jitter_us": 0.0,
                "effective_hz": 0.0,
                "friction_bleed_count": bleeds,
                "speedflip_cone_hit_ratio": 0.0,
                "last": last,
            }

        sorted_ms = sorted(d * 1000.0 for d in dts)
        avg_s = sum(dts) / len(dts)
        var_s = sum((d - avg_s) ** 2 for d in dts) / len(dts)
        p99_idx = min(len(sorted_ms) - 1, int(math.ceil(0.99 * len(sorted_ms))) - 1)
        return {
            "tick_count": ticks,
            "window_samples": len(dts),
            "dt_avg_ms": avg_s * 1000.0,
            "dt_min_ms": sorted_ms[0],
            "dt_max_ms": sorted_ms[-1],
            "dt_p99_ms": sorted_ms[p99_idx],
            "jitter_us": math.sqrt(var_s) * 1_000_000.0,
            "effective_hz": (1.0 / avg_s) if avg_s > 0.0 else 0.0,
            "friction_bleed_count": bleeds,
            "speedflip_cone_hit_ratio": (cone_hits / ticks) if ticks > 0 else 0.0,
            "last": last,
        }

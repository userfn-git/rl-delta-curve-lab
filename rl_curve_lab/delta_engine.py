"""Delta-time (dt)-invariant response-curve kinematic engine."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import threading
import time

from .curves import (
    CurveConfig,
    apply_deadzone_2d,
    clamp,
    effective_speed_exp_k,
    evaluate_axes_3d,
    evaluate_curve_1d,
    evaluate_stick_2d,
    speedflip_cone_values,
    steering_curvature,
    supersonic_ratio,
    torque_leakage_pct,
)
from .lut_compiler import CompiledLUT, compile_lut, sample_lut
from .newton_euler import NewtonEulerParams, NewtonEulerSolver
from .rl_physics import RLPhysicsEngine, RLPhysicsParams

_exp = math.exp
_sqrt = math.sqrt
_cos = math.cos
_sin = math.sin
_pi = math.pi
_TWO_PI = 2.0 * math.pi
_RAD_TO_DEG = 180.0 / math.pi
_perf_counter_ns = time.perf_counter_ns
_time_fn = time.time


@dataclass(slots=True)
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
    effective_exp_k: float = 0.0
    rl_throttle_accel: float = 0.0
    rl_boost_amount: float = 100.0
    rl_boost_active: bool = False
    rl_boost_wasted: float = 0.0
    rl_air_wx: float = 0.0
    rl_air_wy: float = 0.0
    rl_air_wz: float = 0.0
    rl_omega_norm: float = 0.0
    rl_pitch_angle_deg: float = 0.0
    rl_pos_z: float = 0.0
    rl_vel_z: float = 0.0
    rl_grounded: bool = True
    rl_dodge_active: bool = False
    rl_flip_cancel: bool = False
    ema_alpha: float = 1.0
    point_pull_delta: float = 0.0

    def to_dict(self) -> dict:
        return {
            "timestamp_unix": self.timestamp_unix,
            "tick_index": self.tick_index,
            "dt_s": self.dt_s,
            "dt_ms": self.dt_ms,
            "effective_hz": self.effective_hz,
            "jitter_us": self.jitter_us,
            "raw_steer": self.raw_steer,
            "raw_pitch": self.raw_pitch,
            "raw_roll": self.raw_roll,
            "curved_steer": self.curved_steer,
            "curved_pitch": self.curved_pitch,
            "curved_roll": self.curved_roll,
            "smooth_steer": self.smooth_steer,
            "smooth_pitch": self.smooth_pitch,
            "smooth_roll": self.smooth_roll,
            "d_steer_dt": self.d_steer_dt,
            "d2_steer_dt2": self.d2_steer_dt2,
            "d_pitch_dt": self.d_pitch_dt,
            "speed_uu": self.speed_uu,
            "curvature_inv_uu": self.curvature_inv_uu,
            "turn_radius_uu": self.turn_radius_uu,
            "yaw_rate_rad_s": self.yaw_rate_rad_s,
            "heading_rad": self.heading_rad,
            "pos_x_uu": self.pos_x_uu,
            "pos_y_uu": self.pos_y_uu,
            "supersonic_ratio": self.supersonic_ratio,
            "friction_bleed": self.friction_bleed,
            "torque_leakage_pct": self.torque_leakage_pct,
            "speedflip_angle_deg": self.speedflip_angle_deg,
            "speedflip_in_cone": self.speedflip_in_cone,
            "source_name": self.source_name,
            "map_name": self.map_name,
            "omega_x": self.omega_x,
            "omega_y": self.omega_y,
            "omega_z": self.omega_z,
            "slip_ratio": self.slip_ratio,
            "newton_power_w": self.newton_power_w,
            "drag_force_n": self.drag_force_n,
            "drag_power_w": self.drag_power_w,
            "linear_power_w": self.linear_power_w,
            "rotational_power_w": self.rotational_power_w,
            "effective_exp_k": self.effective_exp_k,
            "rl_throttle_accel": self.rl_throttle_accel,
            "rl_boost_amount": self.rl_boost_amount,
            "rl_boost_active": self.rl_boost_active,
            "rl_boost_wasted": self.rl_boost_wasted,
            "rl_air_wx": self.rl_air_wx,
            "rl_air_wy": self.rl_air_wy,
            "rl_air_wz": self.rl_air_wz,
            "rl_omega_norm": self.rl_omega_norm,
            "rl_pitch_angle_deg": self.rl_pitch_angle_deg,
            "rl_pos_z": self.rl_pos_z,
            "rl_vel_z": self.rl_vel_z,
            "rl_grounded": self.rl_grounded,
            "rl_dodge_active": self.rl_dodge_active,
            "rl_flip_cancel": self.rl_flip_cancel,
            "ema_alpha": self.ema_alpha,
            "point_pull_delta": self.point_pull_delta,
        }


class DeltaCurveEngine:
    """Thread-safe passive curve & dt-invariant exponential kinematics engine."""

    def __init__(
        self,
        config: CurveConfig | None = None,
        tau_s: float = 0.012,
        use_lut: bool = False,
        history_len: int = 256,
        newton_params: NewtonEulerParams | None = None,
        rl_params: RLPhysicsParams | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._config = config if config is not None else CurveConfig()
        self._no_dz_config = self._config.with_updates({"deadzone": 0.0})
        self._config_rev = 0
        self._curve_points_cache: tuple[tuple, list[tuple[float, float]]] | None = None
        self._tau_s = max(0.0, float(tau_s))
        self._use_lut = bool(use_lut)
        self._lut: CompiledLUT = compile_lut(self._config)
        self._newton = NewtonEulerSolver(params=newton_params)
        self._rl_physics = RLPhysicsEngine(params=rl_params)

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

        self._dt_maxlen = max(8, int(history_len))
        self._dt_window: deque[float] = deque(maxlen=self._dt_maxlen)
        self._dt_ref: float | None = None
        self._dt_u_sum = 0.0
        self._dt_u_sq_sum = 0.0
        self._dt_resync_ticks = 0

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
        """Reset kinematic state, derivatives, pose, boost economy, and rolling dt window."""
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
            self._dt_ref = None
            self._dt_u_sum = 0.0
            self._dt_u_sq_sum = 0.0
            self._dt_resync_ticks = 0
            self._friction_bleed_count = 0
            self._cone_hit_count = 0
            self._last_telemetry = None
            self._newton.reset()
            self._rl_physics.reset()

    def refill_boost(self, amount: float | None = None) -> None:
        with self._lock:
            self._rl_physics.refill_boost(amount)

    def update_config(self, updates: dict) -> CompiledLUT:
        """Thread-safely update CurveConfig / tau_s / use_lut and lock-freely recompile 4096-LUT."""
        cfg_updates = {
            k: v
            for k, v in updates.items()
            if k not in ("tau_s", "tau_ms", "use_lut")
        }
        new_cfg: CurveConfig | None = None
        new_no_dz: CurveConfig | None = None
        new_lut: CompiledLUT | None = None

        if cfg_updates:
            with self._lock:
                new_cfg = self._config.with_updates(cfg_updates)
                new_no_dz = new_cfg.with_updates({"deadzone": 0.0})
            # Compile LUT OUTSIDE self._lock so sliders never stall the 240 Hz engine tick!
            new_lut = compile_lut(new_cfg)

        with self._lock:
            if "tau_s" in updates:
                self._tau_s = clamp(float(updates["tau_s"]), 0.0, 1.0)
            elif "tau_ms" in updates:
                self._tau_s = clamp(float(updates["tau_ms"]) / 1000.0, 0.0, 1.0)
            if "use_lut" in updates:
                self._use_lut = bool(updates["use_lut"])
                self._curve_points_cache = None

            if new_cfg is not None and new_no_dz is not None and new_lut is not None:
                self._config = new_cfg
                self._no_dz_config = new_no_dz
                self._lut = new_lut
                self._config_rev += 1
                self._curve_points_cache = None
            return self._lut

    def sample_curve_points(self, count: int = 81, speed_uu: float | None = None) -> list[tuple[float, float]]:
        """Sample (x, f(x, v)) pairs across [-1.0, +1.0] with 1-entry hot cache."""
        n = max(5, int(count))
        with self._lock:
            cfg = self._config
            lut_vals = self._lut.values
            use_lut = self._use_lut
            use_dynamic_speed = cfg.family == "speed_exp" and speed_uu is not None
            speed_key = round(float(speed_uu), 1) if use_dynamic_speed else None
            cache_key = (self._config_rev, use_lut, n, speed_key)
            cached = self._curve_points_cache
            if cached is not None and cached[0] == cache_key:
                return list(cached[1])

        denom = float(n - 1)
        pts: list[tuple[float, float]] = []
        for i in range(n):
            x = -1.0 + (2.0 * i) / denom
            if use_lut and not use_dynamic_speed:
                y = sample_lut(lut_vals, x)
            else:
                y = evaluate_curve_1d(x, cfg, speed_uu=speed_uu)
            pts.append((round(x, 5), round(y, 6)))

        with self._lock:
            if cache_key[0] == self._config_rev:
                self._curve_points_cache = (cache_key, pts)
        return list(pts)

    def _resync_dt_stats_locked(self) -> None:
        w = self._dt_window
        n = len(w)
        if n == 0:
            self._dt_ref = None
            self._dt_u_sum = 0.0
            self._dt_u_sq_sum = 0.0
            return
        ref = sum(w) / n
        u_sum = 0.0
        u_sq = 0.0
        for d in w:
            u = d - ref
            u_sum += u
            u_sq += u * u
        self._dt_ref = ref
        self._dt_u_sum = u_sum
        self._dt_u_sq_sum = u_sq

    def _push_dt_and_jitter_us_locked(self, dt_s: float) -> float:
        w = self._dt_window
        ref = self._dt_ref
        if ref is None:
            ref = dt_s
            self._dt_ref = ref
        if len(w) == self._dt_maxlen:
            old = w.popleft()
            ou = old - ref
            self._dt_u_sum -= ou
            self._dt_u_sq_sum -= ou * ou
        w.append(dt_s)
        u = dt_s - ref
        self._dt_u_sum += u
        self._dt_u_sq_sum += u * u
        self._dt_resync_ticks += 1
        if self._dt_resync_ticks >= 4096:
            self._dt_resync_ticks = 0
            self._resync_dt_stats_locked()
        n = len(w)
        if n < 2:
            return 0.0
        mean_u = self._dt_u_sum / n
        var = (self._dt_u_sq_sum / n) - (mean_u * mean_u)
        return _sqrt(var) * 1_000_000.0 if var > 0.0 else 0.0

    def _compute_jitter_us(self) -> float:
        n = len(self._dt_window)
        if n < 2:
            return 0.0
        mean_u = self._dt_u_sum / n
        var = (self._dt_u_sq_sum / n) - (mean_u * mean_u)
        return _sqrt(var) * 1_000_000.0 if var > 0.0 else 0.0

    def step(
        self,
        raw_steer: float,
        raw_pitch: float,
        raw_roll: float,
        speed_uu: float,
        dt_override_s: float | None = None,
        source_name: str = "sim",
        map_name: str = "Training",
        throttle: float = 1.0,
        boost: bool = False,
        brake: bool = False,
        jump: bool = False,
        dodge: bool = False,
        airborne: bool = False,
        integrate_speed: bool = False,
    ) -> TickTelemetry:
        """Advance the kinematic curve & canonical RL physics engine by one delta-time tick."""
        with self._lock:
            if dt_override_s is not None:
                dt_s = 1e-6 if dt_override_s < 1e-6 else (0.25 if dt_override_s > 0.25 else float(dt_override_s))
            else:
                now_ns = _perf_counter_ns()
                if self._prev_ns is None:
                    dt_s = 1.0 / 240.0
                else:
                    dt_raw = (now_ns - self._prev_ns) * 1e-9
                    dt_s = 1e-6 if dt_raw < 1e-6 else (0.25 if dt_raw > 0.25 else dt_raw)
                self._prev_ns = now_ns

            cfg = self._config
            # Use previous real integrated speed for dynamic speed_exp curve lookup when integrating
            if integrate_speed:
                v_eval = self._rl_physics.state.speed_uu
            else:
                v_eval = 0.0 if speed_uu < 0.0 else (2300.0 if speed_uu > 2300.0 else float(speed_uu))

            used_axes3d = False
            if self._use_lut and cfg.family != "speed_exp":
                lut_vals = self._lut.values
                if cfg.deadzone_shape == "circle":
                    dx, dy = apply_deadzone_2d(raw_steer, raw_pitch, cfg.deadzone, "circle")
                    c_steer, c_pitch = evaluate_stick_2d(dx, dy, self._no_dz_config, speed_uu=v_eval)
                else:
                    c_steer = sample_lut(lut_vals, raw_steer)
                    c_pitch = sample_lut(lut_vals, raw_pitch)
                c_roll = sample_lut(lut_vals, raw_roll)
                eff_k = cfg.exp_k if cfg.family == "exponential" else 0.0
            else:
                c_steer, c_pitch, c_roll, eff_k = evaluate_axes_3d(raw_steer, raw_pitch, raw_roll, cfg, v_eval)
                used_axes3d = True

            # Exact dt-invariant exponential smoothing filter:
            tau = self._tau_s
            alpha = 1.0 if tau <= 0.0 else (1.0 - _exp(-dt_s / tau))

            prev_steer = self._prev_steer
            prev_pitch = self._prev_pitch
            prev_roll = self._prev_roll
            pull_delta = c_steer - prev_steer

            s_steer = prev_steer + alpha * pull_delta
            s_pitch = prev_pitch + alpha * (c_pitch - prev_pitch)
            s_roll = prev_roll + alpha * (c_roll - prev_roll)

            inv_dt = 1.0 / dt_s
            d_steer_dt = (s_steer - prev_steer) * inv_dt
            d_pitch_dt = (s_pitch - prev_pitch) * inv_dt
            d2_steer_dt2 = (d_steer_dt - self._prev_d_steer_dt) * inv_dt

            # Advance canonical RL physics (boost economy, fast-aerial Z lift, air torque/damping, dodge/flip-cancel)
            rl_st = self._rl_physics.step(
                s_steer,
                s_pitch,
                s_roll,
                v_eval,
                throttle,
                boost,
                brake,
                jump,
                dodge,
                airborne,
                dt_s,
                integrate_speed,
            )
            rv = rl_st.speed_uu
            v = 0.0 if rv < 0.0 else (2300.0 if rv > 2300.0 else rv)

            # Rocket League planar kinematics with RK2 midpoint integration
            kappa = steering_curvature(v)
            radius = 1.0 / kappa
            yaw_rate = v * kappa * s_steer

            heading = self._heading_rad
            mid_heading = heading + 0.5 * yaw_rate * dt_s
            self._pos_x_uu += v * _cos(mid_heading) * dt_s
            self._pos_y_uu += v * _sin(mid_heading) * dt_s
            self._heading_rad = (heading + yaw_rate * dt_s + _pi) % _TWO_PI - _pi

            sup_ratio = supersonic_ratio(v)
            bleed = (s_steer > 0.8 or s_steer < -0.8) and (sup_ratio > 0.5)
            leak_pct = torque_leakage_pct(s_steer, s_pitch, s_roll)
            cone_deg, _, cone_in = speedflip_cone_values(s_steer, s_pitch, cfg.dodge_deadzone)

            # Passive symbolic Newton-Euler step: F = m * dv/dt (SI), tau = I * dw/dt + w x (I w)
            ne_solver = self._newton
            force_net = ne_solver._mass * (((v - self._prev_speed_uu) * ne_solver._unit_scale) * inv_dt)
            self._prev_speed_uu = v
            ne = ne_solver.step(s_steer, s_pitch, s_roll, v, force_net, dt_s)

            if not used_axes3d or (cfg.family == "speed_exp" and v != v_eval):
                if cfg.family == "exponential":
                    eff_k = cfg.exp_k
                elif cfg.family == "speed_exp":
                    eff_k = effective_speed_exp_k(v, cfg.exp_k, cfg.speed_coupling)
                else:
                    eff_k = 0.0

            self._prev_steer = s_steer
            self._prev_pitch = s_pitch
            self._prev_roll = s_roll
            self._prev_d_steer_dt = d_steer_dt
            tick_idx = self._tick_index + 1
            self._tick_index = tick_idx
            if bleed:
                self._friction_bleed_count += 1
            if cone_in:
                self._cone_hit_count += 1

            jitter_us = self._push_dt_and_jitter_us_locked(dt_s)
            tel = TickTelemetry(
                _time_fn(),
                tick_idx,
                dt_s,
                dt_s * 1000.0,
                inv_dt,
                jitter_us,
                float(raw_steer),
                float(raw_pitch),
                float(raw_roll),
                c_steer,
                c_pitch,
                c_roll,
                s_steer,
                s_pitch,
                s_roll,
                d_steer_dt,
                d2_steer_dt2,
                d_pitch_dt,
                v,
                kappa,
                radius,
                yaw_rate,
                self._heading_rad,
                self._pos_x_uu,
                self._pos_y_uu,
                sup_ratio,
                bleed,
                leak_pct,
                cone_deg,
                cone_in,
                source_name,
                map_name,
                ne.wx,
                ne.wy,
                ne.wz,
                ne.slip_ratio,
                ne.mechanical_power,
                ne.drag_force_n,
                ne.drag_power_w,
                ne.linear_power_w,
                ne.rotational_power_w,
                eff_k,
                rl_st.throttle_accel,
                rl_st.boost_amount,
                rl_st.boost_active,
                rl_st.boost_wasted_at_supersonic,
                rl_st.wx,
                rl_st.wy,
                rl_st.wz,
                rl_st.omega_norm,
                rl_st.pitch_angle_rad * _RAD_TO_DEG,
                rl_st.pos_z_uu,
                rl_st.vel_z_uu,
                rl_st.grounded,
                rl_st.dodge_active,
                rl_st.flip_cancel_active,
                alpha,
                pull_delta,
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
            "jitter_us": _sqrt(var_s) * 1_000_000.0,
            "effective_hz": (1.0 / avg_s) if avg_s > 0.0 else 0.0,
            "friction_bleed_count": bleeds,
            "speedflip_cone_hit_ratio": (cone_hits / ticks) if ticks > 0 else 0.0,
            "last": last,
        }

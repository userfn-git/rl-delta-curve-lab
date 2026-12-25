"""Canonical Rocket League vehicle physics: Throttle/Boost, Boost Economy, Fast-Aerial Lift, Air Torque/Damping, Dodge & Flip Cancel."""

from __future__ import annotations

from dataclasses import dataclass
import math

_exp = math.exp
_sqrt = math.sqrt
_hypot = math.hypot
_sin = math.sin
_cos = math.cos
_HALF_PI = 0.5 * math.pi


def _clamp(v: float, lo: float, hi: float) -> float:
    if v < lo:
        return lo
    if v > hi:
        return hi
    return float(v)


@dataclass(frozen=True, slots=True)
class RLPhysicsParams:
    """Canonical Rocket League physics constants isolated from equations (zero magic numbers inside step logic)."""

    max_speed_uu: float = 2300.0
    supersonic_speed_uu: float = 2200.0
    supersonic_waste_uu: float = 2295.0
    throttle_top_speed_uu: float = 1410.0
    throttle_knee_speed_uu: float = 1400.0
    throttle_accel_0: float = 1600.0
    throttle_accel_knee: float = 160.0

    boost_accel: float = 991.6667
    boost_max_amount: float = 100.0
    boost_start_amount: float = 100.0
    boost_burn_rate_per_s: float = 100.0 / 3.0
    infinite_boost: bool = False

    brake_decel: float = 3500.0
    coast_decel: float = 525.0

    # Canonical UE3 DefaultGravityZ = -650.0 uu/s^2
    gravity_z: float = -650.0
    jump_impulse_z: float = 291.6667
    jump_hold_accel_z: float = 1458.3333
    jump_hold_max_s: float = 0.2
    second_jump_impulse_z: float = 291.6667

    dodge_window_s: float = 1.25
    dodge_impulse: float = 500.0
    dodge_torque_s: float = 0.65
    dodge_pitch_torque: float = 18.0
    dodge_roll_torque: float = 24.0
    dodge_stick_threshold: float = 0.50
    flip_cancel_threshold: float = 0.75

    # (Roll, Pitch, Yaw) air control torques (rad/s^2) & damping rates (1/s)
    # Roll damping is always active; Pitch & Yaw damping scale with (1 - |u|).
    air_torque: tuple[float, float, float] = (38.34, 12.15, 9.11)
    air_damping: tuple[float, float, float] = (4.47, 2.79, 1.88)
    max_omega: float = 5.5

    @classmethod
    def default_preset(cls) -> RLPhysicsParams:
        return cls()

    def to_dict(self) -> dict:
        return {
            "max_speed_uu": self.max_speed_uu,
            "supersonic_speed_uu": self.supersonic_speed_uu,
            "supersonic_waste_uu": self.supersonic_waste_uu,
            "throttle_top_speed_uu": self.throttle_top_speed_uu,
            "throttle_knee_speed_uu": self.throttle_knee_speed_uu,
            "throttle_accel_0": self.throttle_accel_0,
            "throttle_accel_knee": self.throttle_accel_knee,
            "boost_accel": self.boost_accel,
            "boost_max_amount": self.boost_max_amount,
            "boost_start_amount": self.boost_start_amount,
            "boost_burn_rate_per_s": self.boost_burn_rate_per_s,
            "infinite_boost": self.infinite_boost,
            "brake_decel": self.brake_decel,
            "coast_decel": self.coast_decel,
            "gravity_z": self.gravity_z,
            "jump_impulse_z": self.jump_impulse_z,
            "jump_hold_accel_z": self.jump_hold_accel_z,
            "jump_hold_max_s": self.jump_hold_max_s,
            "second_jump_impulse_z": self.second_jump_impulse_z,
            "dodge_window_s": self.dodge_window_s,
            "dodge_impulse": self.dodge_impulse,
            "dodge_torque_s": self.dodge_torque_s,
            "dodge_pitch_torque": self.dodge_pitch_torque,
            "dodge_roll_torque": self.dodge_roll_torque,
            "dodge_stick_threshold": self.dodge_stick_threshold,
            "flip_cancel_threshold": self.flip_cancel_threshold,
            "air_torque": [self.air_torque[0], self.air_torque[1], self.air_torque[2]],
            "air_damping": [self.air_damping[0], self.air_damping[1], self.air_damping[2]],
            "max_omega": self.max_omega,
        }


@dataclass(frozen=True, slots=True)
class RLPhysicsState:
    """Instantaneous canonical Rocket League kinematics, boost economy, and 3D air-control snapshot."""

    speed_uu: float = 0.0
    throttle_accel: float = 0.0
    boost_amount: float = 100.0
    boost_active: bool = False
    boost_wasted_at_supersonic: float = 0.0
    wx: float = 0.0
    wy: float = 0.0
    wz: float = 0.0
    omega_norm: float = 0.0
    pitch_angle_rad: float = 0.0
    pos_z_uu: float = 0.0
    vel_z_uu: float = 0.0
    grounded: bool = True
    jumps_used: int = 0
    jump_hold_s: float = 0.0
    dodge_active: bool = False
    dodge_remaining_s: float = 0.0
    dodge_impulse_uu: float = 0.0
    flip_cancel_active: bool = False
    effective_air_damp_pitch: float = 0.0
    effective_air_damp_yaw: float = 0.0

    def to_dict(self) -> dict:
        return {
            "speed_uu": self.speed_uu,
            "throttle_accel": self.throttle_accel,
            "boost_amount": self.boost_amount,
            "boost_active": self.boost_active,
            "boost_wasted_at_supersonic": self.boost_wasted_at_supersonic,
            "wx": self.wx,
            "wy": self.wy,
            "wz": self.wz,
            "omega_norm": self.omega_norm,
            "pitch_angle_rad": self.pitch_angle_rad,
            "pos_z_uu": self.pos_z_uu,
            "vel_z_uu": self.vel_z_uu,
            "grounded": self.grounded,
            "jumps_used": self.jumps_used,
            "jump_hold_s": self.jump_hold_s,
            "dodge_active": self.dodge_active,
            "dodge_remaining_s": self.dodge_remaining_s,
            "dodge_impulse_uu": self.dodge_impulse_uu,
            "flip_cancel_active": self.flip_cancel_active,
            "effective_air_damp_pitch": self.effective_air_damp_pitch,
            "effective_air_damp_yaw": self.effective_air_damp_yaw,
        }


def rl_throttle_accel(
    speed_uu: float,
    throttle: float,
    boost: bool,
    brake: bool,
    params: RLPhysicsParams | None = None,
) -> float:
    """Compute Rocket League piecewise ground acceleration (uu/s^2)."""
    p = params if params is not None else RLPhysicsParams.default_preset()
    v = float(speed_uu)
    av = -v if v < 0.0 else v
    thr = -1.0 if throttle < -1.0 else (1.0 if throttle > 1.0 else float(throttle))
    sign_v = 1.0 if v > 1e-6 else (-1.0 if v < -1e-6 else 0.0)

    if brake or (thr != 0.0 and sign_v != 0.0 and (thr * sign_v < 0.0)):
        accel = (-p.brake_decel * sign_v) if sign_v != 0.0 else (thr * p.throttle_accel_0)
    elif abs(thr) < 1e-6 and not boost:
        accel = -p.coast_decel * sign_v
    else:
        drive_dir = 1.0 if (boost and abs(thr) < 1e-6) else (1.0 if thr >= 0.0 else -1.0)
        mag = 1.0 if boost else (-thr if thr < 0.0 else thr)
        if av <= p.throttle_knee_speed_uu:
            t = av / p.throttle_knee_speed_uu if p.throttle_knee_speed_uu > 0.0 else 0.0
            curve_a = p.throttle_accel_0 + t * (p.throttle_accel_knee - p.throttle_accel_0)
        elif av < p.throttle_top_speed_uu:
            span = p.throttle_top_speed_uu - p.throttle_knee_speed_uu
            t = (av - p.throttle_knee_speed_uu) / span if span > 0.0 else 1.0
            curve_a = p.throttle_accel_knee * (1.0 - t)
        else:
            curve_a = 0.0
        accel = drive_dir * mag * curve_a

    if boost and v < p.max_speed_uu:
        accel += p.boost_accel

    return float(accel)


def exact_linear_damped_step(
    w0: float,
    drive_accel: float,
    damping_rate: float,
    dt_s: float,
) -> float:
    """Exact dt-invariant analytical integrator for dw/dt = drive_accel - damping_rate * w."""
    if dt_s <= 0.0:
        return float(w0)
    d = 0.0 if damping_rate < 0.0 else damping_rate
    if d <= 1e-12:
        return w0 + drive_accel * dt_s
    decay = _exp(-d * dt_s)
    return w0 * decay + (drive_accel / d) * (1.0 - decay)


def clamp_spherical_omega(
    wx: float,
    wy: float,
    wz: float,
    max_omega: float,
) -> tuple[float, float, float]:
    """Enforce Rocket League's true 3D spherical angular speed ceiling ||omega|| <= max_omega."""
    lim = 0.0 if max_omega < 0.0 else max_omega
    norm = _sqrt(wx * wx + wy * wy + wz * wz)
    if norm <= lim or norm <= 0.0:
        return (float(wx), float(wy), float(wz))
    scale = lim / norm
    return (wx * scale, wy * scale, wz * scale)


class RLPhysicsEngine:
    """Stateful passive Rocket League physics solver with real boost economy & fast-aerial lift."""

    def __init__(self, params: RLPhysicsParams | None = None) -> None:
        p = params if params is not None else RLPhysicsParams.default_preset()
        self.params = p
        self._max_speed = p.max_speed_uu
        self._inv_max_speed = 1.0 / p.max_speed_uu if p.max_speed_uu > 0.0 else 0.0
        self._supersonic_waste = p.supersonic_waste_uu
        self._knee_speed = p.throttle_knee_speed_uu
        self._inv_knee_speed = 1.0 / p.throttle_knee_speed_uu if p.throttle_knee_speed_uu > 0.0 else 0.0
        self._top_speed = p.throttle_top_speed_uu
        span = p.throttle_top_speed_uu - p.throttle_knee_speed_uu
        self._inv_top_span = 1.0 / span if span > 0.0 else 0.0
        self._thr_a0 = p.throttle_accel_0
        self._thr_ak = p.throttle_accel_knee
        self._thr_slope = p.throttle_accel_knee - p.throttle_accel_0
        self._boost_accel = p.boost_accel
        self._boost_max = p.boost_max_amount
        self._boost_burn = p.boost_burn_rate_per_s
        self._inf_boost = p.infinite_boost
        self._brake_decel = p.brake_decel
        self._coast_decel = p.coast_decel
        self._gravity_z = p.gravity_z
        self._jump_imp = p.jump_impulse_z
        self._jump_hold_acc = p.jump_hold_accel_z
        self._jump_hold_max = p.jump_hold_max_s
        self._second_jump_imp = p.second_jump_impulse_z
        self._dodge_window = p.dodge_window_s
        self._dodge_imp = p.dodge_impulse
        self._dodge_torque_s = p.dodge_torque_s
        self._dodge_pitch_tq = p.dodge_pitch_torque
        self._dodge_roll_tq = p.dodge_roll_torque
        self._dodge_stick_th = p.dodge_stick_threshold
        self._flip_cancel_th = p.flip_cancel_threshold
        self._tr, self._tp, self._ty = p.air_torque
        self._dr, self._dp, self._dy = p.air_damping
        self._max_omega = p.max_omega

        self._prev_jump = False
        self._prev_dodge = False
        self._air_timer_s = 0.0
        self._dodge_pitch_sign = 0.0
        self._dodge_roll_sign = 0.0
        self._dodge_remaining_s = 0.0
        self._boost_wasted = 0.0
        self.state = RLPhysicsState(
            boost_amount=_clamp(p.boost_start_amount, 0.0, p.boost_max_amount)
        )

    def reset(self, boost_amount: float | None = None) -> None:
        b = self.params.boost_start_amount if boost_amount is None else float(boost_amount)
        b_clamped = _clamp(b, 0.0, self._boost_max)
        self._prev_jump = False
        self._prev_dodge = False
        self._air_timer_s = 0.0
        self._dodge_pitch_sign = 0.0
        self._dodge_roll_sign = 0.0
        self._dodge_remaining_s = 0.0
        self._boost_wasted = 0.0
        self.state = RLPhysicsState(boost_amount=b_clamped)

    def refill_boost(self, amount: float | None = None) -> None:
        target = self._boost_max if amount is None else float(amount)
        b_clamped = _clamp(target, 0.0, self._boost_max)
        st = self.state
        self.state = RLPhysicsState(
            speed_uu=st.speed_uu,
            throttle_accel=st.throttle_accel,
            boost_amount=b_clamped,
            boost_active=st.boost_active,
            boost_wasted_at_supersonic=st.boost_wasted_at_supersonic,
            wx=st.wx,
            wy=st.wy,
            wz=st.wz,
            omega_norm=st.omega_norm,
            pitch_angle_rad=st.pitch_angle_rad,
            pos_z_uu=st.pos_z_uu,
            vel_z_uu=st.vel_z_uu,
            grounded=st.grounded,
            jumps_used=st.jumps_used,
            jump_hold_s=st.jump_hold_s,
            dodge_active=st.dodge_active,
            dodge_remaining_s=st.dodge_remaining_s,
            dodge_impulse_uu=st.dodge_impulse_uu,
            flip_cancel_active=st.flip_cancel_active,
            effective_air_damp_pitch=st.effective_air_damp_pitch,
            effective_air_damp_yaw=st.effective_air_damp_yaw,
        )

    def step(
        self,
        steer: float,
        pitch: float,
        roll: float,
        speed_uu: float,
        throttle: float = 1.0,
        boost: bool = False,
        brake: bool = False,
        jump: bool = False,
        dodge: bool = False,
        airborne: bool = False,
        dt_s: float = 1.0 / 240.0,
        integrate_speed: bool = False,
    ) -> RLPhysicsState:
        """Advance RL ground/boost/economy, fast-aerial Z lift, dodge/flip-cancel, and 3D air rotation."""
        dt = 1e-6 if dt_s < 1e-6 else (0.25 if dt_s > 0.25 else dt_s)
        st = self.state

        u_steer = -1.0 if steer < -1.0 else (1.0 if steer > 1.0 else steer)
        u_pitch = -1.0 if pitch < -1.0 else (1.0 if pitch > 1.0 else pitch)
        u_roll = -1.0 if roll < -1.0 else (1.0 if roll > 1.0 else roll)

        # Boost economy: decrement finite tank unless infinite_boost is enabled
        boost_amount = st.boost_amount
        boost_active = False
        consumed = 0.0
        if boost and (self._inf_boost or boost_amount > 1e-6):
            boost_active = True
            burn = self._boost_burn * dt
            if self._inf_boost:
                consumed = burn
            else:
                consumed = boost_amount if boost_amount < burn else burn
                boost_amount -= consumed
                if boost_amount < 1e-6:
                    boost_amount = 0.0

        max_speed = self._max_speed
        if integrate_speed:
            cur_speed = st.speed_uu
        else:
            cur_speed = 0.0 if speed_uu < 0.0 else (max_speed if speed_uu > max_speed else speed_uu)

        if boost_active and cur_speed >= self._supersonic_waste:
            self._boost_wasted += consumed

        # Inlined Rocket League piecewise throttle/boost/brake/coast acceleration
        av = -cur_speed if cur_speed < 0.0 else cur_speed
        thr = -1.0 if throttle < -1.0 else (1.0 if throttle > 1.0 else throttle)
        sign_v = 1.0 if cur_speed > 1e-6 else (-1.0 if cur_speed < -1e-6 else 0.0)
        abs_thr = -thr if thr < 0.0 else thr
        if brake or (thr != 0.0 and sign_v != 0.0 and (thr * sign_v < 0.0)):
            accel = (-self._brake_decel * sign_v) if sign_v != 0.0 else (thr * self._thr_a0)
        elif abs_thr < 1e-6 and not boost_active:
            accel = -self._coast_decel * sign_v
        else:
            drive_dir = 1.0 if (boost_active and abs_thr < 1e-6) else (1.0 if thr >= 0.0 else -1.0)
            mag = 1.0 if boost_active else abs_thr
            if av <= self._knee_speed:
                t = av * self._inv_knee_speed
                curve_a = self._thr_a0 + t * self._thr_slope
            elif av < self._top_speed:
                t = (av - self._knee_speed) * self._inv_top_span
                curve_a = self._thr_ak * (1.0 - t)
            else:
                curve_a = 0.0
            accel = drive_dir * mag * curve_a
        if boost_active and cur_speed < max_speed:
            accel += self._boost_accel

        # Jump / Fast-Aerial / Dodge / Flip-Cancel Z kinematics
        b_jump = True if jump else False
        b_dodge = True if dodge else False
        jump_rising = b_jump and not self._prev_jump
        dodge_rising = b_dodge and not self._prev_dodge
        self._prev_jump = b_jump
        self._prev_dodge = b_dodge

        pos_z = st.pos_z_uu
        vel_z = st.vel_z_uu
        grounded = st.grounded
        jumps_used = st.jumps_used
        jump_hold_s = st.jump_hold_s
        pitch_angle = st.pitch_angle_rad
        dodge_impulse_uu = 0.0

        if airborne and grounded and pos_z <= 0.0 and not jump_rising:
            grounded = False

        if grounded and jump_rising:
            grounded = False
            vel_z += self._jump_imp
            jumps_used = 1
            jump_hold_s = 0.0
            self._air_timer_s = 0.0
        elif not grounded:
            self._air_timer_s += dt
            if b_jump and jumps_used == 1 and jump_hold_s < self._jump_hold_max:
                rem = self._jump_hold_max - jump_hold_s
                hold_dt = dt if dt < rem else rem
                vel_z += self._jump_hold_acc * hold_dt
                jump_hold_s += hold_dt

            if (jump_rising and jumps_used < 2 and self._air_timer_s <= self._dodge_window) or (
                dodge_rising and self._dodge_remaining_s <= 0.0
            ):
                if dodge_rising or _hypot(u_steer, u_pitch) >= self._dodge_stick_th:
                    self._dodge_remaining_s = self._dodge_torque_s
                    self._dodge_pitch_sign = 1.0 if u_pitch > 0.1 else (-1.0 if u_pitch < -0.1 else 0.0)
                    self._dodge_roll_sign = 1.0 if u_steer > 0.1 else (-1.0 if u_steer < -0.1 else 0.0)
                    if self._dodge_pitch_sign == 0.0 and self._dodge_roll_sign == 0.0:
                        self._dodge_pitch_sign = 1.0
                    speed_factor = 1.0 - (cur_speed * self._inv_max_speed)
                    if speed_factor < 0.0:
                        speed_factor = 0.0
                    dodge_impulse_uu = self._dodge_imp * (0.35 + 0.65 * speed_factor)
                    if vel_z < 0.0:
                        vel_z = 0.0
                    jumps_used = 2
                else:
                    vel_z += self._second_jump_imp
                    jumps_used = 2

        # 3D Air Control Torque & Asymmetric Damping (exact dt-invariant exponential step)
        ap = -u_pitch if u_pitch < 0.0 else u_pitch
        as_ = -u_steer if u_steer < 0.0 else u_steer
        eff_dp = self._dp * (1.0 - (1.0 if ap > 1.0 else ap))
        eff_dy = self._dy * (1.0 - (1.0 if as_ > 1.0 else as_))

        drive_r = self._tr * u_roll
        drive_p = self._tp * u_pitch
        drive_y = self._ty * u_steer

        dodge_active = self._dodge_remaining_s > 0.0
        if dodge_active:
            drive_r += self._dodge_roll_tq * self._dodge_roll_sign
            drive_p += self._dodge_pitch_tq * self._dodge_pitch_sign
            rem_d = self._dodge_remaining_s - dt
            self._dodge_remaining_s = 0.0 if rem_d < 0.0 else rem_d

        dr = self._dr
        if dr <= 1e-12:
            wx = st.wx + drive_r * dt
        else:
            dec_r = _exp(-dr * dt)
            wx = st.wx * dec_r + (drive_r / dr) * (1.0 - dec_r)

        if eff_dp <= 1e-12:
            wy = st.wy + drive_p * dt
        else:
            dec_p = _exp(-eff_dp * dt)
            wy = st.wy * dec_p + (drive_p / eff_dp) * (1.0 - dec_p)

        if eff_dy <= 1e-12:
            wz = st.wz + drive_y * dt
        else:
            dec_y = _exp(-eff_dy * dt)
            wz = st.wz * dec_y + (drive_y / eff_dy) * (1.0 - dec_y)

        # Flip Cancel: strong opposing pitch cancels wy while keeping roll wx alive
        flip_cancel_active = False
        if (
            dodge_active
            and self._dodge_pitch_sign != 0.0
            and (u_pitch * self._dodge_pitch_sign) < 0.0
            and ap >= self._flip_cancel_th
        ):
            flip_cancel_active = True
            wy = 0.0

        # Spherical angular speed ceiling ||omega|| <= max_omega
        lim = self._max_omega
        omega_norm = _sqrt(wx * wx + wy * wy + wz * wz)
        if omega_norm > lim and omega_norm > 0.0:
            scale = lim / omega_norm
            wx *= scale
            wy *= scale
            wz *= scale
            omega_norm = lim

        # Fast-Aerial pitch integration & boost vertical lift projection vs gravity (-650 uu/s^2)
        if not grounded:
            pitch_angle += wy * dt
            if pitch_angle < -_HALF_PI:
                pitch_angle = -_HALF_PI
            elif pitch_angle > _HALF_PI:
                pitch_angle = _HALF_PI
            az = self._gravity_z + (self._boost_accel * _sin(pitch_angle) if boost_active else 0.0)
            vel_z += az * dt
            pos_z += vel_z * dt
            if pos_z <= 0.0 and not airborne:
                pos_z = 0.0
                vel_z = 0.0
                grounded = True
                jumps_used = 0
                jump_hold_s = 0.0
                pitch_angle = 0.0
                self._air_timer_s = 0.0
                self._dodge_remaining_s = 0.0
                self._dodge_pitch_sign = 0.0
                self._dodge_roll_sign = 0.0
            elif pos_z < 0.0:
                pos_z = 0.0
                if vel_z < 0.0:
                    vel_z = 0.0
        else:
            pos_z = 0.0
            vel_z = 0.0
            pitch_angle = 0.0

        if integrate_speed:
            if not grounded and boost_active:
                horiz_accel = self._boost_accel * _cos(pitch_angle)
            elif not grounded:
                horiz_accel = 0.0
            else:
                horiz_accel = accel
            next_speed = cur_speed + horiz_accel * dt + dodge_impulse_uu
            if next_speed < 0.0:
                next_speed = 0.0
            elif next_speed > max_speed:
                next_speed = max_speed
            if grounded and abs_thr < 1e-6 and not boost_active and next_speed < 4.0:
                next_speed = 0.0
        else:
            next_speed = cur_speed

        new_state = RLPhysicsState(
            next_speed,
            accel,
            boost_amount,
            boost_active,
            self._boost_wasted,
            wx,
            wy,
            wz,
            omega_norm,
            pitch_angle,
            pos_z,
            vel_z,
            grounded,
            jumps_used,
            jump_hold_s,
            self._dodge_remaining_s > 0.0,
            self._dodge_remaining_s,
            dodge_impulse_uu,
            flip_cancel_active,
            eff_dp,
            eff_dy,
        )
        self.state = new_state
        return new_state

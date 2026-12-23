"""Canonical Rocket League vehicle physics: Throttle/Boost, Boost Economy, Fast-Aerial Lift, Air Torque/Damping, Dodge & Flip Cancel."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math


def _clamp(v: float, lo: float, hi: float) -> float:
    if v < lo:
        return lo
    if v > hi:
        return hi
    return float(v)


@dataclass(frozen=True)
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
        data = asdict(self)
        data["air_torque"] = list(self.air_torque)
        data["air_damping"] = list(self.air_damping)
        return data


@dataclass(frozen=True)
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
        return asdict(self)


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
    av = abs(v)
    thr = _clamp(float(throttle), -1.0, 1.0)
    sign_v = 1.0 if v > 1e-6 else (-1.0 if v < -1e-6 else 0.0)

    accel = 0.0
    if brake or (thr != 0.0 and sign_v != 0.0 and (thr * sign_v < 0.0)):
        if sign_v != 0.0:
            accel = -p.brake_decel * sign_v
        else:
            accel = thr * p.throttle_accel_0
    elif abs(thr) < 1e-6 and not boost:
        accel = -p.coast_decel * sign_v
    else:
        drive_dir = 1.0 if (boost and abs(thr) < 1e-6) else (1.0 if thr >= 0.0 else -1.0)
        mag = 1.0 if boost else abs(thr)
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
    dt = float(dt_s)
    if dt <= 0.0:
        return float(w0)
    d = max(0.0, float(damping_rate))
    a = float(drive_accel)
    w = float(w0)
    if d <= 1e-12:
        return w + a * dt
    decay = math.exp(-d * dt)
    return w * decay + (a / d) * (1.0 - decay)


def clamp_spherical_omega(
    wx: float,
    wy: float,
    wz: float,
    max_omega: float,
) -> tuple[float, float, float]:
    """Enforce Rocket League's true 3D spherical angular speed ceiling ||omega|| <= max_omega."""
    lim = max(0.0, float(max_omega))
    norm = math.sqrt(wx * wx + wy * wy + wz * wz)
    if norm <= lim or norm <= 0.0:
        return (float(wx), float(wy), float(wz))
    scale = lim / norm
    return (float(wx) * scale, float(wy) * scale, float(wz) * scale)


class RLPhysicsEngine:
    """Stateful passive Rocket League physics solver with real boost economy & fast-aerial lift."""

    def __init__(self, params: RLPhysicsParams | None = None) -> None:
        self.params = params if params is not None else RLPhysicsParams.default_preset()
        self._prev_jump = False
        self._prev_dodge = False
        self._air_timer_s = 0.0
        self._dodge_pitch_sign = 0.0
        self._dodge_roll_sign = 0.0
        self._dodge_remaining_s = 0.0
        self._boost_wasted = 0.0
        self.state = RLPhysicsState(
            boost_amount=_clamp(self.params.boost_start_amount, 0.0, self.params.boost_max_amount)
        )

    def reset(self, boost_amount: float | None = None) -> None:
        b = self.params.boost_start_amount if boost_amount is None else float(boost_amount)
        b_clamped = _clamp(b, 0.0, self.params.boost_max_amount)
        self._prev_jump = False
        self._prev_dodge = False
        self._air_timer_s = 0.0
        self._dodge_pitch_sign = 0.0
        self._dodge_roll_sign = 0.0
        self._dodge_remaining_s = 0.0
        self._boost_wasted = 0.0
        self.state = RLPhysicsState(boost_amount=b_clamped)

    def refill_boost(self, amount: float | None = None) -> None:
        target = self.params.boost_max_amount if amount is None else float(amount)
        b_clamped = _clamp(target, 0.0, self.params.boost_max_amount)
        data = self.state.to_dict()
        data["boost_amount"] = b_clamped
        self.state = RLPhysicsState(**data)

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
        dt = _clamp(float(dt_s), 1e-6, 0.25)
        p = self.params
        st = self.state

        u_steer = _clamp(float(steer), -1.0, 1.0)
        u_pitch = _clamp(float(pitch), -1.0, 1.0)
        u_roll = _clamp(float(roll), -1.0, 1.0)

        # Boost economy: decrement finite tank unless infinite_boost is enabled
        boost_amount = st.boost_amount
        boost_active = False
        consumed = 0.0
        if boost and (p.infinite_boost or boost_amount > 1e-6):
            boost_active = True
            burn = p.boost_burn_rate_per_s * dt
            if p.infinite_boost:
                consumed = burn
            else:
                consumed = min(boost_amount, burn)
                boost_amount = max(0.0, boost_amount - consumed)
                if boost_amount < 1e-6:
                    boost_amount = 0.0

        cur_speed = st.speed_uu if integrate_speed else _clamp(float(speed_uu), 0.0, p.max_speed_uu)
        if boost_active and cur_speed >= p.supersonic_waste_uu:
            self._boost_wasted += consumed

        accel = rl_throttle_accel(
            speed_uu=cur_speed,
            throttle=throttle,
            boost=boost_active,
            brake=brake,
            params=p,
        )

        # Jump / Fast-Aerial / Dodge / Flip-Cancel Z kinematics
        jump_rising = bool(jump) and not self._prev_jump
        dodge_rising = bool(dodge) and not self._prev_dodge
        self._prev_jump = bool(jump)
        self._prev_dodge = bool(dodge)

        pos_z = st.pos_z_uu
        vel_z = st.vel_z_uu
        grounded = st.grounded
        jumps_used = st.jumps_used
        jump_hold_s = st.jump_hold_s
        pitch_angle = st.pitch_angle_rad
        dodge_impulse_uu = 0.0

        # Allow explicit airborne hint (e.g. simulator) to lift state smoothly
        if airborne and grounded and pos_z <= 0.0 and not jump_rising:
            grounded = False

        if grounded and jump_rising:
            grounded = False
            vel_z += p.jump_impulse_z
            jumps_used = 1
            jump_hold_s = 0.0
            self._air_timer_s = 0.0
        elif not grounded:
            self._air_timer_s += dt
            if jump and jumps_used == 1 and jump_hold_s < p.jump_hold_max_s:
                hold_dt = min(dt, p.jump_hold_max_s - jump_hold_s)
                vel_z += p.jump_hold_accel_z * hold_dt
                jump_hold_s += hold_dt

            stick_mag = math.hypot(u_steer, u_pitch)
            want_air_action = (
                (jump_rising and jumps_used < 2 and self._air_timer_s <= p.dodge_window_s)
                or (dodge_rising and self._dodge_remaining_s <= 0.0)
            )
            if want_air_action:
                if dodge_rising or stick_mag >= p.dodge_stick_threshold:
                    # Directional Dodge / Flip impulse
                    self._dodge_remaining_s = p.dodge_torque_s
                    self._dodge_pitch_sign = 1.0 if u_pitch > 0.1 else (-1.0 if u_pitch < -0.1 else 0.0)
                    self._dodge_roll_sign = 1.0 if u_steer > 0.1 else (-1.0 if u_steer < -0.1 else 0.0)
                    if self._dodge_pitch_sign == 0.0 and self._dodge_roll_sign == 0.0:
                        self._dodge_pitch_sign = 1.0
                    speed_factor = max(0.0, 1.0 - (cur_speed / p.max_speed_uu))
                    dodge_impulse_uu = p.dodge_impulse * (0.35 + 0.65 * speed_factor)
                    vel_z = max(vel_z, 0.0)
                    jumps_used = 2
                else:
                    # Fast-Aerial neutral second jump vertical lift
                    vel_z += p.second_jump_impulse_z
                    jumps_used = 2

        # 3D Air Control Torque & Asymmetric Damping (exact dt-invariant exponential step)
        tr, tp, ty = p.air_torque
        dr, dp, dy = p.air_damping

        eff_dp = dp * (1.0 - min(1.0, abs(u_pitch)))
        eff_dy = dy * (1.0 - min(1.0, abs(u_steer)))

        drive_r = tr * u_roll
        drive_p = tp * u_pitch
        drive_y = ty * u_steer

        dodge_active = self._dodge_remaining_s > 0.0
        if dodge_active:
            drive_r += p.dodge_roll_torque * self._dodge_roll_sign
            drive_p += p.dodge_pitch_torque * self._dodge_pitch_sign
            self._dodge_remaining_s = max(0.0, self._dodge_remaining_s - dt)

        wx = exact_linear_damped_step(st.wx, drive_r, dr, dt)
        wy = exact_linear_damped_step(st.wy, drive_p, eff_dp, dt)
        wz = exact_linear_damped_step(st.wz, drive_y, eff_dy, dt)

        # Flip Cancel: strong opposing pitch cancels wy while keeping roll wx alive
        flip_cancel_active = False
        if (
            dodge_active
            and self._dodge_pitch_sign != 0.0
            and (u_pitch * self._dodge_pitch_sign) < 0.0
            and abs(u_pitch) >= p.flip_cancel_threshold
        ):
            flip_cancel_active = True
            wy = 0.0

        wx, wy, wz = clamp_spherical_omega(wx, wy, wz, p.max_omega)
        omega_norm = math.sqrt(wx * wx + wy * wy + wz * wz)

        # Fast-Aerial pitch integration & boost vertical lift projection vs gravity (-650 uu/s^2)
        if not grounded:
            pitch_angle = _clamp(pitch_angle + wy * dt, -0.5 * math.pi, 0.5 * math.pi)
            az = p.gravity_z + (p.boost_accel * math.sin(pitch_angle) if boost_active else 0.0)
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
                vel_z = max(0.0, vel_z)
        else:
            pos_z = 0.0
            vel_z = 0.0
            pitch_angle = 0.0

        if integrate_speed:
            horiz_accel = accel
            if not grounded and boost_active:
                horiz_accel = p.boost_accel * math.cos(pitch_angle)
            elif not grounded:
                horiz_accel = 0.0
            next_speed = _clamp(cur_speed + horiz_accel * dt + dodge_impulse_uu, 0.0, p.max_speed_uu)
            # Zero out tiny coasting residual when idle
            if grounded and abs(throttle) < 1e-6 and not boost_active and next_speed < 4.0:
                next_speed = 0.0
        else:
            next_speed = cur_speed

        self.state = RLPhysicsState(
            speed_uu=next_speed,
            throttle_accel=accel,
            boost_amount=boost_amount,
            boost_active=boost_active,
            boost_wasted_at_supersonic=self._boost_wasted,
            wx=wx,
            wy=wy,
            wz=wz,
            omega_norm=omega_norm,
            pitch_angle_rad=pitch_angle,
            pos_z_uu=pos_z,
            vel_z_uu=vel_z,
            grounded=grounded,
            jumps_used=jumps_used,
            jump_hold_s=jump_hold_s,
            dodge_active=self._dodge_remaining_s > 0.0,
            dodge_remaining_s=self._dodge_remaining_s,
            dodge_impulse_uu=dodge_impulse_uu,
            flip_cancel_active=flip_cancel_active,
            effective_air_damp_pitch=eff_dp,
            effective_air_damp_yaw=eff_dy,
        )
        return self.state

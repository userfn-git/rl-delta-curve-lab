"""Purely symbolic 3D Newton-Euler rotational, aerodynamic drag, and power solver."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math


def aerodynamic_drag_force(
    v_si: float,
    air_density: float,
    drag_coeff: float,
    frontal_area: float,
) -> float:
    """Quadratic aerodynamic drag force: F_drag = 0.5 * rho * C_d * A * v * |v|."""
    v = float(v_si)
    return 0.5 * float(air_density) * float(drag_coeff) * float(frontal_area) * v * abs(v)


def aerodynamic_drag_power(
    v_si: float,
    air_density: float,
    drag_coeff: float,
    frontal_area: float,
) -> float:
    """Cubic aerodynamic drag power loss: P_drag = 0.5 * rho * C_d * A * |v|^3."""
    av = abs(float(v_si))
    return 0.5 * float(air_density) * float(drag_coeff) * float(frontal_area) * (av * av * av)


def terminal_velocity(
    drive_force: float,
    air_density: float,
    drag_coeff: float,
    frontal_area: float,
) -> float:
    """Equilibrium terminal velocity where F_drag(v_t) = F_drive."""
    f = float(drive_force)
    if f < 0.0:
        raise ValueError("drive_force must be >= 0")
    denom = float(air_density) * float(drag_coeff) * float(frontal_area)
    if denom <= 0.0:
        raise ValueError("air_density * drag_coeff * frontal_area must be > 0")
    return math.sqrt((2.0 * f) / denom)


@dataclass(frozen=True)
class NewtonEulerParams:
    """Symbolic rigid-body & aerodynamic parameters (zero constants hardcoded in equations)."""

    mass: float
    inertia: tuple[float, float, float]
    torque_gain: tuple[float, float, float]
    damping: tuple[float, float, float]
    max_omega: float
    side_slip_scale: float
    air_density: float = 0.0
    drag_coeff: float = 0.0
    frontal_area: float = 0.0
    rolling_coeff: float = 0.0
    gravity: float = 0.0
    unit_scale: float = 1.0

    def __post_init__(self) -> None:
        if self.mass <= 0.0:
            raise ValueError("mass must be > 0")
        if any(i <= 0.0 for i in self.inertia):
            raise ValueError("all inertia components (Ix, Iy, Iz) must be > 0")
        if any(z < 0.0 for z in self.damping):
            raise ValueError("all damping components must be >= 0")
        if self.max_omega <= 0.0:
            raise ValueError("max_omega must be > 0")
        if self.side_slip_scale < 0.0:
            raise ValueError("side_slip_scale must be >= 0")
        if self.air_density < 0.0:
            raise ValueError("air_density must be >= 0")
        if self.drag_coeff < 0.0:
            raise ValueError("drag_coeff must be >= 0")
        if self.frontal_area < 0.0:
            raise ValueError("frontal_area must be >= 0")
        if self.rolling_coeff < 0.0:
            raise ValueError("rolling_coeff must be >= 0")
        if self.gravity < 0.0:
            raise ValueError("gravity must be >= 0")
        if self.unit_scale <= 0.0:
            raise ValueError("unit_scale must be > 0")

    @classmethod
    def default_preset(cls) -> NewtonEulerParams:
        """Named baseline preset (100 uu = 1 m => unit_scale = 0.01) isolating constants from equations."""
        return cls(
            mass=180.0,
            inertia=(55.0, 75.0, 85.0),
            torque_gain=(380.0, 180.0, 460.0),
            damping=(12.0, 10.0, 12.0),
            max_omega=5.5,
            side_slip_scale=0.18,
            air_density=1.225,
            drag_coeff=0.32,
            frontal_area=2.1,
            rolling_coeff=0.015,
            gravity=9.80665,
            unit_scale=0.01,
        )

    def to_dict(self) -> dict:
        return {
            "mass": self.mass,
            "inertia": list(self.inertia),
            "torque_gain": list(self.torque_gain),
            "damping": list(self.damping),
            "max_omega": self.max_omega,
            "side_slip_scale": self.side_slip_scale,
            "air_density": self.air_density,
            "drag_coeff": self.drag_coeff,
            "frontal_area": self.frontal_area,
            "rolling_coeff": self.rolling_coeff,
            "gravity": self.gravity,
            "unit_scale": self.unit_scale,
        }


@dataclass(frozen=True)
class NewtonEulerState:
    """Instantaneous rotational, aerodynamic, and mechanical power state snapshot."""

    wx: float = 0.0
    wy: float = 0.0
    wz: float = 0.0
    tau_x: float = 0.0
    tau_y: float = 0.0
    tau_z: float = 0.0
    gyro_x: float = 0.0
    gyro_y: float = 0.0
    gyro_z: float = 0.0
    linear_momentum: float = 0.0
    lateral_speed: float = 0.0
    slip_ratio: float = 0.0
    mechanical_power: float = 0.0
    drag_force_n: float = 0.0
    rolling_force_n: float = 0.0
    net_force_n: float = 0.0
    accel_linear: float = 0.0
    drag_power_w: float = 0.0
    linear_power_w: float = 0.0
    rotational_power_w: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def _clamp_sym(v: float, limit: float) -> float:
    if v < -limit:
        return -limit
    if v > limit:
        return limit
    return v


def _gyro_cross(
    wx: float,
    wy: float,
    wz: float,
    ix: float,
    iy: float,
    iz: float,
) -> tuple[float, float, float]:
    """Compute gyroscopic coupling vector g = omega x (I * omega)."""
    return (
        wy * (iz * wz) - wz * (iy * wy),
        wz * (ix * wx) - wx * (iz * wz),
        wx * (iy * wy) - wy * (ix * wx),
    )


class NewtonEulerSolver:
    """RK2 symbolic Newton-Euler solver with aero drag, rolling resistance, and power balance."""

    def __init__(self, params: NewtonEulerParams | None = None) -> None:
        self.params = params if params is not None else NewtonEulerParams.default_preset()
        self.state = NewtonEulerState()

    def reset(self, wx: float = 0.0, wy: float = 0.0, wz: float = 0.0) -> None:
        lim = self.params.max_omega
        self.state = NewtonEulerState(
            wx=_clamp_sym(float(wx), lim),
            wy=_clamp_sym(float(wy), lim),
            wz=_clamp_sym(float(wz), lim),
        )

    def _angular_accel(
        self,
        wx: float,
        wy: float,
        wz: float,
        tx: float,
        ty: float,
        tz: float,
    ) -> tuple[float, float, float, float, float, float]:
        ix, iy, iz = self.params.inertia
        gx, gy, gz = _gyro_cross(wx, wy, wz, ix, iy, iz)
        return (
            (tx - gx) / ix,
            (ty - gy) / iy,
            (tz - gz) / iz,
            gx,
            gy,
            gz,
        )

    def step(
        self,
        steer: float,
        pitch: float,
        roll: float,
        speed_uu: float,
        force_net: float,
        dt_s: float,
    ) -> NewtonEulerState:
        """Advance angular, aerodynamic drag, rolling resistance, and power over step dt_s."""
        dt = float(dt_s)
        if dt <= 0.0:
            return self.state

        gx_gain, gy_gain, gz_gain = self.params.torque_gain
        zx, zy, zz = self.params.damping
        lim = self.params.max_omega

        u_roll = float(roll)
        u_pitch = float(pitch)
        u_steer = float(steer)

        tx = gx_gain * u_roll
        ty = gy_gain * u_pitch
        tz = gz_gain * u_steer

        wx0, wy0, wz0 = self.state.wx, self.state.wy, self.state.wz

        # Stage 1 & Stage 2 (RK2 midpoint) for driven axes: I * d(omega)/dt = tau - omega x (I * omega)
        k1x, k1y, k1z, gyro_x, gyro_y, gyro_z = self._angular_accel(wx0, wy0, wz0, tx, ty, tz)
        half_dt = 0.5 * dt
        k2x, k2y, k2z, _, _, _ = self._angular_accel(
            wx0 + half_dt * k1x,
            wy0 + half_dt * k1y,
            wz0 + half_dt * k1z,
            tx,
            ty,
            tz,
        )

        # Exact dt-invariant exponential damping on zero-torque axes
        if u_roll != 0.0:
            wx = _clamp_sym(wx0 + dt * k2x, lim)
        else:
            wx = _clamp_sym(wx0 * math.exp(-zx * dt), lim)

        if u_pitch != 0.0:
            wy = _clamp_sym(wy0 + dt * k2y, lim)
        else:
            wy = _clamp_sym(wy0 * math.exp(-zy * dt), lim)

        if u_steer != 0.0:
            wz = _clamp_sym(wz0 + dt * k2z, lim)
        else:
            wz = _clamp_sym(wz0 * math.exp(-zz * dt), lim)

        # Linear Newtonian force & power balance in SI units (v_si = speed_uu * unit_scale)
        v_si = float(speed_uu) * self.params.unit_scale
        drag_force = aerodynamic_drag_force(
            v_si,
            self.params.air_density,
            self.params.drag_coeff,
            self.params.frontal_area,
        )
        drag_power = aerodynamic_drag_power(
            v_si,
            self.params.air_density,
            self.params.drag_coeff,
            self.params.frontal_area,
        )
        sign_v = 1.0 if v_si > 0.0 else (-1.0 if v_si < 0.0 else 0.0)
        roll_force = self.params.rolling_coeff * self.params.mass * self.params.gravity * sign_v
        net_force = float(force_net) - drag_force - roll_force
        accel_linear = net_force / self.params.mass

        linear_momentum = self.params.mass * v_si
        lateral_speed = abs(v_si * wz * self.params.side_slip_scale)
        denom = lateral_speed + abs(v_si)
        slip_ratio = (lateral_speed / denom) if denom > 0.0 else 0.0

        linear_power = net_force * v_si
        rotational_power = (tx * wx) + (ty * wy) + (tz * wz)
        mechanical_power = linear_power + rotational_power

        self.state = NewtonEulerState(
            wx=wx,
            wy=wy,
            wz=wz,
            tau_x=tx,
            tau_y=ty,
            tau_z=tz,
            gyro_x=gyro_x,
            gyro_y=gyro_y,
            gyro_z=gyro_z,
            linear_momentum=linear_momentum,
            lateral_speed=lateral_speed,
            slip_ratio=slip_ratio,
            mechanical_power=mechanical_power,
            drag_force_n=drag_force,
            rolling_force_n=roll_force,
            net_force_n=net_force,
            accel_linear=accel_linear,
            drag_power_w=drag_power,
            linear_power_w=linear_power,
            rotational_power_w=rotational_power,
        )
        return self.state

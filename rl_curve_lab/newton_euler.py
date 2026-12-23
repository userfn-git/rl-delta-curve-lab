"""Purely symbolic 3D Newton-Euler rotational & linear dynamics solver."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math


@dataclass(frozen=True)
class NewtonEulerParams:
    """Symbolic rigid-body parameters (no numeric constants hardcoded in equations)."""

    mass: float
    inertia: tuple[float, float, float]
    torque_gain: tuple[float, float, float]
    damping: tuple[float, float, float]
    max_omega: float
    side_slip_scale: float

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

    @classmethod
    def default_preset(cls) -> NewtonEulerParams:
        """Named baseline preset isolating numeric values outside the symbolic solver."""
        return cls(
            mass=180.0,
            inertia=(55.0, 75.0, 85.0),
            torque_gain=(380.0, 180.0, 460.0),
            damping=(12.0, 10.0, 12.0),
            max_omega=5.5,
            side_slip_scale=0.18,
        )

    def to_dict(self) -> dict:
        return {
            "mass": self.mass,
            "inertia": list(self.inertia),
            "torque_gain": list(self.torque_gain),
            "damping": list(self.damping),
            "max_omega": self.max_omega,
            "side_slip_scale": self.side_slip_scale,
        }


@dataclass(frozen=True)
class NewtonEulerState:
    """Instantaneous rotational/linear Newton-Euler state snapshot."""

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
    """RK2 symbolic Newton-Euler solver with exact dt-invariant damping."""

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
        """Advance angular & linear dynamics over step dt_s."""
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

        v = float(speed_uu)
        linear_momentum = self.params.mass * v
        lateral_speed = abs(v * wz * self.params.side_slip_scale)
        denom = lateral_speed + abs(v)
        slip_ratio = (lateral_speed / denom) if denom > 0.0 else 0.0
        mechanical_power = float(force_net) * v + (tx * wx) + (ty * wy) + (tz * wz)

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
        )
        return self.state

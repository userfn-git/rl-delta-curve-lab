"""Purely symbolic 3D Newton-Euler rotational, aerodynamic drag, and power solver."""

from __future__ import annotations

from dataclasses import dataclass
import math

_exp = math.exp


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


@dataclass(frozen=True, slots=True)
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
            "inertia": [self.inertia[0], self.inertia[1], self.inertia[2]],
            "torque_gain": [self.torque_gain[0], self.torque_gain[1], self.torque_gain[2]],
            "damping": [self.damping[0], self.damping[1], self.damping[2]],
            "max_omega": self.max_omega,
            "side_slip_scale": self.side_slip_scale,
            "air_density": self.air_density,
            "drag_coeff": self.drag_coeff,
            "frontal_area": self.frontal_area,
            "rolling_coeff": self.rolling_coeff,
            "gravity": self.gravity,
            "unit_scale": self.unit_scale,
        }


@dataclass(frozen=True, slots=True)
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
        return {
            "wx": self.wx,
            "wy": self.wy,
            "wz": self.wz,
            "tau_x": self.tau_x,
            "tau_y": self.tau_y,
            "tau_z": self.tau_z,
            "gyro_x": self.gyro_x,
            "gyro_y": self.gyro_y,
            "gyro_z": self.gyro_z,
            "linear_momentum": self.linear_momentum,
            "lateral_speed": self.lateral_speed,
            "slip_ratio": self.slip_ratio,
            "mechanical_power": self.mechanical_power,
            "drag_force_n": self.drag_force_n,
            "rolling_force_n": self.rolling_force_n,
            "net_force_n": self.net_force_n,
            "accel_linear": self.accel_linear,
            "drag_power_w": self.drag_power_w,
            "linear_power_w": self.linear_power_w,
            "rotational_power_w": self.rotational_power_w,
        }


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
        p = params if params is not None else NewtonEulerParams.default_preset()
        self.params = p
        self._ix, self._iy, self._iz = p.inertia
        self._inv_ix = 1.0 / self._ix
        self._inv_iy = 1.0 / self._iy
        self._inv_iz = 1.0 / self._iz
        self._gx, self._gy, self._gz = p.torque_gain
        self._zx, self._zy, self._zz = p.damping
        self._lim = p.max_omega
        self._mass = p.mass
        self._inv_mass = 1.0 / p.mass
        self._unit_scale = p.unit_scale
        self._side_slip_scale = p.side_slip_scale
        self._aero_k = 0.5 * p.air_density * p.drag_coeff * p.frontal_area
        self._roll_f_mag = p.rolling_coeff * p.mass * p.gravity
        self.state = NewtonEulerState()

    def reset(self, wx: float = 0.0, wy: float = 0.0, wz: float = 0.0) -> None:
        lim = self._lim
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
        ix, iy, iz = self._ix, self._iy, self._iz
        gx = wy * (iz * wz) - wz * (iy * wy)
        gy = wz * (ix * wx) - wx * (iz * wz)
        gz = wx * (iy * wy) - wy * (ix * wx)
        return (
            (tx - gx) * self._inv_ix,
            (ty - gy) * self._inv_iy,
            (tz - gz) * self._inv_iz,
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
        if dt_s <= 0.0:
            return self.state

        ix = self._ix
        iy = self._iy
        iz = self._iz
        inv_ix = self._inv_ix
        inv_iy = self._inv_iy
        inv_iz = self._inv_iz
        lim = self._lim

        tx = self._gx * roll
        ty = self._gy * pitch
        tz = self._gz * steer

        st = self.state
        wx0 = st.wx
        wy0 = st.wy
        wz0 = st.wz

        # Stage 1 (RK2 midpoint)
        iy_wy1 = iy * wy0
        iz_wz1 = iz * wz0
        ix_wx1 = ix * wx0
        gyro_x = wy0 * iz_wz1 - wz0 * iy_wy1
        gyro_y = wz0 * ix_wx1 - wx0 * iz_wz1
        gyro_z = wx0 * iy_wy1 - wy0 * ix_wx1

        half_dt = 0.5 * dt_s
        mwx = wx0 + half_dt * ((tx - gyro_x) * inv_ix)
        mwy = wy0 + half_dt * ((ty - gyro_y) * inv_iy)
        mwz = wz0 + half_dt * ((tz - gyro_z) * inv_iz)

        # Stage 2 (RK2 midpoint)
        iy_wy2 = iy * mwy
        iz_wz2 = iz * mwz
        ix_wx2 = ix * mwx
        k2x = (tx - (mwy * iz_wz2 - mwz * iy_wy2)) * inv_ix
        k2y = (ty - (mwz * ix_wx2 - mwx * iz_wz2)) * inv_iy
        k2z = (tz - (mwx * iy_wy2 - mwy * ix_wx2)) * inv_iz

        # Exact dt-invariant exponential damping on zero-torque axes
        if roll != 0.0:
            wx = wx0 + dt_s * k2x
        else:
            wx = wx0 * _exp(-self._zx * dt_s)
        if wx < -lim:
            wx = -lim
        elif wx > lim:
            wx = lim

        if pitch != 0.0:
            wy = wy0 + dt_s * k2y
        else:
            wy = wy0 * _exp(-self._zy * dt_s)
        if wy < -lim:
            wy = -lim
        elif wy > lim:
            wy = lim

        if steer != 0.0:
            wz = wz0 + dt_s * k2z
        else:
            wz = wz0 * _exp(-self._zz * dt_s)
        if wz < -lim:
            wz = -lim
        elif wz > lim:
            wz = lim

        # Linear Newtonian force & power balance in SI units
        v_si = speed_uu * self._unit_scale
        av = -v_si if v_si < 0.0 else v_si
        aero_k = self._aero_k
        drag_force = aero_k * v_si * av
        drag_power = aero_k * (av * av * av)
        if v_si > 0.0:
            roll_force = self._roll_f_mag
        elif v_si < 0.0:
            roll_force = -self._roll_f_mag
        else:
            roll_force = 0.0
        net_force = force_net - drag_force - roll_force
        accel_linear = net_force * self._inv_mass

        linear_momentum = self._mass * v_si
        lat_raw = v_si * wz * self._side_slip_scale
        lateral_speed = -lat_raw if lat_raw < 0.0 else lat_raw
        denom = lateral_speed + av
        slip_ratio = (lateral_speed / denom) if denom > 0.0 else 0.0

        linear_power = net_force * v_si
        rotational_power = (tx * wx) + (ty * wy) + (tz * wz)

        new_state = NewtonEulerState(
            wx,
            wy,
            wz,
            tx,
            ty,
            tz,
            gyro_x,
            gyro_y,
            gyro_z,
            linear_momentum,
            lateral_speed,
            slip_ratio,
            linear_power + rotational_power,
            drag_force,
            roll_force,
            net_force,
            accel_linear,
            drag_power,
            linear_power,
            rotational_power,
        )
        self.state = new_state
        return new_state

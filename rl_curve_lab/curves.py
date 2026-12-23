"""Odd-symmetric response curves, 2D deadzones, and Rocket League kinematics."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Literal, Sequence

CurveFamily = Literal[
    "power",
    "s_curve",
    "dual_zone",
    "cubic_bezier",
    "newton_poly",
    "exponential",
    "speed_exp",
]
DeadzoneShape = Literal["cross", "circle"]

VALID_CURVE_FAMILIES: tuple[str, ...] = (
    "power",
    "s_curve",
    "dual_zone",
    "cubic_bezier",
    "newton_poly",
    "exponential",
    "speed_exp",
)
VALID_DEADZONE_SHAPES: tuple[str, ...] = ("cross", "circle")

# Approximate Rocket League grounded steering curvature knots: (speed_uu_s, kappa_inv_uu)
RL_CURVATURE_KNOTS: tuple[tuple[float, float], ...] = (
    (0.0, 0.00690),
    (500.0, 0.00398),
    (1000.0, 0.00235),
    (1500.0, 0.001375),
    (1750.0, 0.00110),
    (2300.0, 0.00088),
)


def clamp(v: float, lo: float, hi: float) -> float:
    """Clamp float value v into the inclusive interval [lo, hi]."""
    if v < lo:
        return lo
    if v > hi:
        return hi
    return float(v)


@dataclass
class CurveConfig:
    """Normalized configuration for odd-symmetric stick response curves."""

    family: CurveFamily = "power"
    deadzone: float = 0.05
    dodge_deadzone: float = 0.50
    deadzone_shape: DeadzoneShape = "cross"
    exponent: float = 1.35
    s_blend: float = 0.65
    dual_knee_x: float = 0.45
    dual_knee_y: float = 0.25
    dual_inner_exp: float = 1.2
    dual_outer_exp: float = 1.6
    bezier_p1: tuple[float, float] = (0.35, 0.10)
    bezier_p2: tuple[float, float] = (0.75, 0.90)
    newton_knots: tuple[tuple[float, float], ...] = (
        (0.0, 0.0),
        (0.25, 0.14),
        (0.50, 0.36),
        (0.75, 0.66),
        (1.0, 1.0),
    )
    exp_k: float = 2.5
    speed_coupling: float = 2.5
    reference_speed_uu: float = 1410.0
    sensitivity: float = 1.0

    def __post_init__(self) -> None:
        if self.family not in VALID_CURVE_FAMILIES:
            raise ValueError(f"Unsupported curve family: {self.family!r}")
        if self.deadzone_shape not in VALID_DEADZONE_SHAPES:
            raise ValueError(f"Unsupported deadzone shape: {self.deadzone_shape!r}")
        self.deadzone = clamp(float(self.deadzone), 0.0, 0.9)
        self.dodge_deadzone = clamp(float(self.dodge_deadzone), 0.1, 0.99)
        self.exponent = clamp(float(self.exponent), 0.25, 4.0)
        self.s_blend = clamp(float(self.s_blend), 0.0, 1.0)
        self.dual_knee_x = clamp(float(self.dual_knee_x), 0.05, 0.95)
        self.dual_knee_y = clamp(float(self.dual_knee_y), 0.01, 0.95)
        self.dual_inner_exp = clamp(float(self.dual_inner_exp), 0.25, 4.0)
        self.dual_outer_exp = clamp(float(self.dual_outer_exp), 0.25, 4.0)
        self.bezier_p1 = (
            clamp(float(self.bezier_p1[0]), 0.0, 1.0),
            clamp(float(self.bezier_p1[1]), 0.0, 1.0),
        )
        self.bezier_p2 = (
            clamp(float(self.bezier_p2[0]), 0.0, 1.0),
            clamp(float(self.bezier_p2[1]), 0.0, 1.0),
        )
        knots = tuple((clamp(float(pt[0]), 0.0, 1.0), clamp(float(pt[1]), 0.0, 1.0)) for pt in self.newton_knots)
        if len(knots) < 2:
            raise ValueError("newton_knots must contain at least 2 points")
        for i in range(1, len(knots)):
            if knots[i][0] <= knots[i - 1][0]:
                raise ValueError("newton_knots x coordinates must be strictly increasing")
        self.newton_knots = knots
        self.exp_k = clamp(float(self.exp_k), -8.0, 8.0)
        self.speed_coupling = clamp(float(self.speed_coupling), -6.0, 6.0)
        self.reference_speed_uu = clamp(float(self.reference_speed_uu), 0.0, 2300.0)
        self.sensitivity = clamp(float(self.sensitivity), 0.1, 10.0)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["bezier_p1"] = list(self.bezier_p1)
        data["bezier_p2"] = list(self.bezier_p2)
        data["newton_knots"] = [list(pt) for pt in self.newton_knots]
        return data

    def with_updates(self, updates: dict) -> CurveConfig:
        data = self.to_dict()
        for key, value in updates.items():
            if key not in data:
                continue
            if key in ("bezier_p1", "bezier_p2") and isinstance(value, (list, tuple)) and len(value) == 2:
                data[key] = (float(value[0]), float(value[1]))
            elif key == "newton_knots" and isinstance(value, (list, tuple)):
                data[key] = tuple((float(pt[0]), float(pt[1])) for pt in value)
            else:
                data[key] = value
        return CurveConfig(**data)


def apply_deadzone_1d(x: float, deadzone: float) -> float:
    """Apply odd-symmetric 1D deadzone with linear rescaling to [-1, 1]."""
    xc = clamp(float(x), -1.0, 1.0)
    d = clamp(float(deadzone), 0.0, 0.9)
    ax = abs(xc)
    if ax <= d:
        return 0.0
    return math.copysign((ax - d) / (1.0 - d), xc)


def apply_deadzone_2d(
    x: float,
    y: float,
    deadzone: float,
    shape: str = "cross",
) -> tuple[float, float]:
    """Apply 2D axial ('cross', Rocket League default) or radial ('circle') deadzone."""
    xc = clamp(float(x), -1.0, 1.0)
    yc = clamp(float(y), -1.0, 1.0)
    d = clamp(float(deadzone), 0.0, 0.9)
    if shape == "circle":
        mag = math.hypot(xc, yc)
        if mag <= d:
            return (0.0, 0.0)
        scaled = min(1.0, (mag - d) / (1.0 - d))
        factor = scaled / mag
        return (clamp(xc * factor, -1.0, 1.0), clamp(yc * factor, -1.0, 1.0))
    return (apply_deadzone_1d(xc, d), apply_deadzone_1d(yc, d))


def eval_exponential(a: float, k: float) -> float:
    """Normalized exponential response curve (exp(k*a) - 1) / (exp(k) - 1) with smooth k -> 0 limit."""
    ac = clamp(float(a), 0.0, 1.0)
    if ac <= 0.0:
        return 0.0
    if ac >= 1.0:
        return 1.0
    kf = clamp(float(k), -8.0, 8.0)
    if abs(kf) < 1e-6:
        return clamp(ac * (1.0 + 0.5 * kf * (ac - 1.0)), 0.0, 1.0)
    return clamp(math.expm1(kf * ac) / math.expm1(kf), 0.0, 1.0)


def effective_speed_exp_k(
    speed_uu: float,
    k_base: float,
    k_speed: float,
    max_speed_uu: float = 2300.0,
) -> float:
    """Compute effective exponential curvature k_eff(v) = clamp(k_base + k_speed * (v / v_max), -8, 8)."""
    vmax = float(max_speed_uu) if float(max_speed_uu) > 0.0 else 2300.0
    ratio = clamp(float(speed_uu) / vmax, 0.0, 1.0)
    return clamp(float(k_base) + float(k_speed) * ratio, -8.0, 8.0)


def eval_speed_exp(
    a: float,
    speed_uu: float,
    k_base: float,
    k_speed: float,
    max_speed_uu: float = 2300.0,
) -> float:
    """Evaluate speed-coupled dynamic exponential response curve f(a, v)."""
    return eval_exponential(a, effective_speed_exp_k(speed_uu, k_base, k_speed, max_speed_uu))


def _cubic_bezier_1d(t: float, p1: float, p2: float) -> float:
    """Evaluate cubic Bezier with endpoints P0=0, P3=1 at parameter t in [0, 1]."""
    u = 1.0 - t
    return 3.0 * u * u * t * p1 + 3.0 * u * t * t * p2 + t * t * t


def eval_bezier_y_for_x(
    a: float,
    p1: tuple[float, float],
    p2: tuple[float, float],
) -> float:
    """Solve B_x(t) = a by 28-step bisection and return clamp(B_y(t), 0, 1)."""
    target = clamp(float(a), 0.0, 1.0)
    if target <= 0.0:
        return 0.0
    if target >= 1.0:
        return 1.0
    p1x = clamp(float(p1[0]), 0.0, 1.0)
    p1y = clamp(float(p1[1]), 0.0, 1.0)
    p2x = clamp(float(p2[0]), 0.0, 1.0)
    p2y = clamp(float(p2[1]), 0.0, 1.0)

    lo = 0.0
    hi = 1.0
    mid = 0.5
    for _ in range(28):
        mid = 0.5 * (lo + hi)
        bx = _cubic_bezier_1d(mid, p1x, p2x)
        if bx < target:
            lo = mid
        else:
            hi = mid
    return clamp(_cubic_bezier_1d(mid, p1y, p2y), 0.0, 1.0)


def newton_divided_differences(xs: Sequence[float], ys: Sequence[float]) -> list[float]:
    """Compute Newton divided-difference coefficients [y_0], [y_0, y_1], ..., [y_0..y_k]."""
    n = len(xs)
    if n == 0 or n != len(ys):
        raise ValueError("xs and ys must be non-empty sequences of equal length")
    coeffs = [float(y) for y in ys]
    for order in range(1, n):
        for i in range(n - 1, order - 1, -1):
            denom = float(xs[i]) - float(xs[i - order])
            if denom == 0.0:
                raise ValueError("xs must contain distinct strictly increasing nodes")
            coeffs[i] = (coeffs[i] - coeffs[i - 1]) / denom
    return coeffs


def eval_newton_polynomial(
    x: float,
    xs: Sequence[float],
    coeffs: Sequence[float],
) -> float:
    """Evaluate Newton polynomial N(x) = sum a_j prod_{i<j}(x - x_i) via Horner form."""
    n = len(coeffs)
    if n == 0 or len(xs) < n:
        raise ValueError("xs length must be >= coeffs length and non-empty")
    acc = float(coeffs[n - 1])
    xv = float(x)
    for i in range(n - 2, -1, -1):
        acc = acc * (xv - float(xs[i])) + float(coeffs[i])
    return acc


def _eval_normalized_magnitude(a: float, cfg: CurveConfig, speed_uu: float | None = None) -> float:
    """Map normalized magnitude a in [0, 1] through the configured curve family."""
    ac = clamp(a, 0.0, 1.0)
    if ac <= 0.0:
        return 0.0
    if ac >= 1.0:
        return 1.0

    if cfg.family == "power":
        return clamp(math.pow(ac, cfg.exponent), 0.0, 1.0)

    if cfg.family == "s_curve":
        base = math.pow(ac, cfg.exponent)
        smooth = base * base * (3.0 - 2.0 * base)
        return clamp((1.0 - cfg.s_blend) * base + cfg.s_blend * smooth, 0.0, 1.0)

    if cfg.family == "dual_zone":
        kx = cfg.dual_knee_x
        ky = cfg.dual_knee_y
        if ac <= kx:
            return clamp(ky * math.pow(ac / kx, cfg.dual_inner_exp), 0.0, 1.0)
        span = (ac - kx) / (1.0 - kx)
        return clamp(ky + (1.0 - ky) * math.pow(span, cfg.dual_outer_exp), 0.0, 1.0)

    if cfg.family == "newton_poly":
        xs = [pt[0] for pt in cfg.newton_knots]
        ys = [pt[1] for pt in cfg.newton_knots]
        coeffs = newton_divided_differences(xs, ys)
        return clamp(eval_newton_polynomial(ac, xs, coeffs), 0.0, 1.0)

    if cfg.family == "exponential":
        return eval_exponential(ac, cfg.exp_k)

    if cfg.family == "speed_exp":
        v = cfg.reference_speed_uu if speed_uu is None else float(speed_uu)
        return eval_speed_exp(ac, v, cfg.exp_k, cfg.speed_coupling)

    # cubic_bezier
    return eval_bezier_y_for_x(ac, cfg.bezier_p1, cfg.bezier_p2)


def evaluate_curve_1d(raw_x: float, cfg: CurveConfig, speed_uu: float | None = None) -> float:
    """Evaluate deadzone + odd-symmetric curve + sensitivity + [-1, 1] clamp."""
    dz = apply_deadzone_1d(raw_x, cfg.deadzone)
    if dz == 0.0:
        return 0.0
    mag = _eval_normalized_magnitude(abs(dz), cfg, speed_uu=speed_uu)
    return clamp(math.copysign(mag * cfg.sensitivity, dz), -1.0, 1.0)


def evaluate_stick_2d(
    raw_x: float,
    raw_y: float,
    cfg: CurveConfig,
    speed_uu: float | None = None,
) -> tuple[float, float]:
    """Evaluate 2D deadzone and per-axis odd-symmetric curve preserving symmetry."""
    dx, dy = apply_deadzone_2d(raw_x, raw_y, cfg.deadzone, cfg.deadzone_shape)
    cx = (
        0.0
        if dx == 0.0
        else clamp(
            math.copysign(_eval_normalized_magnitude(abs(dx), cfg, speed_uu=speed_uu) * cfg.sensitivity, dx),
            -1.0,
            1.0,
        )
    )
    cy = (
        0.0
        if dy == 0.0
        else clamp(
            math.copysign(_eval_normalized_magnitude(abs(dy), cfg, speed_uu=speed_uu) * cfg.sensitivity, dy),
            -1.0,
            1.0,
        )
    )
    return (cx, cy)


def steering_curvature(speed_uu: float) -> float:
    """Piecewise-linear Rocket League grounded steering curvature kappa(v) in 1/uu."""
    v = clamp(float(speed_uu), 0.0, 2300.0)
    for i in range(len(RL_CURVATURE_KNOTS) - 1):
        v0, k0 = RL_CURVATURE_KNOTS[i]
        v1, k1 = RL_CURVATURE_KNOTS[i + 1]
        if v <= v1:
            t = (v - v0) / (v1 - v0)
            return k0 + t * (k1 - k0)
    return RL_CURVATURE_KNOTS[-1][1]


def turning_radius_uu(speed_uu: float) -> float:
    """Minimum grounded turning radius R(v) = 1 / kappa(v) in Unreal Units."""
    return 1.0 / steering_curvature(speed_uu)


def supersonic_ratio(speed_uu: float) -> float:
    """Normalized supersonic band progress across 2200..2300 uu/s."""
    return clamp((float(speed_uu) - 2200.0) / 100.0, 0.0, 1.0)


def torque_leakage_pct(steer: float, pitch: float, roll: float) -> float:
    """Percentage of control magnitude leaking into air roll."""
    planar = math.hypot(float(steer), float(pitch))
    abs_roll = abs(float(roll))
    denom = planar + abs_roll
    if denom <= 0.0:
        return 0.0
    return (abs_roll / denom) * 100.0


def speedflip_cone_status(steer: float, pitch: float, dodge_deadzone: float) -> dict:
    """Evaluate whether a stick vector sits inside the 30-42 deg Speedflip flip cone."""
    s = float(steer)
    p = float(pitch)
    mag = math.hypot(s, p)
    angle_deg = abs(math.degrees(math.atan2(s, p))) if mag > 1e-9 else 0.0
    in_cone = (mag >= float(dodge_deadzone)) and (30.0 <= angle_deg <= 42.0)
    return {
        "angle_deg": angle_deg,
        "magnitude": mag,
        "in_cone": in_cone,
    }

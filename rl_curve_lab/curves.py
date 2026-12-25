"""Odd-symmetric response curves, 2D deadzones, and Rocket League kinematics."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Literal, Sequence

_copysign = math.copysign
_expm1 = math.expm1
_hypot = math.hypot
_atan2 = math.atan2
_degrees = math.degrees
_pow = math.pow
_RAD_TO_DEG = 180.0 / math.pi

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

_S0 = (0.00398 - 0.00690) / 500.0
_S1 = (0.00235 - 0.00398) / 500.0
_S2 = (0.001375 - 0.00235) / 500.0
_S3 = (0.00110 - 0.001375) / 250.0
_S4 = (0.00088 - 0.00110) / 550.0


def clamp(v: float, lo: float, hi: float) -> float:
    """Clamp float value v into the inclusive interval [lo, hi]."""
    if v < lo:
        return lo
    if v > hi:
        return hi
    return float(v)


@dataclass(slots=True)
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

    # Internal precomputed hot-path caches (excluded from to_dict() / LUT checksums)
    _inv_one_minus_dz: float = field(init=False, repr=False, compare=False)
    _newton_xs: tuple[float, ...] = field(init=False, repr=False, compare=False)
    _newton_coeffs: tuple[float, ...] = field(init=False, repr=False, compare=False)
    _exp_inv_denom: float = field(init=False, repr=False, compare=False)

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

        self._inv_one_minus_dz = 1.0 / (1.0 - self.deadzone)
        nxs = tuple(pt[0] for pt in self.newton_knots)
        nys = [pt[1] for pt in self.newton_knots]
        self._newton_xs = nxs
        self._newton_coeffs = tuple(newton_divided_differences(nxs, nys))
        self._exp_inv_denom = 0.0 if abs(self.exp_k) < 1e-6 else (1.0 / _expm1(self.exp_k))

    def to_dict(self) -> dict:
        return {
            "family": self.family,
            "deadzone": self.deadzone,
            "dodge_deadzone": self.dodge_deadzone,
            "deadzone_shape": self.deadzone_shape,
            "exponent": self.exponent,
            "s_blend": self.s_blend,
            "dual_knee_x": self.dual_knee_x,
            "dual_knee_y": self.dual_knee_y,
            "dual_inner_exp": self.dual_inner_exp,
            "dual_outer_exp": self.dual_outer_exp,
            "bezier_p1": [self.bezier_p1[0], self.bezier_p1[1]],
            "bezier_p2": [self.bezier_p2[0], self.bezier_p2[1]],
            "newton_knots": [[pt[0], pt[1]] for pt in self.newton_knots],
            "exp_k": self.exp_k,
            "speed_coupling": self.speed_coupling,
            "reference_speed_uu": self.reference_speed_uu,
            "sensitivity": self.sensitivity,
        }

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
    xc = -1.0 if x < -1.0 else (1.0 if x > 1.0 else float(x))
    d = 0.0 if deadzone < 0.0 else (0.9 if deadzone > 0.9 else float(deadzone))
    ax = -xc if xc < 0.0 else xc
    if ax <= d:
        return 0.0
    mag = (ax - d) / (1.0 - d)
    return -mag if xc < 0.0 else mag


def apply_deadzone_2d(
    x: float,
    y: float,
    deadzone: float,
    shape: str = "cross",
) -> tuple[float, float]:
    """Apply 2D axial ('cross', Rocket League default) or radial ('circle') deadzone."""
    xc = -1.0 if x < -1.0 else (1.0 if x > 1.0 else float(x))
    yc = -1.0 if y < -1.0 else (1.0 if y > 1.0 else float(y))
    d = 0.0 if deadzone < 0.0 else (0.9 if deadzone > 0.9 else float(deadzone))
    if shape == "circle":
        mag = _hypot(xc, yc)
        if mag <= d:
            return (0.0, 0.0)
        scaled = (mag - d) / (1.0 - d)
        if scaled > 1.0:
            scaled = 1.0
        factor = scaled / mag
        ox = xc * factor
        oy = yc * factor
        if ox < -1.0:
            ox = -1.0
        elif ox > 1.0:
            ox = 1.0
        if oy < -1.0:
            oy = -1.0
        elif oy > 1.0:
            oy = 1.0
        return (ox, oy)
    inv = 1.0 / (1.0 - d)
    ax = -xc if xc < 0.0 else xc
    if ax <= d:
        ox = 0.0
    else:
        ox = 1.0 if ax >= 1.0 else (ax - d) * inv
        if xc < 0.0:
            ox = -ox
    ay = -yc if yc < 0.0 else yc
    if ay <= d:
        oy = 0.0
    else:
        oy = 1.0 if ay >= 1.0 else (ay - d) * inv
        if yc < 0.0:
            oy = -oy
    return (ox, oy)


def eval_exponential(a: float, k: float) -> float:
    """Normalized exponential response curve (exp(k*a) - 1) / (exp(k) - 1) with smooth k -> 0 limit."""
    if a <= 0.0:
        return 0.0
    if a >= 1.0:
        return 1.0
    ac = float(a)
    kf = -8.0 if k < -8.0 else (8.0 if k > 8.0 else float(k))
    if -1e-6 < kf < 1e-6:
        val = ac * (1.0 + 0.5 * kf * (ac - 1.0))
    else:
        val = _expm1(kf * ac) / _expm1(kf)
    if val < 0.0:
        return 0.0
    if val > 1.0:
        return 1.0
    return val


def effective_speed_exp_k(
    speed_uu: float,
    k_base: float,
    k_speed: float,
    max_speed_uu: float = 2300.0,
) -> float:
    """Compute effective exponential curvature k_eff(v) = clamp(k_base + k_speed * (v / v_max), -8, 8)."""
    inv_vmax = (1.0 / max_speed_uu) if max_speed_uu > 0.0 else (1.0 / 2300.0)
    ratio = speed_uu * inv_vmax
    if ratio < 0.0:
        ratio = 0.0
    elif ratio > 1.0:
        ratio = 1.0
    ke = k_base + k_speed * ratio
    if ke < -8.0:
        return -8.0
    if ke > 8.0:
        return 8.0
    return ke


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
    if a <= 0.0:
        return 0.0
    if a >= 1.0:
        return 1.0
    target = float(a)
    p1x = 0.0 if p1[0] < 0.0 else (1.0 if p1[0] > 1.0 else float(p1[0]))
    p1y = 0.0 if p1[1] < 0.0 else (1.0 if p1[1] > 1.0 else float(p1[1]))
    p2x = 0.0 if p2[0] < 0.0 else (1.0 if p2[0] > 1.0 else float(p2[0]))
    p2y = 0.0 if p2[1] < 0.0 else (1.0 if p2[1] > 1.0 else float(p2[1]))

    lo = 0.0
    hi = 1.0
    mid = 0.5
    for _ in range(28):
        mid = 0.5 * (lo + hi)
        u = 1.0 - mid
        bx = 3.0 * u * u * mid * p1x + 3.0 * u * mid * mid * p2x + mid * mid * mid
        if bx < target:
            lo = mid
        else:
            hi = mid
    u = 1.0 - mid
    by = 3.0 * u * u * mid * p1y + 3.0 * u * mid * mid * p2y + mid * mid * mid
    if by < 0.0:
        return 0.0
    if by > 1.0:
        return 1.0
    return by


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
    acc = coeffs[n - 1]
    for i in range(n - 2, -1, -1):
        acc = acc * (x - xs[i]) + coeffs[i]
    return acc


def _eval_normalized_magnitude(a: float, cfg: CurveConfig, speed_uu: float | None = None) -> float:
    """Map normalized magnitude a in [0, 1] through the configured curve family."""
    if a <= 0.0:
        return 0.0
    if a >= 1.0:
        return 1.0

    fam = cfg.family
    if fam == "speed_exp":
        v = cfg.reference_speed_uu if speed_uu is None else speed_uu
        ratio = v * (1.0 / 2300.0)
        if ratio < 0.0:
            ratio = 0.0
        elif ratio > 1.0:
            ratio = 1.0
        ke = cfg.exp_k + cfg.speed_coupling * ratio
        if ke < -8.0:
            ke = -8.0
        elif ke > 8.0:
            ke = 8.0
        if -1e-6 < ke < 1e-6:
            val = a * (1.0 + 0.5 * ke * (a - 1.0))
        else:
            val = _expm1(ke * a) / _expm1(ke)
        return 0.0 if val < 0.0 else (1.0 if val > 1.0 else val)

    if fam == "exponential":
        ke = cfg.exp_k
        inv_d = cfg._exp_inv_denom
        if inv_d == 0.0:
            val = a * (1.0 + 0.5 * ke * (a - 1.0))
        else:
            val = _expm1(ke * a) * inv_d
        return 0.0 if val < 0.0 else (1.0 if val > 1.0 else val)

    if fam == "power":
        val = _pow(a, cfg.exponent)
        return 0.0 if val < 0.0 else (1.0 if val > 1.0 else val)

    if fam == "s_curve":
        base = _pow(a, cfg.exponent)
        smooth = base * base * (3.0 - 2.0 * base)
        val = (1.0 - cfg.s_blend) * base + cfg.s_blend * smooth
        return 0.0 if val < 0.0 else (1.0 if val > 1.0 else val)

    if fam == "dual_zone":
        kx = cfg.dual_knee_x
        ky = cfg.dual_knee_y
        if a <= kx:
            val = ky * _pow(a / kx, cfg.dual_inner_exp)
        else:
            val = ky + (1.0 - ky) * _pow((a - kx) / (1.0 - kx), cfg.dual_outer_exp)
        return 0.0 if val < 0.0 else (1.0 if val > 1.0 else val)

    if fam == "newton_poly":
        val = eval_newton_polynomial(a, cfg._newton_xs, cfg._newton_coeffs)
        return 0.0 if val < 0.0 else (1.0 if val > 1.0 else val)

    # cubic_bezier
    return eval_bezier_y_for_x(a, cfg.bezier_p1, cfg.bezier_p2)


def evaluate_curve_1d(raw_x: float, cfg: CurveConfig, speed_uu: float | None = None) -> float:
    """Evaluate deadzone + odd-symmetric curve + sensitivity + [-1, 1] clamp."""
    xc = -1.0 if raw_x < -1.0 else (1.0 if raw_x > 1.0 else float(raw_x))
    d = cfg.deadzone
    ax = -xc if xc < 0.0 else xc
    if ax <= d:
        return 0.0
    a = 1.0 if ax >= 1.0 else (ax - d) * cfg._inv_one_minus_dz
    mag = _eval_normalized_magnitude(a, cfg, speed_uu=speed_uu) * cfg.sensitivity
    if mag > 1.0:
        mag = 1.0
    return -mag if xc < 0.0 else mag


def evaluate_stick_2d(
    raw_x: float,
    raw_y: float,
    cfg: CurveConfig,
    speed_uu: float | None = None,
) -> tuple[float, float]:
    """Evaluate 2D deadzone and per-axis odd-symmetric curve preserving symmetry."""
    dx, dy = apply_deadzone_2d(raw_x, raw_y, cfg.deadzone, cfg.deadzone_shape)
    sens = cfg.sensitivity
    if dx == 0.0:
        cx = 0.0
    else:
        adx = -dx if dx < 0.0 else dx
        mx = _eval_normalized_magnitude(adx, cfg, speed_uu=speed_uu) * sens
        if mx > 1.0:
            mx = 1.0
        cx = -mx if dx < 0.0 else mx
    if dy == 0.0:
        cy = 0.0
    else:
        ady = -dy if dy < 0.0 else dy
        my = _eval_normalized_magnitude(ady, cfg, speed_uu=speed_uu) * sens
        if my > 1.0:
            my = 1.0
        cy = -my if dy < 0.0 else my
    return (cx, cy)


def evaluate_axes_3d(
    raw_steer: float,
    raw_pitch: float,
    raw_roll: float,
    cfg: CurveConfig,
    speed_uu: float | None = None,
) -> tuple[float, float, float, float]:
    """Evaluate (steer, pitch, roll) together sharing deadzone, eff_k, and 1/expm1(eff_k).

    Returns (curved_steer, curved_pitch, curved_roll, effective_exp_k).
    """
    d = cfg.deadzone
    inv_d = cfg._inv_one_minus_dz
    sens = cfg.sensitivity

    sx = -1.0 if raw_steer < -1.0 else (1.0 if raw_steer > 1.0 else raw_steer)
    sy = -1.0 if raw_pitch < -1.0 else (1.0 if raw_pitch > 1.0 else raw_pitch)
    sr = -1.0 if raw_roll < -1.0 else (1.0 if raw_roll > 1.0 else raw_roll)

    if cfg.deadzone_shape == "circle":
        mag = _hypot(sx, sy)
        if mag <= d:
            dx = 0.0
            dy = 0.0
        else:
            scaled = (mag - d) * inv_d
            if scaled > 1.0:
                scaled = 1.0
            factor = scaled / mag
            dx = sx * factor
            dy = sy * factor
            if dx < -1.0:
                dx = -1.0
            elif dx > 1.0:
                dx = 1.0
            if dy < -1.0:
                dy = -1.0
            elif dy > 1.0:
                dy = 1.0
    else:
        ax = -sx if sx < 0.0 else sx
        if ax <= d:
            dx = 0.0
        else:
            dx = 1.0 if ax >= 1.0 else (ax - d) * inv_d
            if sx < 0.0:
                dx = -dx
        ay = -sy if sy < 0.0 else sy
        if ay <= d:
            dy = 0.0
        else:
            dy = 1.0 if ay >= 1.0 else (ay - d) * inv_d
            if sy < 0.0:
                dy = -dy

    ar = -sr if sr < 0.0 else sr
    if ar <= d:
        dr = 0.0
    else:
        dr = 1.0 if ar >= 1.0 else (ar - d) * inv_d
        if sr < 0.0:
            dr = -dr

    fam = cfg.family
    if fam == "speed_exp" or fam == "exponential":
        if fam == "speed_exp":
            v = cfg.reference_speed_uu if speed_uu is None else speed_uu
            ratio = v * (1.0 / 2300.0)
            if ratio < 0.0:
                ratio = 0.0
            elif ratio > 1.0:
                ratio = 1.0
            ke = cfg.exp_k + cfg.speed_coupling * ratio
            if ke < -8.0:
                ke = -8.0
            elif ke > 8.0:
                ke = 8.0
            inv_denom = 0.0 if (-1e-6 < ke < 1e-6) else (1.0 / _expm1(ke))
        else:
            ke = cfg.exp_k
            inv_denom = cfg._exp_inv_denom

        if dx == 0.0:
            cx = 0.0
        else:
            adx = -dx if dx < 0.0 else dx
            if adx >= 1.0:
                mx = 1.0
            elif inv_denom == 0.0:
                mx = adx * (1.0 + 0.5 * ke * (adx - 1.0))
            else:
                mx = _expm1(ke * adx) * inv_denom
            if mx < 0.0:
                mx = 0.0
            elif mx > 1.0:
                mx = 1.0
            mx *= sens
            if mx > 1.0:
                mx = 1.0
            cx = -mx if dx < 0.0 else mx

        if dy == 0.0:
            cy = 0.0
        else:
            ady = -dy if dy < 0.0 else dy
            if ady >= 1.0:
                my = 1.0
            elif inv_denom == 0.0:
                my = ady * (1.0 + 0.5 * ke * (ady - 1.0))
            else:
                my = _expm1(ke * ady) * inv_denom
            if my < 0.0:
                my = 0.0
            elif my > 1.0:
                my = 1.0
            my *= sens
            if my > 1.0:
                my = 1.0
            cy = -my if dy < 0.0 else my

        if dr == 0.0:
            cr = 0.0
        else:
            adr = -dr if dr < 0.0 else dr
            if adr >= 1.0:
                mr = 1.0
            elif inv_denom == 0.0:
                mr = adr * (1.0 + 0.5 * ke * (adr - 1.0))
            else:
                mr = _expm1(ke * adr) * inv_denom
            if mr < 0.0:
                mr = 0.0
            elif mr > 1.0:
                mr = 1.0
            mr *= sens
            if mr > 1.0:
                mr = 1.0
            cr = -mr if dr < 0.0 else mr

        return (cx, cy, cr, ke)

    if dx == 0.0:
        cx = 0.0
    else:
        adx = -dx if dx < 0.0 else dx
        mx = _eval_normalized_magnitude(adx, cfg, speed_uu=speed_uu) * sens
        if mx > 1.0:
            mx = 1.0
        cx = -mx if dx < 0.0 else mx

    if dy == 0.0:
        cy = 0.0
    else:
        ady = -dy if dy < 0.0 else dy
        my = _eval_normalized_magnitude(ady, cfg, speed_uu=speed_uu) * sens
        if my > 1.0:
            my = 1.0
        cy = -my if dy < 0.0 else my

    if dr == 0.0:
        cr = 0.0
    else:
        adr = -dr if dr < 0.0 else dr
        mr = _eval_normalized_magnitude(adr, cfg, speed_uu=speed_uu) * sens
        if mr > 1.0:
            mr = 1.0
        cr = -mr if dr < 0.0 else mr

    return (cx, cy, cr, 0.0)


def steering_curvature(speed_uu: float) -> float:
    """Piecewise-linear Rocket League grounded steering curvature kappa(v) in 1/uu."""
    if speed_uu <= 0.0:
        return 0.00690
    if speed_uu <= 500.0:
        return 0.00690 + speed_uu * _S0
    if speed_uu <= 1000.0:
        return 0.00398 + (speed_uu - 500.0) * _S1
    if speed_uu <= 1500.0:
        return 0.00235 + (speed_uu - 1000.0) * _S2
    if speed_uu <= 1750.0:
        return 0.001375 + (speed_uu - 1500.0) * _S3
    if speed_uu <= 2300.0:
        return 0.00110 + (speed_uu - 1750.0) * _S4
    return 0.00088


def turning_radius_uu(speed_uu: float) -> float:
    """Minimum grounded turning radius R(v) = 1 / kappa(v) in Unreal Units."""
    return 1.0 / steering_curvature(speed_uu)


def supersonic_ratio(speed_uu: float) -> float:
    """Normalized supersonic band progress across 2200..2300 uu/s."""
    r = (speed_uu - 2200.0) * 0.01
    if r <= 0.0:
        return 0.0
    if r >= 1.0:
        return 1.0
    return r


def torque_leakage_pct(steer: float, pitch: float, roll: float) -> float:
    """Percentage of control magnitude leaking into air roll."""
    planar = _hypot(steer, pitch)
    abs_roll = -roll if roll < 0.0 else roll
    denom = planar + abs_roll
    if denom <= 0.0:
        return 0.0
    return (abs_roll / denom) * 100.0


def speedflip_cone_values(steer: float, pitch: float, dodge_deadzone: float) -> tuple[float, float, bool]:
    """Allocation-free Speedflip cone evaluation returning (angle_deg, magnitude, in_cone)."""
    mag = _hypot(steer, pitch)
    if mag > 1e-9:
        ang = _atan2(steer, pitch) * _RAD_TO_DEG
        angle_deg = -ang if ang < 0.0 else ang
    else:
        angle_deg = 0.0
    in_cone = (mag >= dodge_deadzone) and (30.0 <= angle_deg <= 42.0)
    return (angle_deg, mag, in_cone)


def speedflip_cone_status(steer: float, pitch: float, dodge_deadzone: float) -> dict:
    """Evaluate whether a stick vector sits inside the 30-42 deg Speedflip flip cone."""
    angle_deg, mag, in_cone = speedflip_cone_values(float(steer), float(pitch), float(dodge_deadzone))
    return {
        "angle_deg": angle_deg,
        "magnitude": mag,
        "in_cone": in_cone,
    }

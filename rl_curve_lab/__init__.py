"""Rocket League Response-Curve & Delta-Time (dt) Lab (passive, zero-Admin)."""

from .curves import (
    RL_CURVATURE_KNOTS,
    CurveConfig,
    apply_deadzone_1d,
    apply_deadzone_2d,
    clamp,
    eval_bezier_y_for_x,
    evaluate_curve_1d,
    evaluate_stick_2d,
    speedflip_cone_status,
    steering_curvature,
    supersonic_ratio,
    torque_leakage_pct,
    turning_radius_uu,
)
from .lut_compiler import LUT_SIZE, CompiledLUT, compile_lut, export_lut_bundle, sample_lut

__version__ = "1.0.0"

__all__ = [
    "LUT_SIZE",
    "RL_CURVATURE_KNOTS",
    "CompiledLUT",
    "CurveConfig",
    "apply_deadzone_1d",
    "apply_deadzone_2d",
    "clamp",
    "compile_lut",
    "eval_bezier_y_for_x",
    "evaluate_curve_1d",
    "evaluate_stick_2d",
    "export_lut_bundle",
    "sample_lut",
    "speedflip_cone_status",
    "steering_curvature",
    "supersonic_ratio",
    "torque_leakage_pct",
    "turning_radius_uu",
]

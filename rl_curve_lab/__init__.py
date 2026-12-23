"""Rocket League Response-Curve & Delta-Time (dt) Lab (passive, zero-Admin)."""

from .curves import (
    RL_CURVATURE_KNOTS,
    CurveConfig,
    apply_deadzone_1d,
    apply_deadzone_2d,
    clamp,
    eval_bezier_y_for_x,
    eval_newton_polynomial,
    evaluate_curve_1d,
    evaluate_stick_2d,
    newton_divided_differences,
    speedflip_cone_status,
    steering_curvature,
    supersonic_ratio,
    torque_leakage_pct,
    turning_radius_uu,
)
from .lut_compiler import LUT_SIZE, CompiledLUT, compile_lut, export_lut_bundle, sample_lut
from .newton_euler import (
    NewtonEulerParams,
    NewtonEulerSolver,
    NewtonEulerState,
    aerodynamic_drag_force,
    aerodynamic_drag_power,
    terminal_velocity,
)
from .telemetry_bridge import TelemetryBridge

__version__ = "1.2.0"

__all__ = [
    "LUT_SIZE",
    "RL_CURVATURE_KNOTS",
    "CompiledLUT",
    "CurveConfig",
    "NewtonEulerParams",
    "NewtonEulerSolver",
    "NewtonEulerState",
    "TelemetryBridge",
    "aerodynamic_drag_force",
    "aerodynamic_drag_power",
    "apply_deadzone_1d",
    "apply_deadzone_2d",
    "clamp",
    "compile_lut",
    "eval_bezier_y_for_x",
    "eval_newton_polynomial",
    "evaluate_curve_1d",
    "evaluate_stick_2d",
    "export_lut_bundle",
    "newton_divided_differences",
    "sample_lut",
    "speedflip_cone_status",
    "steering_curvature",
    "supersonic_ratio",
    "terminal_velocity",
    "torque_leakage_pct",
    "turning_radius_uu",
]

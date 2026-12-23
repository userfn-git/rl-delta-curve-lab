"""Zero-dependency ANSI terminal live dashboard for RL Delta-Curve Lab."""

from __future__ import annotations

import ctypes
import sys

from .curves import clamp


def enable_windows_ansi() -> bool:
    """Enable VT100/ANSI escape processing on Windows consoles (no-op elsewhere)."""
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        std_output_handle = -11
        enable_vt_processing = 0x0004
        handle = kernel32.GetStdHandle(std_output_handle)
        if handle in (0, -1):
            return False
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | enable_vt_processing))
    except Exception:
        return False



def _bar(value: float, width: int = 21) -> str:
    """Render a centered bipolar meter bar for values in [-1.0, +1.0]."""
    v = clamp(float(value), -1.0, 1.0)
    mid = width // 2
    pos = int(round(mid + v * mid))
    chars = ["-"] * width
    chars[mid] = "|"
    if pos > mid:
        for i in range(mid + 1, min(width, pos + 1)):
            chars[i] = "="
    elif pos < mid:
        for i in range(max(0, pos), mid):
            chars[i] = "="
    chars[max(0, min(width - 1, pos))] = "#"
    return "[" + "".join(chars) + "]"


def _ascii_curve_plot(
    curve_points: list[tuple[float, float]],
    op_x: float = 0.0,
    op_y: float = 0.0,
    width: int = 21,
    height: int = 9,
) -> list[str]:
    """Render a compact ASCII 2D response curve grid with live operating point."""
    grid = [[" " for _ in range(width)] for _ in range(height)]
    cx = width // 2
    cy = height // 2
    for x in range(width):
        grid[cy][x] = "-"
    for y in range(height):
        grid[y][cx] = "|"
    grid[cy][cx] = "+"

    for x, y in curve_points:
        col = int(round(((clamp(x, -1.0, 1.0) + 1.0) * 0.5) * (width - 1)))
        row = int(round(((1.0 - clamp(y, -1.0, 1.0)) * 0.5) * (height - 1)))
        grid[row][col] = "."

    op_col = int(round(((clamp(op_x, -1.0, 1.0) + 1.0) * 0.5) * (width - 1)))
    op_row = int(round(((1.0 - clamp(op_y, -1.0, 1.0)) * 0.5) * (height - 1)))
    grid[op_row][op_col] = "@"

    return ["|" + "".join(r) + "|" for r in grid]


def render_dashboard_frame(state: dict, curve_points: list[tuple[float, float]]) -> str:
    """Build a crisp single-frame ANSI dashboard string."""
    cfg = state.get("config", {})
    stats = state.get("stats", {})
    last = stats.get("last") or {}
    lut = state.get("lut", {})
    log_status = state.get("log_watcher", {})
    web_url = state.get("web_url") or "disabled"

    raw_s = float(last.get("raw_steer", 0.0))
    raw_p = float(last.get("raw_pitch", 0.0))
    sm_s = float(last.get("smooth_steer", 0.0))
    sm_p = float(last.get("smooth_pitch", 0.0))
    sm_r = float(last.get("smooth_roll", 0.0))

    dt_ms = float(last.get("dt_ms", 0.0))
    eff_hz = float(stats.get("effective_hz", 0.0))
    target_hz = int(state.get("target_hz", 240))
    jitter_us = float(stats.get("jitter_us", 0.0))
    p99_ms = float(stats.get("dt_p99_ms", 0.0))
    d1 = float(last.get("d_steer_dt", 0.0))
    d2 = float(last.get("d2_steer_dt2", 0.0))

    speed = float(last.get("speed_uu", 0.0))
    sup_pct = float(last.get("supersonic_ratio", 0.0)) * 100.0
    bleed = bool(last.get("friction_bleed", False))
    radius = float(last.get("turn_radius_uu", 0.0))
    leak = float(last.get("torque_leakage_pct", 0.0))
    angle = float(last.get("speedflip_angle_deg", 0.0))
    in_cone = bool(last.get("speedflip_in_cone", False))

    plot_lines = _ascii_curve_plot(curve_points, op_x=raw_s, op_y=sm_s, width=21, height=9)
    right_lines = [
        f"Raw Steer {raw_s:+6.3f} {_bar(raw_s, 17)}",
        f"Out Steer {sm_s:+6.3f} {_bar(sm_s, 17)}",
        f"Out Pitch {sm_p:+6.3f} {_bar(sm_p, 17)}",
        f"Out Roll  {sm_r:+6.3f} {_bar(sm_r, 17)}",
        "-" * 35,
        f"dt: {dt_ms:6.3f} ms | p99: {p99_ms:6.3f} ms",
        f"Jitter: {jitter_us:7.1f} us | Tick #{stats.get('tick_count', 0)}",
        f"d(steer)/dt : {d1:+9.2f} 1/s",
        f"d2(steer)/dt2: {d2:+8.1f} 1/s2",
    ]

    mode_str = f"{state.get('mode', 'auto')} ({last.get('source_name', 'init')})"
    map_str = f"{log_status.get('map_name', 'Unknown')} [{log_status.get('match_state', 'WAITING')}]"
    bleed_txt = "\x1b[31mBLEED\x1b[0m" if bleed else "\x1b[32mCLEAN\x1b[0m"
    cone_txt = "\x1b[32mIN CONE\x1b[0m" if in_cone else "OUTSIDE"

    lines = [
        "\x1b[2J\x1b[H"
        "\x1b[1;36m=== RL Delta-Curve Lab (Passive / Zero-Admin) ===\x1b[0m",
        f"Mode: {mode_str}  |  Map: {map_str}",
        f"Hz: {eff_hz:6.1f}/{target_hz}  |  Curve: {cfg.get('family', 'power')} (exp={cfg.get('exponent', 1.35):.2f}, dz={cfg.get('deadzone', 0.05):.2f}, tau={state.get('tau_ms', 12.0):.1f}ms)",
        f"Web Scope: {web_url}  |  LUT SHA-256: {lut.get('checksum_short', 'n/a')} (err={lut.get('max_abs_error', 0.0):.2e})",
        "-" * 64,
        "  Response Curve f(x) (@=op)      Axes & Delta-Time Derivatives",
    ]
    for i in range(len(plot_lines)):
        lines.append(f"  {plot_lines[i]}     {right_lines[i]}")
    lines.extend(
        [
            "-" * 64,
            f"Speed: {speed:6.1f} uu/s | Supersonic: {sup_pct:5.1f}% | Friction: {bleed_txt}",
            f"Turn Radius R(v): {radius:6.1f} uu | Torque Leakage: {leak:5.1f}%",
            f"Speedflip (30-42 deg): {angle:5.1f} deg [{cone_txt}] | PitchRaw: {raw_p:+.3f}",
            "Press Ctrl+C to flush logs & exit cleanly.",
        ]
    )
    return "\n".join(lines)

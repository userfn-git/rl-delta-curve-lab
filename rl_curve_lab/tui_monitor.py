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
    ta_status = state.get("tainput", {})
    rep_status = state.get("replays", {})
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
    angle = float(last.get("speedflip_angle_deg", 0.0))
    in_cone = bool(last.get("speedflip_in_cone", False))
    eff_k = float(last.get("effective_exp_k", 0.0))
    boost_amt = float(last.get("rl_boost_amount", 100.0))
    boost_wasted = float(last.get("rl_boost_wasted", 0.0))
    omega_norm = float(last.get("rl_omega_norm", 0.0))
    pos_z = float(last.get("rl_pos_z", 0.0))
    flip_cancel = bool(last.get("rl_flip_cancel", False))
    dodge_active = bool(last.get("rl_dodge_active", False))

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

    mode_str = f"{state.get('mode', 'live')} ({last.get('source_name', 'init')})"
    map_str = f"{log_status.get('map_name', 'Unknown')} [{log_status.get('match_state', 'WAITING')}]"
    ta_txt = "\x1b[32mSYNCED\x1b[0m" if ta_status.get("exists") else "\x1b[33mWAIT\x1b[0m"
    rep_txt = f"mv={rep_status.get('moved_count', 0)}/ok={rep_status.get('parsed_count', 0)}"
    bleed_txt = "\x1b[31mBLEED\x1b[0m" if bleed else "\x1b[32mCLEAN\x1b[0m"
    cone_txt = "\x1b[32mIN CONE\x1b[0m" if in_cone else "OUTSIDE"
    air_tag = "FLIP-CANCEL" if flip_cancel else ("DODGE" if dodge_active else f"Z={pos_z:.0f}")

    lines = [
        "\x1b[2J\x1b[H"
        "\x1b[1;36m=== RL Delta-Curve Lab v2.2.0 (Passive / Zero-Admin) ===\x1b[0m",
        f"Mode: {mode_str}  |  Map: {map_str}  |  TAInput: {ta_txt}  |  Replays: {rep_txt}",
        f"Hz: {eff_hz:6.1f}/{target_hz}  |  Curve: {cfg.get('family', 'speed_exp')} (k_eff={eff_k:.2f}, dz={cfg.get('deadzone', 0.05):.2f}, tau={state.get('tau_ms', 0.0):.1f}ms)",
        f"Control: {web_url}  |  LUT SHA-256: {lut.get('checksum_short', 'n/a')} (err={lut.get('max_abs_error', 0.0):.2e})",
        "-" * 72,
        "  Response Curve f(x,v) (@=op)    Axes & Delta-Time Derivatives",
    ]
    for i in range(len(plot_lines)):
        lines.append(f"  {plot_lines[i]}     {right_lines[i]}")
    lines.extend(
        [
            "-" * 72,
            f"Speed: {speed:6.1f} uu/s | Supersonic: {sup_pct:5.1f}% | Friction: {bleed_txt} | Boost: {boost_amt:5.1f}% (w={boost_wasted:.1f})",
            f"RL Air ||omega||: {omega_norm:4.2f}/5.50 rad/s | State: {air_tag} | g=-650 uu/s2",
            f"Speedflip (30-42 deg): {angle:5.1f} deg [{cone_txt}] | PitchRaw: {raw_p:+.3f}",
            "Press Ctrl+C to flush logs & exit cleanly.",
        ]
    )
    return "\n".join(lines)

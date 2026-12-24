#!/usr/bin/env python3
"""Unified CLI launcher for RL Delta-Curve Lab v2.2.0 (DirectX GPU Cockpit, Mistake Console, LuaJIT Monitor, TAInput.ini sync & Replay pipeline)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

from rl_curve_lab.curves import VALID_CURVE_FAMILIES, VALID_DEADZONE_SHAPES, CurveConfig
from rl_curve_lab.lut_compiler import compile_lut, export_lut_bundle
from rl_curve_lab.sources import MANEUVER_PRESETS
from rl_curve_lab.supervisor import VALID_MODES, LabSupervisor
from rl_curve_lab.tainput_sync import load_pro_profile_json


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="RL Delta-Curve Lab v2.2.0: Telemetry Cockpit, Mistake Console, LuaJIT Monitor, RL physics & DirectX GPU HUD"
    )
    p.add_argument("--mode", choices=VALID_MODES, default="live")
    p.add_argument("--maneuver", choices=MANEUVER_PRESETS, default="speedflip")
    p.add_argument("--curve", choices=VALID_CURVE_FAMILIES, default="speed_exp")
    p.add_argument("--deadzone", type=float, default=0.05)
    p.add_argument("--dodge-deadzone", type=float, default=0.50)
    p.add_argument("--deadzone-shape", choices=VALID_DEADZONE_SHAPES, default="cross")
    p.add_argument("--exponent", type=float, default=1.35)
    p.add_argument("--exp-k", type=float, default=2.5, help="Exponential curvature k for exponential/speed_exp")
    p.add_argument("--speed-coupling", type=float, default=2.5, help="Speed coupling slope k(v) for speed_exp")
    p.add_argument("--sensitivity", type=float, default=1.0)
    p.add_argument("--hz", type=int, default=240, help="Target engine tick rate (10..1000)")
    p.add_argument("--tau-ms", type=float, default=0.0, help="dt-invariant smoothing time constant (ms)")
    p.add_argument("--use-lut", action="store_true", help="Evaluate static axes via 4096-LUT interpolation")
    p.add_argument("--port", type=int, default=8765, help="Localhost control-plane port (0 = ephemeral)")
    p.add_argument("--udp-port", type=int, default=9090, help="Passive localhost UDP telemetry bridge port (0 = disabled)")
    p.add_argument("--no-bridge", action="store_true", help="Disable passive UDP/JSON telemetry bridge")
    p.add_argument("--log-path", type=str, default=None, help="Custom path to Rocket League Launch.log")
    p.add_argument("--tainput-path", type=str, default=None, help="Custom read-only path to TAInput.ini")
    p.add_argument("--profile-json", type=str, default=None, help="Optional user-supplied pro-player JSON profile")
    p.add_argument("--demos-dir", type=str, default=None, help="Custom Rocket League TAGame/Demos folder")
    p.add_argument("--replay-action", choices=("move", "copy", "off"), default="move")
    p.add_argument("--ui", choices=("dx", "web", "both", "none"), default="web")
    p.add_argument("--hud-overlay", action="store_true", help="Start DirectX GPU HUD in compact overlay mode")
    p.add_argument("--root-dir", type=str, default=None, help="Output root dir for exports/, replays/, and logs/")
    p.add_argument("--no-tui", action="store_true", help="Disable ANSI terminal dashboard")
    p.add_argument("--no-web", action="store_true", help="Disable localhost HTTP/SSE control-plane server")
    p.add_argument("--open-browser", action="store_true", help="Open Web Scope URL in browser (web/both UI only)")
    p.add_argument("--headless-demo", action="store_true", help="Run non-interactive summary demo (explicit sim)")
    p.add_argument("--duration", type=float, default=None, help="Auto-stop after N seconds")
    p.add_argument("--export-lut-only", action="store_true", help="Compile & export 4096-LUT files then exit")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root_dir = Path(args.root_dir).resolve() if args.root_dir else Path(__file__).resolve().parent

    cfg = CurveConfig(
        family=args.curve,
        deadzone=args.deadzone,
        dodge_deadzone=args.dodge_deadzone,
        deadzone_shape=args.deadzone_shape,
        exponent=args.exponent,
        exp_k=args.exp_k,
        speed_coupling=args.speed_coupling,
        sensitivity=args.sensitivity,
    )
    tau_ms = args.tau_ms
    profile_name = ""
    if args.profile_json:
        loaded = load_pro_profile_json(args.profile_json)
        profile_name = loaded["player_name"]
        patch = dict(loaded["patch"])
        if "tau_ms" in patch:
            tau_ms = float(patch.pop("tau_ms"))
        if patch:
            cfg = cfg.with_updates(patch)

    if args.export_lut_only:
        compiled = compile_lut(cfg)
        files = export_lut_bundle(compiled, root_dir / "exports")
        print(
            json.dumps(
                {
                    "status": "exported",
                    "lut": compiled.metadata(),
                    "files": [str(f) for f in files],
                },
                indent=2,
            )
        )
        return 0

    enable_tui = False if (args.no_tui or args.headless_demo) else sys.stdout.isatty()
    want_dx = sys.platform == "win32" and args.ui in ("dx", "both") and not args.headless_demo
    enable_web = (not args.no_web) and (args.ui != "none" or not want_dx)
    if want_dx:
        enable_web = True  # DirectX HUD consumes local 127.0.0.1 SSE control plane
    open_browser = bool(args.open_browser) and args.ui in ("web", "both")
    duration_s = args.duration if args.duration is not None else (2.0 if args.headless_demo else None)
    mode = "sim" if args.headless_demo else args.mode

    dx_proc: subprocess.Popen | None = None

    def _spawn_dx(web_url: str) -> None:
        nonlocal dx_proc
        if not want_dx:
            return
        script = Path(__file__).resolve().parent / "windows_dx_hud" / "launch_dx_hud.ps1"
        if not script.is_file():
            return
        try:
            port_str = web_url.rsplit(":", 1)[-1].split("/", 1)[0]
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Port",
                port_str,
            ]
            if args.hud_overlay:
                cmd.append("-HudOverlay")
            dx_proc = subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parent))
            print(f"[DX] Launched native DirectX GPU Cockpit ({web_url})", flush=True)
        except Exception:
            dx_proc = None

    sup = LabSupervisor(
        root_dir=root_dir,
        mode=mode,
        maneuver=args.maneuver,
        curve_config=cfg,
        tau_ms=tau_ms,
        target_hz=args.hz,
        use_lut=args.use_lut,
        port=args.port,
        udp_port=args.udp_port,
        enable_bridge=not args.no_bridge,
        log_path=args.log_path,
        tainput_path=args.tainput_path,
        demos_dir=args.demos_dir,
        replay_action=args.replay_action,
        profile_name=profile_name,
        enable_tui=enable_tui,
        enable_web=enable_web,
        open_browser=open_browser,
        on_web_started=_spawn_dx,
        duration_s=duration_s,
    )

    try:
        summary = sup.run(port=args.port)
    finally:
        if dx_proc is not None and dx_proc.poll() is None:
            dx_proc.terminate()
            try:
                dx_proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                dx_proc.kill()

    if args.headless_demo or not enable_tui:
        stats = summary["stats"]
        lut = summary["lut"]
        print(
            json.dumps(
                {
                    "status": "ok",
                    "version": "2.2.0",
                    "mode": summary["mode"],
                    "isolated_prefix": summary["python_prefix"],
                    "runtime_s": summary["runtime_s"],
                    "target_hz": summary["target_hz"],
                    "effective_hz": round(stats["effective_hz"], 2),
                    "tick_count": stats["tick_count"],
                    "dt_avg_ms": round(stats["dt_avg_ms"], 4),
                    "dt_p99_ms": round(stats["dt_p99_ms"], 4),
                    "jitter_us": round(stats["jitter_us"], 2),
                    "lut_size": lut["size"],
                    "lut_sha256": lut["checksum_sha256"],
                    "lut_max_abs_error": lut["max_abs_error"],
                    "tainput_synced": summary["tainput"]["exists"],
                    "replays_parsed": summary["replays"]["parsed_count"],
                    "exports": summary["exports"],
                    "snippet_path": summary["snippet_path"],
                    "summary_path": summary["summary_path"],
                },
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

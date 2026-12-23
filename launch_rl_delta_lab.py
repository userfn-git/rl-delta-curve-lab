#!/usr/bin/env python3
"""Unified CLI launcher for RL Delta-Curve Lab (isolated, passive, zero-Admin)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from rl_curve_lab.curves import VALID_CURVE_FAMILIES, VALID_DEADZONE_SHAPES, CurveConfig
from rl_curve_lab.lut_compiler import compile_lut, export_lut_bundle
from rl_curve_lab.sources import MANEUVER_PRESETS
from rl_curve_lab.supervisor import LabSupervisor


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Rocket League Response-Curve & Delta-Time (dt) Lab + Passive Monitor"
    )
    p.add_argument("--mode", choices=("auto", "sim", "xinput"), default="auto")
    p.add_argument("--maneuver", choices=MANEUVER_PRESETS, default="speedflip")
    p.add_argument("--curve", choices=VALID_CURVE_FAMILIES, default="power")
    p.add_argument("--deadzone", type=float, default=0.05)
    p.add_argument("--dodge-deadzone", type=float, default=0.50)
    p.add_argument("--deadzone-shape", choices=VALID_DEADZONE_SHAPES, default="cross")
    p.add_argument("--exponent", type=float, default=1.35)
    p.add_argument("--sensitivity", type=float, default=1.0)
    p.add_argument("--hz", type=int, default=240, help="Target engine tick rate (10..1000)")
    p.add_argument("--tau-ms", type=float, default=12.0, help="dt-invariant smoothing time constant (ms)")
    p.add_argument("--use-lut", action="store_true", help="Evaluate axes via 4096-LUT interpolation")
    p.add_argument("--port", type=int, default=8765, help="Localhost Web Scope port (0 = ephemeral)")
    p.add_argument("--udp-port", type=int, default=9090, help="Passive localhost UDP telemetry bridge port (0 = disabled)")
    p.add_argument("--no-bridge", action="store_true", help="Disable passive UDP/JSON telemetry bridge")
    p.add_argument("--log-path", type=str, default=None, help="Custom path to Rocket League Launch.log")
    p.add_argument("--root-dir", type=str, default=None, help="Output root dir for exports/ and logs/")
    p.add_argument("--no-tui", action="store_true", help="Disable ANSI terminal dashboard")
    p.add_argument("--no-web", action="store_true", help="Disable localhost Web Scope HTTP/SSE server")
    p.add_argument("--open-browser", action="store_true", help="Open Web Scope URL in browser after server binds")
    p.add_argument("--headless-demo", action="store_true", help="Run non-interactive summary demo")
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
        sensitivity=args.sensitivity,
    )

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
    enable_web = not args.no_web
    duration_s = args.duration if args.duration is not None else (2.0 if args.headless_demo else None)
    mode = "sim" if args.headless_demo else args.mode

    sup = LabSupervisor(
        root_dir=root_dir,
        mode=mode,
        maneuver=args.maneuver,
        curve_config=cfg,
        tau_ms=args.tau_ms,
        target_hz=args.hz,
        use_lut=args.use_lut,
        port=args.port,
        udp_port=args.udp_port,
        enable_bridge=not args.no_bridge,
        log_path=args.log_path,
        enable_tui=enable_tui,
        enable_web=enable_web,
        open_browser=args.open_browser,
        duration_s=duration_s,
    )

    summary = sup.run(port=args.port)
    if args.headless_demo or not enable_tui:
        stats = summary["stats"]
        lut = summary["lut"]
        print(
            json.dumps(
                {
                    "status": "ok",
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
                    "exports": summary["exports"],
                    "summary_path": summary["summary_path"],
                },
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

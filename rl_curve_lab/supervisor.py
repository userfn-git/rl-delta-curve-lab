"""Unified supervisor orchestrating Environment, Delta Curve Engine, Watcher, Web Scope & TUI."""

from __future__ import annotations

from pathlib import Path
import signal
import sys
import threading
import time
import webbrowser

from .curves import CurveConfig, clamp
from .delta_engine import DeltaCurveEngine
from .lut_compiler import export_lut_bundle
from .sources import MANEUVER_PRESETS, LaunchLogWatcher, ManeuverSimulator, XInputReader
from .telemetry import TelemetryRingLogger
from .telemetry_bridge import TelemetryBridge
from .tui_monitor import enable_windows_ansi, render_dashboard_frame
from .web_scope import WebScopeServer


class LabSupervisor:
    """Coordinates passive curve engine, XInput/sim, Launch.log watcher, Bridge, Web Scope, and TUI."""

    def __init__(
        self,
        *,
        root_dir: Path | str = ".",
        mode: str = "auto",
        maneuver: str = "speedflip",
        curve_config: CurveConfig | None = None,
        tau_ms: float = 12.0,
        target_hz: int = 240,
        use_lut: bool = False,
        port: int = 8765,
        udp_port: int = 9090,
        enable_bridge: bool = True,
        engine_enabled: bool = True,
        log_path: Path | str | None = None,
        enable_tui: bool = True,
        enable_web: bool = True,
        open_browser: bool = False,
        duration_s: float | None = None,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.exports_dir = self.root_dir / "exports"
        self.logs_dir = self.root_dir / "logs"

        self.mode = mode if mode in ("auto", "sim", "xinput") else "auto"
        self._target_hz = max(10, min(1000, int(target_hz)))
        self._enable_tui = bool(enable_tui)
        self._enable_web = bool(enable_web)
        self._open_browser = bool(open_browser)
        self._engine_enabled = bool(engine_enabled)
        self._duration_s = float(duration_s) if duration_s is not None else None
        self._lock = threading.RLock()
        self._stop_event = threading.Event()

        self.engine = DeltaCurveEngine(
            config=curve_config if curve_config is not None else CurveConfig(),
            tau_s=max(0.0, float(tau_ms) / 1000.0),
            use_lut=use_lut,
        )
        self.simulator = ManeuverSimulator(preset=maneuver)
        self.xinput = XInputReader(controller_index=0)
        self.log_watcher = LaunchLogWatcher(log_path=log_path)
        self.logger = TelemetryRingLogger(log_dir=self.logs_dir)
        self.bridge = TelemetryBridge(
            state_path=self.logs_dir / "newton_bridge_state.json",
            udp_host="127.0.0.1",
            udp_port=udp_port,
            min_interval_s=0.05,
            enabled=enable_bridge,
        )
        self.web_scope: WebScopeServer | None = None
        self._web_url: str | None = None

        self._engine_thread: threading.Thread | None = None
        self._watcher_thread: threading.Thread | None = None
        self._start_time_s = 0.0

    def _build_bridge_payload(self, event: str, tel_dict: dict | None = None) -> dict:
        cfg = self.engine.config
        last = tel_dict if tel_dict is not None else (self.engine.stats_snapshot().get("last") or {})
        with self._lock:
            enabled = self._engine_enabled
        return {
            "ts": time.strftime("%H:%M:%S"),
            "event": event,
            "engine": enabled,
            "curve_family": cfg.family,
            "exponent": cfg.exponent,
            "speed_uu": round(float(last.get("speed_uu", 0.0)), 2),
            "dt_ms": round(float(last.get("dt_ms", 0.0)), 4),
            "omega": [
                round(float(last.get("omega_x", 0.0)), 4),
                round(float(last.get("omega_y", 0.0)), 4),
                round(float(last.get("omega_z", 0.0)), 4),
            ],
            "slip_ratio": round(float(last.get("slip_ratio", 0.0)), 5),
            "power_w": round(float(last.get("newton_power_w", 0.0)), 2),
            "drag_force_n": round(float(last.get("drag_force_n", 0.0)), 3),
            "drag_power_w": round(float(last.get("drag_power_w", 0.0)), 2),
            "speedflip_in_cone": bool(last.get("speedflip_in_cone", False)),
            "map_name": self.log_watcher.map_name,
        }

    def set_engine_enabled(self, enabled: bool) -> dict:
        """Pause or resume passive engine stepping, logging, and outbound telemetry bridge."""
        with self._lock:
            self._engine_enabled = bool(enabled)
        self.bridge.publish(self._build_bridge_payload("ACTIVE" if enabled else "PAUSED"), force=True)
        return self.get_state_snapshot()

    def export_current_lut(self) -> dict:
        lut = self.engine.lut
        paths = export_lut_bundle(lut, self.exports_dir)
        return {
            "checksum_sha256": lut.checksum_sha256,
            "checksum_short": lut.checksum_sha256[:12],
            "max_abs_error": lut.max_abs_error,
            "files": [str(p) for p in paths],
        }

    def apply_config(self, patch: dict) -> dict:
        with self._lock:
            if "maneuver" in patch:
                preset = str(patch["maneuver"])
                if preset not in MANEUVER_PRESETS:
                    raise ValueError(f"Unsupported maneuver preset: {preset!r}")
                self.simulator.preset = preset
            if "target_hz" in patch:
                self._target_hz = int(clamp(float(patch["target_hz"]), 10.0, 1000.0))
            if "mode" in patch and patch["mode"] in ("auto", "sim", "xinput"):
                self.mode = str(patch["mode"])
            if "engine_enabled" in patch:
                self._engine_enabled = bool(patch["engine_enabled"])
            engine_patch = {
                k: v for k, v in patch.items() if k not in ("maneuver", "target_hz", "mode", "engine_enabled")
            }
            if engine_patch:
                self.engine.update_config(engine_patch)
        return self.get_state_snapshot()

    def get_state_snapshot(self) -> dict:
        with self._lock:
            target_hz = self._target_hz
            maneuver = self.simulator.preset
            mode = self.mode
            web_url = self._web_url
            engine_enabled = self._engine_enabled
        from . import __version__
        return {
            "version": __version__,
            "mode": mode,
            "maneuver": maneuver,
            "engine_enabled": engine_enabled,
            "target_hz": target_hz,
            "tau_ms": self.engine.tau_s * 1000.0,
            "use_lut": self.engine.use_lut,
            "config": self.engine.config.to_dict(),
            "lut": self.engine.lut.metadata(),
            "stats": self.engine.stats_snapshot(),
            "log_watcher": self.log_watcher.status(),
            "bridge": self.bridge.status(),
            "web_url": web_url,
            "curve_points": self.engine.sample_curve_points(81),
            "python_executable": sys.executable,
            "python_prefix": sys.prefix,
        }

    def _poll_source(self, elapsed_s: float):
        if self.mode == "sim":
            return self.simulator.sample(elapsed_s)
        if self.mode == "xinput":
            sample = self.xinput.poll()
            if sample is not None:
                return sample
            return self.simulator.sample(elapsed_s)
        # auto: prefer passive XInput when live controller is connected
        sample = self.xinput.poll()
        if sample is not None:
            return sample
        return self.simulator.sample(elapsed_s)

    def _engine_loop(self) -> None:
        t0 = time.perf_counter()
        next_tick = t0
        while not self._stop_event.is_set():
            with self._lock:
                hz = self._target_hz
                enabled = self._engine_enabled
            if not enabled:
                self._stop_event.wait(0.05)
                next_tick = time.perf_counter()
                continue
            period = 1.0 / float(hz)
            now = time.perf_counter()
            elapsed = now - t0
            sample = self._poll_source(elapsed)
            tel = self.engine.step(
                raw_steer=sample.steer,
                raw_pitch=sample.pitch,
                raw_roll=sample.roll,
                speed_uu=sample.speed_uu,
                source_name=sample.source_name,
                map_name=self.log_watcher.map_name,
            )
            tel_dict = tel.to_dict()
            self.logger.record(tel_dict)
            self.bridge.publish(self._build_bridge_payload("TICK", tel_dict))

            next_tick += period
            remaining = next_tick - time.perf_counter()
            if remaining > 0.002:
                time.sleep(remaining - 0.001)
            while time.perf_counter() < next_tick and not self._stop_event.is_set():
                # Short spin for sub-millisecond dt pacing accuracy
                pass
            if remaining < -period:
                next_tick = time.perf_counter()

    def _watcher_loop(self) -> None:
        while not self._stop_event.is_set():
            self.log_watcher.poll()
            self._stop_event.wait(0.5)

    def request_stop(self) -> None:
        self._stop_event.set()

    def run(self, port: int = 8765) -> dict:
        """Start all subsystems, block until duration/signal, then flush and summarize."""
        self._stop_event.clear()
        self._start_time_s = time.monotonic()

        # Initial 4096-LUT build into exports/
        export_info = self.export_current_lut()
        # Initial passive Launch.log read
        self.log_watcher.poll()
        self.bridge.publish(self._build_bridge_payload("START"), force=True)

        if self._enable_web:
            self.web_scope = WebScopeServer(
                get_state=self.get_state_snapshot,
                apply_config=self.apply_config,
                export_lut=self.export_current_lut,
                set_engine_enabled=self.set_engine_enabled,
                host="127.0.0.1",
                port=port,
            )
            self._web_url = self.web_scope.start()
            if self._open_browser:
                try:
                    webbrowser.open(self._web_url)
                except Exception:
                    pass

        prev_sigint = None
        prev_sigterm = None
        if threading.current_thread() is threading.main_thread():
            prev_sigint = signal.getsignal(signal.SIGINT)
            prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGINT, lambda *_: self.request_stop())
            signal.signal(signal.SIGTERM, lambda *_: self.request_stop())

        self._engine_thread = threading.Thread(target=self._engine_loop, name="rl-delta-engine", daemon=True)
        self._watcher_thread = threading.Thread(target=self._watcher_loop, name="rl-log-watcher", daemon=True)
        self._engine_thread.start()
        self._watcher_thread.start()

        if self._enable_tui:
            enable_windows_ansi()

        try:
            while not self._stop_event.is_set():
                if self._duration_s is not None and (time.monotonic() - self._start_time_s) >= self._duration_s:
                    break
                if self._enable_tui:
                    state = self.get_state_snapshot()
                    frame = render_dashboard_frame(state, state["curve_points"])
                    sys.stdout.write(frame + "\n")
                    sys.stdout.flush()
                    self._stop_event.wait(0.08)
                else:
                    self._stop_event.wait(0.05)
        finally:
            self._stop_event.set()
            if self._engine_thread is not None:
                self._engine_thread.join(timeout=2.0)
            if self._watcher_thread is not None:
                self._watcher_thread.join(timeout=1.5)
            if self.web_scope is not None:
                self.web_scope.stop()
                self.web_scope = None
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)
            if prev_sigterm is not None:
                signal.signal(signal.SIGTERM, prev_sigterm)

            self.bridge.publish(self._build_bridge_payload("SHUTDOWN"), force=True)
            bridge_status = self.bridge.status()
            self.bridge.close()

            elapsed_total = time.monotonic() - self._start_time_s
            summary = {
                "runtime_s": round(elapsed_total, 4),
                "mode": self.mode,
                "maneuver": self.simulator.preset,
                "engine_enabled": self._engine_enabled,
                "target_hz": self._target_hz,
                "tau_ms": self.engine.tau_s * 1000.0,
                "lut": self.engine.lut.metadata(),
                "exports": export_info["files"],
                "stats": self.engine.stats_snapshot(),
                "log_watcher": self.log_watcher.status(),
                "bridge": bridge_status,
                "python_executable": sys.executable,
                "python_prefix": sys.prefix,
            }
            self.logger.close()
            summary_path = self.logger.write_summary(summary)
            summary["summary_path"] = str(summary_path)

        return summary

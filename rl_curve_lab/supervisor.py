"""Unified supervisor orchestrating Environment, Delta Curve Engine, 4-Layer DB, Rules, ML Advisor, Web & TUI."""

from __future__ import annotations

from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time
import webbrowser

from .curves import CurveConfig, clamp
from .data_layers import DataLayerManager
from .delta_engine import DeltaCurveEngine
from .di_pipeline import (
    QuadBindingProfile,
    ServiceContainer,
    SyntheticSignalInjector,
    TelemetryHookPipeline,
)
from .diagnostics import MistakeDiagnosticsEngine, SessionActionRecorder
from .lut_compiler import export_lut_bundle
from .ml_advisor import PassiveMLAdvisor
from .replay_pipeline import ReplayPipelineWatcher
from .runtime_rules import RuntimeRulesEngine
from .sources import (
    MANEUVER_PRESETS,
    LaunchLogWatcher,
    ManeuverSimulator,
    RawSample,
    TAInputKbmReader,
    XInputReader,
)
from .stream_algorithms import InterfacePacingSuite
from .tainput_sync import TAInputSyncWatcher, export_sync_snippet
from .telemetry import TelemetryRingLogger
from .telemetry_bridge import TelemetryBridge
from .tui_monitor import enable_windows_ansi, render_dashboard_frame
from .web_scope import WebScopeServer

VALID_MODES: tuple[str, ...] = ("live", "auto", "xinput", "kbm", "sim")


class LabSupervisor:
    """Coordinates passive curve engine, XInput/KBM/sim, 4-layer DB, rules, ML advisor, DI pipeline, Bridge, UI & TUI."""

    def __init__(
        self,
        *,
        root_dir: Path | str = ".",
        mode: str = "live",
        maneuver: str = "speedflip",
        curve_config: CurveConfig | None = None,
        tau_ms: float = 0.0,
        target_hz: int = 240,
        use_lut: bool = False,
        port: int = 8765,
        udp_port: int = 9090,
        enable_bridge: bool = True,
        engine_enabled: bool = True,
        log_path: Path | str | None = None,
        tainput_path: Path | str | None = None,
        demos_dir: Path | str | None = None,
        replay_action: str = "move",
        profile_name: str = "",
        enable_tui: bool = True,
        enable_web: bool = True,
        open_browser: bool = False,
        on_web_started=None,
        duration_s: float | None = None,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.exports_dir = self.root_dir / "exports"
        self.logs_dir = self.root_dir / "logs"

        self.mode = mode if mode in VALID_MODES else "live"
        self._target_hz = max(10, min(1000, int(target_hz)))
        self._enable_tui = bool(enable_tui)
        self._enable_web = bool(enable_web)
        self._open_browser = bool(open_browser)
        self._on_web_started = on_web_started
        self._engine_enabled = bool(engine_enabled)
        self._duration_s = float(duration_s) if duration_s is not None else None
        self._profile_name = str(profile_name)
        self._lock = threading.RLock()
        self._stop_event = threading.Event()

        # Core rules, algorithms, DI & ML advisor
        self.rules = RuntimeRulesEngine()
        self.rules.audit_environment(host="127.0.0.1", udp_host="127.0.0.1")
        self.algorithms = InterfacePacingSuite()
        self.container = ServiceContainer()
        self.hooks = TelemetryHookPipeline()
        self.signal_injector = SyntheticSignalInjector()
        self.bindings = QuadBindingProfile()
        self.ml_advisor = PassiveMLAdvisor()

        self.engine = DeltaCurveEngine(
            config=curve_config if curve_config is not None else CurveConfig(),
            tau_s=max(0.0, float(tau_ms) / 1000.0),
            use_lut=use_lut,
        )
        self.simulator = ManeuverSimulator(preset=maneuver)
        self.xinput = XInputReader(controller_index=0)
        self.kbm = TAInputKbmReader(focus_gate=self.rules.config.kbm_focus_gate)
        self.log_watcher = LaunchLogWatcher(log_path=log_path)
        self.tainput = TAInputSyncWatcher(custom_path=tainput_path)
        self.replay_pipeline = ReplayPipelineWatcher(
            demos_dir=demos_dir,
            archive_dir=self.root_dir / "replays" / "archive",
            exports_dir=self.exports_dir / "replays",
            action=replay_action,
            settle_polls=2,
        )
        self.diagnostics = MistakeDiagnosticsEngine()
        self.recorder = SessionActionRecorder(self.logs_dir / "sessions", self.exports_dir)
        self.logger = TelemetryRingLogger(log_dir=self.logs_dir)
        self.data_layers = DataLayerManager(
            logs_dir=self.logs_dir,
            exports_dir=self.exports_dir,
            max_pending_rows=self.rules.config.max_pending_db_rows,
        )
        self.bridge = TelemetryBridge(
            state_path=self.logs_dir / "newton_bridge_state.json",
            udp_host="127.0.0.1",
            udp_port=udp_port,
            min_interval_s=0.05,
            file_interval_s=0.50,
            enabled=enable_bridge,
        )

        # Register internal services in DI container
        self.container.register("rules", self.rules)
        self.container.register("algorithms", self.algorithms)
        self.container.register("hooks", self.hooks)
        self.container.register("signal_injector", self.signal_injector)
        self.container.register("bindings", self.bindings)
        self.container.register("ml_advisor", self.ml_advisor)
        self.container.register("engine", self.engine)
        self.container.register("diagnostics", self.diagnostics)
        self.container.register("data_layers", self.data_layers)
        self.container.register("bridge", self.bridge)

        self.web_scope: WebScopeServer | None = None
        self._web_url: str | None = None

        self._engine_thread: threading.Thread | None = None
        self._watcher_thread: threading.Thread | None = None
        self._start_time_s = 0.0
        self._engine_errors = 0
        self._last_engine_error = ""
        self._last_engine_heartbeat = 0.0
        self._last_watcher_heartbeat = 0.0
        self._last_err_diag_s = 0.0

    def _sync_tainput_once(self) -> bool:
        changed, profile = self.tainput.poll()
        if changed and profile is not None and profile.exists:
            patch = self.tainput.to_curve_patch(profile)
            if patch:
                self.engine.update_config(patch)
            if profile.pc_bindings:
                self.kbm.update_bindings(profile.pc_bindings)
            export_sync_snippet(self.engine.config, self.engine.tau_s * 1000.0, profile, self.exports_dir)
            self.diagnostics.add_system_event(
                "SYS",
                "TAINPUT_SYNC",
                f"TAInput.ini synced (DZ={profile.gamepad_deadzone}, DDZ={profile.dodge_deadzone})",
            )
            return True
        return False

    def scan_replays_now(self) -> dict:
        """Trigger an immediate replay scan/move/parse/export cycle and return pipeline status."""
        newly = self.replay_pipeline.scan_once()
        if newly:
            self.data_layers.record_replays(newly)
            self.diagnostics.add_system_event(
                "SYS",
                "REPLAY_MOVED",
                f"Processed {len(newly)} replay(s) -> replays/archive + JSON/CSV",
            )
        return {
            "newly_processed": newly,
            "replays": self.replay_pipeline.status(),
        }

    def get_rl_status(self) -> dict:
        st = self.log_watcher.rl_status()
        st["hardware_focus"] = self.kbm.status()
        return st

    def get_hardware_status(self) -> dict:
        return {
            "xinput": self.xinput.status(),
            "kbm": self.kbm.status(),
            "mode": self.mode,
        }

    def get_rules(self) -> dict:
        return self.rules.status()

    def update_rules(self, patch: dict) -> dict:
        status = self.rules.update_rules(patch)
        cfg = self.rules.config
        self.kbm.focus_gate = cfg.kbm_focus_gate
        self.data_layers.l3_bridge._max_pending = max(128, int(cfg.max_pending_db_rows))
        if self.web_scope is not None:
            self.web_scope.set_max_sse_clients(cfg.max_sse_clients)
        return status

    def configure_signal_injection(self, patch: dict) -> dict:
        if not isinstance(patch, dict):
            return self.signal_injector.status()
        kind = str(patch.get("kind", "none"))
        amplitude = float(patch.get("amplitude", 0.25))
        duration_s = float(patch.get("duration_s", 3.0))
        status = self.signal_injector.configure(kind=kind, amplitude=amplitude, duration_s=duration_s)
        status["active_mode"] = self.mode
        status["applied_only_in_sim"] = True
        return status

    def get_bindings(self) -> dict:
        return self.bindings.status()

    def update_bindings(self, patch: dict) -> dict:
        if isinstance(patch, dict) and "button" in patch and "slot" in patch:
            return self.bindings.set_slot(
                str(patch["button"]),
                str(patch["slot"]),
                str(patch.get("label", "")),
            )
        return self.bindings.status()

    def _build_bridge_payload(self, event: str, tel_dict: dict | None = None) -> dict:
        cfg = self.engine.config
        last = tel_dict if tel_dict is not None else (self.engine.stats_snapshot().get("last") or {})
        with self._lock:
            enabled = self._engine_enabled
        return {
            "ts": time.strftime("%H:%M:%S"),
            "event": event,
            "engine": enabled,
            "mode": self.mode,
            "curve_family": cfg.family,
            "exponent": cfg.exponent,
            "effective_exp_k": round(float(last.get("effective_exp_k", 0.0)), 4),
            "speed_uu": round(float(last.get("speed_uu", 0.0)), 2),
            "dt_ms": round(float(last.get("dt_ms", 0.0)), 4),
            "omega": [
                round(float(last.get("omega_x", 0.0)), 4),
                round(float(last.get("omega_y", 0.0)), 4),
                round(float(last.get("omega_z", 0.0)), 4),
            ],
            "rl_omega": [
                round(float(last.get("rl_air_wx", 0.0)), 4),
                round(float(last.get("rl_air_wy", 0.0)), 4),
                round(float(last.get("rl_air_wz", 0.0)), 4),
            ],
            "rl_omega_norm": round(float(last.get("rl_omega_norm", 0.0)), 4),
            "rl_throttle_accel": round(float(last.get("rl_throttle_accel", 0.0)), 2),
            "rl_boost_amount": round(float(last.get("rl_boost_amount", 100.0)), 2),
            "rl_pos_z": round(float(last.get("rl_pos_z", 0.0)), 2),
            "rl_dodge_active": bool(last.get("rl_dodge_active", False)),
            "rl_flip_cancel": bool(last.get("rl_flip_cancel", False)),
            "slip_ratio": round(float(last.get("slip_ratio", 0.0)), 5),
            "power_w": round(float(last.get("newton_power_w", 0.0)), 2),
            "drag_force_n": round(float(last.get("drag_force_n", 0.0)), 3),
            "drag_power_w": round(float(last.get("drag_power_w", 0.0)), 2),
            "speedflip_in_cone": bool(last.get("speedflip_in_cone", False)),
            "ema_alpha": round(float(last.get("ema_alpha", 1.0)), 5),
            "point_pull_delta": round(float(last.get("point_pull_delta", 0.0)), 5),
            "tainput_synced": bool(self.tainput.status().get("exists", False)),
            "map_name": self.log_watcher.map_name,
        }

    def set_engine_enabled(self, enabled: bool) -> dict:
        """Pause or resume passive engine stepping, logging, and outbound telemetry bridge."""
        with self._lock:
            self._engine_enabled = bool(enabled)
        self.bridge.publish(self._build_bridge_payload("ACTIVE" if enabled else "PAUSED"), force=True)
        self.diagnostics.add_system_event(
            "SYS",
            "ENGINE_STATE",
            f"Engine {'ACTIVE' if enabled else 'PAUSED'}",
        )
        return self.get_state_snapshot()

    def set_recording(self, enabled: bool) -> dict:
        """Start or stop scoped RL action recording (JSONL + CSV + LuaJIT table export)."""
        if enabled:
            status = self.recorder.start()
            self.diagnostics.add_system_event(
                "SYS",
                "REC_START",
                f"Recording scoped RL actions ({status['session_id']})",
                "Controls & physics only (no OS text keylogging)",
            )
        else:
            status = self.recorder.stop(self.diagnostics.snapshot(60))
            self.diagnostics.add_system_event(
                "SYS",
                "REC_STOP",
                f"Saved {status['ticks_recorded']} ticks -> CSV/JSONL + exports/latest_session_luajit.lua",
            )
        return {
            "state_ok": True,
            "recording_status": status,
            "diagnostics": self.diagnostics.snapshot(60),
        }

    def clear_diagnostics(self) -> dict:
        """Reset diagnostic events and mistake counters."""
        return self.diagnostics.clear()

    def launch_luajit_console(self) -> dict:
        """Launch standalone pure LuaJIT/Lua console monitor (hardcoded script, shell=False, zero user args)."""
        lua_bin = shutil.which("luajit") or shutil.which("lua5.4") or shutil.which("lua")
        script = self.root_dir / "lua" / "rl_console_monitor.lua"
        if not script.is_file():
            script = Path(__file__).resolve().parent.parent / "lua" / "rl_console_monitor.lua"
        cmd_label = f"{lua_bin or 'luajit'} lua/rl_console_monitor.lua --live"
        if not lua_bin or not script.is_file():
            reason = "luajit/lua not found on PATH (built-in Cockpit Console active)"
            self.diagnostics.add_system_event(
                "WARN",
                "LUAJIT_MISSING",
                reason,
                "Install LuaJIT and run: luajit lua\\rl_console_monitor.lua --live",
            )
            return {
                "launched": False,
                "runtime": None,
                "command": cmd_label,
                "reason": reason,
            }
        try:
            creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            subprocess.Popen(
                [lua_bin, str(script), "--live"],
                cwd=str(script.parent.parent),
                shell=False,
                creationflags=creationflags,
            )
            self.diagnostics.add_system_event(
                "SYS",
                "LUAJIT_LAUNCH",
                f"Launched standalone LuaJIT console ({Path(lua_bin).name})",
            )
            return {
                "launched": True,
                "runtime": lua_bin,
                "command": cmd_label,
            }
        except OSError as exc:
            reason = f"Failed to start LuaJIT console: {exc}"
            self.diagnostics.add_system_event("WARN", "LUAJIT_ERROR", reason)
            return {
                "launched": False,
                "runtime": lua_bin,
                "command": cmd_label,
                "reason": reason,
            }

    def export_current_lut(self) -> dict:
        lut = self.engine.lut
        paths = export_lut_bundle(lut, self.exports_dir)
        snippet_path = export_sync_snippet(
            self.engine.config,
            self.engine.tau_s * 1000.0,
            self.tainput.profile,
            self.exports_dir,
        )
        self.diagnostics.add_system_event(
            "SYS",
            "LUT_EXPORT",
            f"Exported LUT {lut.checksum_sha256[:12]} (.json .hpp .rs .lua + TAInput_sync_snippet.ini)",
        )
        return {
            "checksum_sha256": lut.checksum_sha256,
            "checksum_short": lut.checksum_sha256[:12],
            "max_abs_error": lut.max_abs_error,
            "files": [str(p) for p in paths],
            "snippet_path": str(snippet_path),
        }

    def apply_config(self, patch: dict) -> dict:
        if "kbm_focus_gate" in patch or "kbm_require_rl_focus" in patch:
            fg = bool(patch.get("kbm_focus_gate", patch.get("kbm_require_rl_focus", True)))
            self.update_rules({"kbm_focus_gate": fg})

        with self._lock:
            refill = bool(patch.get("refill_boost"))
            if "maneuver" in patch:
                preset = str(patch["maneuver"])
                if preset not in MANEUVER_PRESETS:
                    raise ValueError(f"Unsupported maneuver preset: {preset!r}")
                self.simulator.preset = preset
                refill = True
            if "target_hz" in patch:
                self._target_hz = int(clamp(float(patch["target_hz"]), 10.0, 1000.0))
            if "mode" in patch and patch["mode"] in VALID_MODES:
                self.mode = str(patch["mode"])
                if self.mode == "sim":
                    refill = True
            if "engine_enabled" in patch:
                self._engine_enabled = bool(patch["engine_enabled"])
            if refill:
                self.engine.refill_boost()
            engine_patch = {
                k: v
                for k, v in patch.items()
                if k not in (
                    "maneuver",
                    "target_hz",
                    "mode",
                    "engine_enabled",
                    "refill_boost",
                    "kbm_focus_gate",
                    "kbm_require_rl_focus",
                )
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
            profile_name = self._profile_name
        stats = self.engine.stats_snapshot()
        last = stats.get("last") or {}
        cur_speed = float(last.get("speed_uu", self.engine.config.reference_speed_uu))
        broadcast = (
            self.web_scope.status()
            if self.web_scope is not None
            else {"active_clients": 0, "cache_hits": 0, "snapshot_builds": 0, "max_sse_clients": self.rules.config.max_sse_clients}
        )
        from . import __version__

        return {
            "version": __version__,
            "mode": mode,
            "maneuver": maneuver,
            "profile_name": profile_name,
            "engine_enabled": engine_enabled,
            "target_hz": target_hz,
            "tau_ms": self.engine.tau_s * 1000.0,
            "use_lut": self.engine.use_lut,
            "config": self.engine.config.to_dict(),
            "lut": self.engine.lut.metadata(),
            "stats": stats,
            "hardware": self.get_hardware_status(),
            "rl_status": self.get_rl_status(),
            "log_watcher": self.log_watcher.status(),
            "tainput": self.tainput.status(),
            "replays": self.replay_pipeline.status(),
            "diagnostics": self.diagnostics.snapshot(60),
            "recorder": self.recorder.status(),
            "bridge": self.bridge.status(),
            "data_layers": self.data_layers.status(),
            "rules": self.rules.status(),
            "ml_advisor": self.ml_advisor.snapshot(),
            "algorithms": self.algorithms.status(),
            "di_pipeline": {
                "services": self.container.list_services(),
                "hooks": self.hooks.status(),
                "signal_injector": self.signal_injector.status(),
            },
            "bindings": self.bindings.status(),
            "broadcast": broadcast,
            "web_url": web_url,
            "curve_points": self.engine.sample_curve_points(81, speed_uu=cur_speed),
            "python_executable": sys.executable,
            "python_prefix": sys.prefix,
        }

    def _idle_sample(self) -> RawSample:
        return RawSample(
            steer=0.0,
            pitch=0.0,
            roll=0.0,
            speed_uu=0.0,
            source_name="live:idle",
            throttle=0.0,
            boost=False,
            brake=False,
            jump=False,
            dodge=False,
            airborne=False,
            speed_is_integrated=True,
        )

    def _poll_source(self, elapsed_s: float) -> RawSample:
        self.kbm.focus_gate = self.rules.config.kbm_focus_gate
        if self.mode == "sim":
            return self.simulator.sample(elapsed_s)

        if self.mode == "xinput":
            sample = self.xinput.poll()
            return sample if sample is not None else self._idle_sample()

        if self.mode == "kbm":
            sample = self.kbm.poll()
            return sample if sample is not None else self._idle_sample()

        # live / auto: ZERO fake sine-wave fallback and desk-drift threshold!
        pad = self.xinput.poll()
        kbm = self.kbm.poll()
        if pad is not None:
            thresh = max(0.06, self.engine.config.deadzone)
            pad_active = (
                abs(pad.steer) > thresh
                or abs(pad.pitch) > thresh
                or abs(pad.roll) > thresh
                or abs(pad.throttle) > thresh
                or pad.boost
                or pad.jump
                or pad.brake
            )
            if pad_active or kbm is None:
                return pad
        if kbm is not None:
            return kbm
        return self._idle_sample()

    def _engine_loop(self) -> None:
        t0 = time.perf_counter()
        next_tick = t0
        while not self._stop_event.is_set():
            try:
                now_mono = time.monotonic()
                self._last_engine_heartbeat = now_mono
                self.rules.record_heartbeat("rl-delta-engine", now_mono)

                with self._lock:
                    hz = self._target_hz
                    enabled = self._engine_enabled
                    cur_mode = self.mode
                    cur_maneuver = self.simulator.preset
                if not enabled:
                    self._stop_event.wait(0.05)
                    next_tick = time.perf_counter()
                    continue

                tick_start_ns = time.perf_counter_ns()
                period = 1.0 / float(hz)
                now = time.perf_counter()
                elapsed = now - t0
                sample = self._poll_source(elapsed)

                # Ingress median-3 spike filter
                if self.rules.config.ingress_spike_filter:
                    fs, fp, fr = self.algorithms.ingress.filter_axes(
                        sample.steer,
                        sample.pitch,
                        sample.roll,
                        enabled=True,
                    )
                    if fs != sample.steer or fp != sample.pitch or fr != sample.roll:
                        sample = RawSample(
                            steer=fs,
                            pitch=fp,
                            roll=fr,
                            speed_uu=sample.speed_uu,
                            source_name=sample.source_name,
                            throttle=sample.throttle,
                            boost=sample.boost,
                            brake=sample.brake,
                            jump=sample.jump,
                            dodge=sample.dodge,
                            airborne=sample.airborne,
                            speed_is_integrated=sample.speed_is_integrated,
                        )

                # Strictly SIM-ONLY internal signal injector
                if cur_mode == "sim":
                    sample = self.signal_injector.apply(sample, elapsed, mode=cur_mode)
                    if self.engine._rl_physics.state.boost_amount <= 1.0:
                        self.engine.refill_boost()

                sample = self.hooks.run_before_step(sample)

                cfg = self.engine.config
                tel = self.engine.step(
                    raw_steer=sample.steer,
                    raw_pitch=sample.pitch,
                    raw_roll=sample.roll,
                    speed_uu=sample.speed_uu,
                    source_name=sample.source_name,
                    map_name=self.log_watcher.map_name,
                    throttle=sample.throttle,
                    boost=sample.boost,
                    brake=sample.brake,
                    jump=sample.jump,
                    dodge=sample.dodge,
                    airborne=sample.airborne,
                    integrate_speed=sample.speed_is_integrated,
                )
                tel_dict = tel.to_dict()
                new_events = self.diagnostics.analyze_tick(
                    tel_dict,
                    raw_throttle=sample.throttle,
                    raw_boost=sample.boost,
                    raw_brake=sample.brake,
                    raw_jump=sample.jump,
                    raw_dodge=sample.dodge,
                    deadzone=cfg.deadzone,
                    target_hz=hz,
                )
                self.hooks.run_after_step(tel_dict, new_events)

                if self.recorder.recording:
                    self.recorder.record_tick(
                        tel_dict,
                        {
                            "throttle": sample.throttle,
                            "boost": sample.boost,
                            "brake": sample.brake,
                            "jump": sample.jump,
                            "dodge": sample.dodge,
                        },
                        new_events,
                    )

                self.logger.record(tel_dict)
                self.data_layers.ingest_tick(
                    tel_dict,
                    new_events,
                    mode=cur_mode,
                    curve_family=cfg.family,
                    maneuver=cur_maneuver,
                    target_hz=hz,
                )
                self.ml_advisor.observe_tick(
                    tel_dict,
                    deadzone=cfg.deadzone,
                    current_k=cfg.exp_k,
                    current_kv=cfg.speed_coupling,
                    active_maneuver=(cur_maneuver if cur_mode == "sim" else ""),
                )
                self.algorithms.jitter_buffer.push_dt_ms(tel.dt_ms)

                if self.bridge.should_publish():
                    if self.algorithms.egress_udp.allow():
                        self.bridge.publish(self._build_bridge_payload("TICK", tel_dict))

                cost_ms = (time.perf_counter_ns() - tick_start_ns) * 1e-6
                self.rules.record_tick_cost(cost_ms)

                next_tick += period
                remaining = next_tick - time.perf_counter()
                if self.rules.config.low_latency_game_mode:
                    # Anti-ping-spike pacing: zero busy-spin CPU burn during live Rocket League
                    if remaining > 0.0015:
                        time.sleep(remaining - 0.0005)
                    elif remaining > 0.0:
                        time.sleep(0)
                else:
                    if remaining > 0.002:
                        time.sleep(remaining - 0.001)
                    while time.perf_counter() < next_tick and not self._stop_event.is_set():
                        pass
                if remaining < -period:
                    next_tick = time.perf_counter()
            except Exception as exc:
                self._engine_errors += 1
                self._last_engine_error = str(exc)[:180]
                self.rules.record_error("rl-delta-engine", str(exc))
                now_err = time.monotonic()
                if (now_err - self._last_err_diag_s) >= 2.0:
                    self._last_err_diag_s = now_err
                    self.diagnostics.add_system_event(
                        "WARN",
                        "ENGINE_RECOVER",
                        f"Recovered engine loop error: {self._last_engine_error}",
                    )
                self._stop_event.wait(0.01)
                next_tick = time.perf_counter()

    def _watcher_loop(self) -> None:
        last_replay_scan_s = 0.0
        last_db_flush_s = 0.0
        while not self._stop_event.is_set():
            try:
                now = time.monotonic()
                self._last_watcher_heartbeat = now
                self.rules.record_heartbeat("rl-log-watcher", now)

                self.log_watcher.poll()
                self._sync_tainput_once()

                # Throttle replay directory scans to 2.5s to prevent NTFS/Defender spikes
                if (now - last_replay_scan_s) >= 2.5:
                    last_replay_scan_s = now
                    newly = self.replay_pipeline.scan_once()
                    if newly:
                        self.data_layers.record_replays(newly)
                        self.diagnostics.add_system_event(
                            "SYS",
                            "REPLAY_MOVED",
                            f"Processed {len(newly)} replay(s) -> replays/archive + JSON/CSV",
                        )

                # Sync L2 & broadcast stats and flush L3 SQLite WAL + L4 aggregates every 1.0s
                if (now - last_db_flush_s) >= 1.0:
                    last_db_flush_s = now
                    self.data_layers.set_l2_stats(self.logger.jsonl_path, self.logger.written_count)
                    if self.web_scope is not None:
                        bs = self.web_scope.status()
                        self.data_layers.set_broadcast_stats(
                            bs["active_clients"],
                            bs["cache_hits"],
                            bs["snapshot_builds"],
                        )
                    self.data_layers.flush(write_gold_json=False)
            except Exception as exc:
                self.rules.record_error("rl-log-watcher", str(exc))
            self._stop_event.wait(0.5)

    def request_stop(self) -> None:
        self._stop_event.set()

    def run(self, port: int = 8765) -> dict:
        """Start all subsystems, block until duration/signal, then flush and summarize."""
        self._stop_event.clear()
        self._start_time_s = time.monotonic()

        # Initial passive TAInput.ini sync, Launch.log read, Replay scan & 4096-LUT/snippet export
        self._sync_tainput_once()
        export_info = self.export_current_lut()
        self.log_watcher.poll()
        self.replay_pipeline.scan_once()
        self.bridge.publish(self._build_bridge_payload("START"), force=True)

        if self._enable_web:
            self.web_scope = WebScopeServer(
                get_state=self.get_state_snapshot,
                apply_config=self.apply_config,
                export_lut=self.export_current_lut,
                set_engine_enabled=self.set_engine_enabled,
                get_replays=self.replay_pipeline.status,
                scan_replays=self.scan_replays_now,
                set_recording=self.set_recording,
                launch_luajit_console=self.launch_luajit_console,
                clear_diagnostics=self.clear_diagnostics,
                get_data_layers=self.data_layers.status,
                get_rules=self.get_rules,
                update_rules=self.update_rules,
                get_ml_advisor=self.ml_advisor.snapshot,
                get_rl_status=self.get_rl_status,
                get_algorithms=self.algorithms.status,
                get_bindings=self.get_bindings,
                update_bindings=self.update_bindings,
                configure_injection=self.configure_signal_injection,
                host="127.0.0.1",
                port=port,
                max_sse_clients=self.rules.config.max_sse_clients,
            )
            self._web_url = self.web_scope.start()
            if self._on_web_started is not None:
                try:
                    self._on_web_started(self._web_url)
                except Exception:
                    pass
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
            broadcast_final = {"active_clients": 0, "cache_hits": 0, "snapshot_builds": 0}
            if self.web_scope is not None:
                broadcast_final = self.web_scope.status()
                self.web_scope.stop()
                self.web_scope = None
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)
            if prev_sigterm is not None:
                signal.signal(signal.SIGTERM, prev_sigterm)

            if self.recorder.recording:
                self.recorder.stop(self.diagnostics.snapshot(60))

            self.bridge.publish(self._build_bridge_payload("SHUTDOWN"), force=True)
            bridge_status = self.bridge.status()
            self.bridge.close()

            self.data_layers.set_l2_stats(self.logger.jsonl_path, self.logger.written_count)
            self.data_layers.set_broadcast_stats(
                broadcast_final.get("active_clients", 0),
                broadcast_final.get("cache_hits", 0),
                broadcast_final.get("snapshot_builds", 0),
            )
            data_layers_status = self.data_layers.close()

            elapsed_total = time.monotonic() - self._start_time_s
            summary = {
                "runtime_s": round(elapsed_total, 4),
                "mode": self.mode,
                "maneuver": self.simulator.preset,
                "profile_name": self._profile_name,
                "engine_enabled": self._engine_enabled,
                "target_hz": self._target_hz,
                "tau_ms": self.engine.tau_s * 1000.0,
                "lut": self.engine.lut.metadata(),
                "exports": export_info["files"],
                "snippet_path": export_info["snippet_path"],
                "tainput": self.tainput.status(),
                "replays": self.replay_pipeline.status(),
                "diagnostics": self.diagnostics.snapshot(60),
                "recorder": self.recorder.status(),
                "stats": self.engine.stats_snapshot(),
                "hardware": self.get_hardware_status(),
                "rl_status": self.get_rl_status(),
                "log_watcher": self.log_watcher.status(),
                "bridge": bridge_status,
                "data_layers": data_layers_status,
                "rules": self.rules.status(),
                "ml_advisor": self.ml_advisor.snapshot(),
                "algorithms": self.algorithms.status(),
                "di_pipeline": {
                    "services": self.container.list_services(),
                    "hooks": self.hooks.status(),
                    "signal_injector": self.signal_injector.status(),
                },
                "bindings": self.bindings.status(),
                "broadcast": broadcast_final,
                "engine_errors": self._engine_errors,
                "python_executable": sys.executable,
                "python_prefix": sys.prefix,
            }
            self.logger.close()
            summary_path = self.logger.write_summary(summary)
            summary["summary_path"] = str(summary_path)

        return summary

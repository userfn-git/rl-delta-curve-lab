"""Real-time Rocket League mistake diagnostics and scoped vehicle-action session recorder."""

from __future__ import annotations

from collections import deque
import csv
from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import threading
import time
from typing import Any


@dataclass(frozen=True, slots=True)
class DiagnosticEvent:
    """Single timestamped telemetry, action-edge, warning, or mistake event."""

    seq: int
    ts: str
    level: str  # MISTAKE | WARN | GOOD | ACTION | SYS
    code: str
    message: str
    fix: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "fix": self.fix,
        }


def _lua_escape(text: str) -> str:
    clean = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in str(text))
    return clean.replace("\\", "\\\\").replace('"', '\\"')


class MistakeDiagnosticsEngine:
    """Detects Rocket League execution mistakes and logs scoped vehicle-control edges."""

    def __init__(self, max_events: int = 120) -> None:
        self._lock = threading.RLock()
        self._events: deque[DiagnosticEvent] = deque(maxlen=max(20, int(max_events)))
        self._seq = 0
        self._last_emit_s: dict[str, float] = {}
        self._mistake_counts: dict[str, int] = {}
        self._total_mistakes = 0
        self._good_events = 0
        self._cone_hits = 0
        self._cone_misses = 0
        self._action_events_logged = 0

        # Previous-tick edge state (scoped RL controls only)
        self._prev_jump = False
        self._prev_dodge = False
        self._prev_boost = False
        self._prev_flip_cancel = False
        self._prev_tick_s: float | None = None
        self._supersonic_boost_s = 0.0
        self._prev_dz_active = False
        self._dz_crossings: deque[float] = deque(maxlen=32)

    def _emit_locked(self, level: str, code: str, message: str, fix: str = "") -> DiagnosticEvent:
        self._seq += 1
        ev = DiagnosticEvent(
            seq=self._seq,
            ts=time.strftime("%H:%M:%S"),
            level=str(level),
            code=str(code),
            message=str(message),
            fix=str(fix),
        )
        self._events.append(ev)
        if level == "MISTAKE":
            self._total_mistakes += 1
            self._mistake_counts[code] = self._mistake_counts.get(code, 0) + 1
        elif level == "GOOD":
            self._good_events += 1
        elif level == "ACTION":
            self._action_events_logged += 1
        elif level == "WARN":
            self._mistake_counts[code] = self._mistake_counts.get(code, 0) + 1
        return ev

    def _cooldown_ok_locked(self, code: str, now_s: float, cooldown_s: float) -> bool:
        prev = self._last_emit_s.get(code)
        if prev is not None and (now_s - prev) < cooldown_s:
            return False
        self._last_emit_s[code] = now_s
        return True

    def add_system_event(self, level: str, code: str, message: str, fix: str = "") -> DiagnosticEvent:
        """Record a lifecycle event (TAInput sync, replay move, LUT export, recorder, LuaJIT launch)."""
        with self._lock:
            return self._emit_locked(level, code, message, fix)

    def analyze_tick(
        self,
        tel: dict[str, Any],
        *,
        raw_throttle: float = 0.0,
        raw_boost: bool = False,
        raw_brake: bool = False,
        raw_jump: bool = False,
        raw_dodge: bool = False,
        deadzone: float = 0.05,
        target_hz: int = 240,
        now_s: float | None = None,
    ) -> list[DiagnosticEvent]:
        """Analyze one telemetry tick for scoped RL action edges and execution mistakes."""
        t_now = time.monotonic() if now_s is None else float(now_s)
        emitted: list[DiagnosticEvent] = []

        if isinstance(tel, dict):
            speed_uu = float(tel.get("speed_uu", 0.0))
            dt_ms = float(tel.get("dt_ms", 0.0))
            raw_steer = float(tel.get("raw_steer", 0.0))
            smooth_steer = float(tel.get("smooth_steer", 0.0))
            smooth_pitch = float(tel.get("smooth_pitch", 0.0))
            boost_amt = float(tel.get("rl_boost_amount", 100.0))
            boost_active = bool(raw_boost or tel.get("rl_boost_active", False))
            boost_wasted = float(tel.get("rl_boost_wasted", 0.0))
            dodge_active = bool(raw_dodge or tel.get("rl_dodge_active", False))
            flip_cancel = bool(tel.get("rl_flip_cancel", False))
            friction_bleed = bool(tel.get("friction_bleed", False))
            in_cone = bool(tel.get("speedflip_in_cone", False))
            cone_deg = float(tel.get("speedflip_angle_deg", 0.0))
            omega_norm = float(tel.get("rl_omega_norm", 0.0))
        else:
            speed_uu = tel.speed_uu
            dt_ms = tel.dt_ms
            raw_steer = tel.raw_steer
            smooth_steer = tel.smooth_steer
            smooth_pitch = tel.smooth_pitch
            boost_amt = tel.rl_boost_amount
            boost_active = raw_boost or tel.rl_boost_active
            boost_wasted = tel.rl_boost_wasted
            dodge_active = raw_dodge or tel.rl_dodge_active
            flip_cancel = tel.rl_flip_cancel
            friction_bleed = tel.friction_bleed
            in_cone = tel.speedflip_in_cone
            cone_deg = tel.speedflip_angle_deg
            omega_norm = tel.rl_omega_norm
        stick_mag = math.hypot(smooth_steer, smooth_pitch)

        with self._lock:
            if self._prev_tick_s is None:
                dt_s = max(0.0, min(0.25, dt_ms / 1000.0))
            else:
                dt_s = max(0.0, min(0.25, t_now - self._prev_tick_s))
            self._prev_tick_s = t_now

            # Scoped RL vehicle action edges (never arbitrary OS keystrokes)
            if raw_jump and not self._prev_jump:
                emitted.append(
                    self._emit_locked(
                        "ACTION",
                        "RL_JUMP",
                        f"JUMP | v={speed_uu:.0f} uu/s | boost={boost_amt:.0f}%",
                    )
                )

            if boost_active and not self._prev_boost:
                emitted.append(
                    self._emit_locked(
                        "ACTION",
                        "RL_BOOST",
                        f"BOOST ON | v={speed_uu:.0f} uu/s | tank={boost_amt:.0f}%",
                    )
                )

            if dodge_active and not self._prev_dodge:
                emitted.append(
                    self._emit_locked(
                        "ACTION",
                        "RL_DODGE",
                        f"DODGE | angle={cone_deg:.1f} deg | mag={stick_mag:.2f}",
                    )
                )
                if stick_mag >= 0.35:
                    if in_cone:
                        self._cone_hits += 1
                        emitted.append(
                            self._emit_locked(
                                "GOOD",
                                "SPEEDFLIP_CONE_HIT",
                                f"Speedflip cone HIT ({cone_deg:.1f} deg)",
                                "Target 30..42 deg locked",
                            )
                        )
                    elif abs(smooth_pitch) > 0.25 and abs(smooth_steer) > 0.10:
                        self._cone_misses += 1
                        emitted.append(
                            self._emit_locked(
                                "MISTAKE",
                                "SPEEDFLIP_CONE_MISS",
                                f"Speedflip cone MISS ({cone_deg:.1f} deg vs 30..42 deg)",
                                "Aim diagonal 30..42 deg from forward",
                            )
                        )

            if flip_cancel and not self._prev_flip_cancel:
                emitted.append(
                    self._emit_locked(
                        "GOOD",
                        "FLIP_CANCEL_OK",
                        "Flip-cancel locked (pitch wy=0.00)",
                        "Clean cancel",
                    )
                )

            # 1. Supersonic boost waste
            if speed_uu >= 2200.0 and boost_active and boost_amt > 1e-6:
                self._supersonic_boost_s += dt_s
                if self._supersonic_boost_s >= 0.15 and self._cooldown_ok_locked("SUPERSONIC_BOOST_WASTE", t_now, 0.6):
                    emitted.append(
                        self._emit_locked(
                            "MISTAKE",
                            "SUPERSONIC_BOOST_WASTE",
                            f"Boost held at supersonic (v={speed_uu:.0f}, wasted={boost_wasted:.1f})",
                            "Release Boost once supersonic (>=2200 uu/s)",
                        )
                    )
            else:
                self._supersonic_boost_s = 0.0

            # 2. Supersonic steering friction bleed
            if friction_bleed and self._cooldown_ok_locked("FRICTION_BLEED", t_now, 0.6):
                emitted.append(
                    self._emit_locked(
                        "MISTAKE",
                        "FRICTION_BLEED",
                        f"Friction bleed (v={speed_uu:.0f}, |steer|={abs(raw_steer) * 100.0:.0f}%)",
                        "Ease steer or tap powerslide at supersonic",
                    )
                )

            # 3. Deadzone chatter detector (sliding 0.5s window)
            dz_active = abs(raw_steer) > float(deadzone)
            if dz_active != self._prev_dz_active:
                self._dz_crossings.append(t_now)
                self._prev_dz_active = dz_active
            while self._dz_crossings and (t_now - self._dz_crossings[0]) > 0.5:
                self._dz_crossings.popleft()
            if len(self._dz_crossings) >= 6 and self._cooldown_ok_locked("DEADZONE_CHATTER", t_now, 0.8):
                emitted.append(
                    self._emit_locked(
                        "WARN",
                        "DEADZONE_CHATTER",
                        f"Deadzone chatter ({len(self._dz_crossings)} crossings/0.5s @ DZ={deadzone:.2f})",
                        "Raise deadzone by +0.01..0.02",
                    )
                )

            # 4. Frame pacing jitter spike
            jitter_thresh = max(6.0, 1.8 * (1000.0 / float(max(10, int(target_hz)))))
            if dt_ms > jitter_thresh and self._cooldown_ok_locked("JITTER_SPIKE", t_now, 0.6):
                emitted.append(
                    self._emit_locked(
                        "WARN",
                        "JITTER_SPIKE",
                        f"Timing jitter spike (dt={dt_ms:.2f} ms > {jitter_thresh:.2f} ms)",
                        "Close background CPU spikes or lower Hz",
                    )
                )

            # 5. Angular velocity saturation (5.5 rad/s sphere)
            if omega_norm >= 5.48 and self._cooldown_ok_locked("OMEGA_SATURATION", t_now, 1.5):
                emitted.append(
                    self._emit_locked(
                        "WARN",
                        "OMEGA_SATURATION",
                        f"Omega saturated ({omega_norm:.2f}/5.50 rad/s)",
                        "Air torque hit 5.5 rad/s cap",
                    )
                )

            self._prev_jump = bool(raw_jump)
            self._prev_dodge = dodge_active
            self._prev_boost = boost_active
            self._prev_flip_cancel = flip_cancel

        # Suppress unused-argument lint while keeping signature extensible for callers
        _ = (raw_throttle, raw_brake)
        return emitted

    def snapshot(self, max_events: int = 60) -> dict[str, Any]:
        with self._lock:
            n = max(1, int(max_events))
            tail = list(self._events)[-n:]
            return {
                "total_mistakes": self._total_mistakes,
                "good_events": self._good_events,
                "cone_hits": self._cone_hits,
                "cone_misses": self._cone_misses,
                "action_events_logged": self._action_events_logged,
                "mistake_counts": dict(self._mistake_counts),
                "events": [e.to_dict() for e in tail],
            }

    def clear(self) -> dict[str, Any]:
        with self._lock:
            self._events.clear()
            self._last_emit_s.clear()
            self._mistake_counts.clear()
            self._total_mistakes = 0
            self._good_events = 0
            self._cone_hits = 0
            self._cone_misses = 0
            self._action_events_logged = 0
            self._supersonic_boost_s = 0.0
            self._dz_crossings.clear()
            return self.snapshot()


CSV_COLUMNS: tuple[str, ...] = (
    "ts",
    "tick",
    "dt_ms",
    "source",
    "steer",
    "pitch",
    "roll",
    "throttle",
    "boost",
    "brake",
    "jump",
    "dodge",
    "speed_uu",
    "boost_amt",
    "boost_wasted",
    "cone_deg",
    "in_cone",
    "flip_cancel",
    "friction_bleed",
    "omega_norm",
    "mistakes",
)


class SessionActionRecorder:
    """Records ONLY scoped Rocket League vehicle telemetry/actions to JSONL, CSV, and LuaJIT table."""

    def __init__(self, sessions_dir: Path | str, exports_dir: Path | str) -> None:
        self.sessions_dir = Path(sessions_dir)
        self.exports_dir = Path(exports_dir)
        self._lock = threading.RLock()
        self._recording = False
        self._session_id = ""
        self._jsonl_path: Path | None = None
        self._csv_path: Path | None = None
        self._lua_path: Path | None = None
        self._fh = None
        self._ticks_recorded = 0
        self._mistakes_recorded = 0

    @property
    def recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._recording:
                return self.status()
            self.sessions_dir.mkdir(parents=True, exist_ok=True)
            self.exports_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self._session_id = stamp
            candidate = self.sessions_dir / f"rl_session_{stamp}.jsonl"
            suffix = 1
            while candidate.exists():
                self._session_id = f"{stamp}_{suffix}"
                candidate = self.sessions_dir / f"rl_session_{self._session_id}.jsonl"
                suffix += 1
            self._jsonl_path = candidate
            self._csv_path = self.sessions_dir / f"rl_session_{self._session_id}.csv"
            self._lua_path = self.exports_dir / "latest_session_luajit.lua"
            self._fh = self._jsonl_path.open("w", encoding="utf-8", newline="\n")
            self._ticks_recorded = 0
            self._mistakes_recorded = 0
            self._recording = True
            return self.status()

    def record_tick(
        self,
        tel: dict[str, Any],
        raw_actions: dict[str, Any],
        new_events: list[DiagnosticEvent],
    ) -> None:
        with self._lock:
            if not self._recording or self._fh is None:
                return
            mistake_codes = [e.code for e in new_events if e.level in ("MISTAKE", "WARN")]
            self._mistakes_recorded += sum(1 for e in new_events if e.level == "MISTAKE")
            row = {
                "ts": time.strftime("%H:%M:%S"),
                "tick": int(tel.get("tick_index", 0)),
                "dt_ms": round(float(tel.get("dt_ms", 0.0)), 4),
                "source": str(tel.get("source_name", "")),
                "steer": round(float(tel.get("raw_steer", 0.0)), 5),
                "pitch": round(float(tel.get("raw_pitch", 0.0)), 5),
                "roll": round(float(tel.get("raw_roll", 0.0)), 5),
                "throttle": round(float(raw_actions.get("throttle", 0.0)), 4),
                "boost": bool(raw_actions.get("boost", False)),
                "brake": bool(raw_actions.get("brake", False)),
                "jump": bool(raw_actions.get("jump", False)),
                "dodge": bool(raw_actions.get("dodge", False)),
                "speed_uu": round(float(tel.get("speed_uu", 0.0)), 2),
                "boost_amt": round(float(tel.get("rl_boost_amount", 100.0)), 2),
                "boost_wasted": round(float(tel.get("rl_boost_wasted", 0.0)), 3),
                "cone_deg": round(float(tel.get("speedflip_angle_deg", 0.0)), 2),
                "in_cone": bool(tel.get("speedflip_in_cone", False)),
                "flip_cancel": bool(tel.get("rl_flip_cancel", False)),
                "friction_bleed": bool(tel.get("friction_bleed", False)),
                "omega_norm": round(float(tel.get("rl_omega_norm", 0.0)), 4),
                "mistakes": mistake_codes,
            }
            self._fh.write(json.dumps(row, separators=(",", ":")) + "\n")
            self._ticks_recorded += 1
            if (self._ticks_recorded % 60) == 0:
                self._fh.flush()

    def stop(self, diag_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            if not self._recording:
                return self.status()
            self._recording = False
            if self._fh is not None:
                try:
                    self._fh.flush()
                    self._fh.close()
                except OSError:
                    pass
                self._fh = None

            jsonl_path = self._jsonl_path
            csv_path = self._csv_path
            lua_path = self._lua_path
            session_id = self._session_id
            ticks = self._ticks_recorded
            mistakes = self._mistakes_recorded

            if jsonl_path is not None and csv_path is not None and jsonl_path.is_file():
                with jsonl_path.open("r", encoding="utf-8") as src, csv_path.open(
                    "w", encoding="utf-8", newline=""
                ) as dst:
                    writer = csv.DictWriter(dst, fieldnames=list(CSV_COLUMNS))
                    writer.writeheader()
                    for line in src:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            item = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(item.get("mistakes"), list):
                            item["mistakes"] = "|".join(str(x) for x in item["mistakes"])
                        writer.writerow({k: item.get(k, "") for k in CSV_COLUMNS})

            if lua_path is not None:
                diag = diag_snapshot or {}
                cone_hits = int(diag.get("cone_hits", 0))
                cone_misses = int(diag.get("cone_misses", 0))
                recent = list(diag.get("events", []))[-25:]
                ev_lines = []
                for ev in recent:
                    ev_lines.append(
                        "        { ts = \""
                        + _lua_escape(ev.get("ts", ""))
                        + "\", level = \""
                        + _lua_escape(ev.get("level", ""))
                        + "\", code = \""
                        + _lua_escape(ev.get("code", ""))
                        + "\", message = \""
                        + _lua_escape(ev.get("message", ""))
                        + "\", fix = \""
                        + _lua_escape(ev.get("fix", ""))
                        + "\" },"
                    )
                lua_text = "\n".join(
                    [
                        "-- Auto-generated by RL Delta-Curve Lab v2.2.1 (scoped RL action session export)",
                        "-- Pure portable Lua 5.1 / LuaJIT / 5.4 table (zero FFI, zero OS hooks)",
                        "return {",
                        f'    session_id = "{_lua_escape(session_id)}",',
                        f"    ticks = {ticks},",
                        f"    mistakes = {mistakes},",
                        f"    cone_hits = {cone_hits},",
                        f"    cone_misses = {cone_misses},",
                        f'    jsonl_path = "{_lua_escape(str(jsonl_path or ""))}",',
                        f'    csv_path = "{_lua_escape(str(csv_path or ""))}",',
                        "    recent_events = {",
                        *ev_lines,
                        "    },",
                        "}",
                        "",
                    ]
                )
                self.exports_dir.mkdir(parents=True, exist_ok=True)
                lua_path.write_text(lua_text, encoding="ascii")

            return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "recording": self._recording,
                "session_id": self._session_id,
                "ticks_recorded": self._ticks_recorded,
                "mistakes_recorded": self._mistakes_recorded,
                "jsonl_path": str(self._jsonl_path) if self._jsonl_path else "",
                "csv_path": str(self._csv_path) if self._csv_path else "",
                "lua_report_path": str(self._lua_path) if self._lua_path else "",
            }

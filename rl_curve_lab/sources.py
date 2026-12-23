"""Passive read-only input sources (XInput reader, maneuver simulator, Launch.log watcher)."""

from __future__ import annotations

from collections import deque
import ctypes
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import sys

from .curves import clamp

MANEUVER_PRESETS: tuple[str, ...] = (
    "speedflip",
    "supersonic_drift",
    "micro_dribble",
    "half_flip",
    "full_sweep",
)

MAP_LOAD_RE = re.compile(r"(?:LoadMap:|Open\s+map:|Browse:|Current\s+map:?)\s*([A-Za-z0-9_]+_P)\b", re.IGNORECASE)
MAP_TOKEN_RE = re.compile(r"\b([A-Za-z0-9_]+_P)\b")


@dataclass(frozen=True)
class RawSample:
    """Normalized passive input sample in [-1.0, +1.0] plus vehicle speed (uu/s) & RL action flags."""

    steer: float
    pitch: float
    roll: float
    speed_uu: float
    source_name: str
    throttle: float = 1.0
    boost: bool = False
    brake: bool = False
    jump: bool = False
    dodge: bool = False
    airborne: bool = False
    speed_is_integrated: bool = False


class _XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_uint16),
        ("bLeftTrigger", ctypes.c_uint8),
        ("bRightTrigger", ctypes.c_uint8),
        ("sThumbLX", ctypes.c_int16),
        ("sThumbLY", ctypes.c_int16),
        ("sThumbRX", ctypes.c_int16),
        ("sThumbRY", ctypes.c_int16),
    ]


class _XINPUT_STATE(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", ctypes.c_uint32),
        ("Gamepad", _XINPUT_GAMEPAD),
    ]


def _normalize_thumb(raw_val: int) -> float:
    if raw_val >= 0:
        return clamp(raw_val / 32767.0, 0.0, 1.0)
    return clamp(raw_val / 32768.0, -1.0, 0.0)


class XInputReader:
    """Strictly read-only Windows XInput controller reader (never injects input)."""

    def __init__(self, controller_index: int = 0) -> None:
        self._index = int(controller_index)
        self._dll = None
        self._dll_name = ""
        self._available = False
        self._connected = False
        if sys.platform == "win32":
            for candidate in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
                try:
                    dll = ctypes.WinDLL(candidate)
                    dll.XInputGetState.argtypes = [ctypes.c_uint32, ctypes.POINTER(_XINPUT_STATE)]
                    dll.XInputGetState.restype = ctypes.c_uint32
                    self._dll = dll
                    self._dll_name = candidate
                    self._available = True
                    break
                except OSError:
                    continue

    @property
    def available(self) -> bool:
        return self._available

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def dll_name(self) -> str:
        return self._dll_name

    def poll(self) -> RawSample | None:
        """Poll controller 0 passively; return None if unavailable or disconnected."""
        if not self._available or self._dll is None:
            self._connected = False
            return None
        state = _XINPUT_STATE()
        res = self._dll.XInputGetState(self._index, ctypes.byref(state))
        if res != 0:
            self._connected = False
            return None
        self._connected = True
        gp = state.Gamepad
        steer = _normalize_thumb(gp.sThumbLX)
        pitch = _normalize_thumb(gp.sThumbLY)
        # Right stick X used passively as air-roll indicator for diagnostics
        roll = _normalize_thumb(gp.sThumbRX)
        rt = gp.bRightTrigger / 255.0
        lt = gp.bLeftTrigger / 255.0
        throttle = rt - lt
        brake = gp.bLeftTrigger > 25
        jump = bool(gp.wButtons & 0x1000)  # XINPUT_GAMEPAD_A
        boost = bool(gp.wButtons & 0x2000 or gp.wButtons & 0x0200)  # B / RB
        return RawSample(
            steer=steer,
            pitch=pitch,
            roll=roll,
            speed_uu=0.0,
            source_name=f"xinput:{self._dll_name}",
            throttle=clamp(throttle, -1.0, 1.0),
            boost=boost,
            brake=brake,
            jump=jump,
            dodge=False,
            airborne=False,
            speed_is_integrated=True,
        )


class TAInputKbmReader:
    """Strictly scoped read-only reader for TAInput.ini-mapped Rocket League gameplay controls ONLY."""

    def __init__(self, pc_bindings: dict[str, list[str]] | None = None) -> None:
        from .tainput_sync import DEFAULT_RL_PC_BINDINGS, UE3_KEY_TO_VK

        self._vk_map = UE3_KEY_TO_VK
        self._bindings: dict[str, list[int]] = {}
        self._user32 = None
        self._available = False
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
                user32.GetAsyncKeyState.restype = ctypes.c_short
                self._user32 = user32
                self._available = True
            except Exception:
                self._available = False
        self.update_bindings(pc_bindings or DEFAULT_RL_PC_BINDINGS)

    @property
    def available(self) -> bool:
        return self._available

    def update_bindings(self, pc_bindings: dict[str, list[str]]) -> None:
        from .tainput_sync import DEFAULT_RL_PC_BINDINGS

        merged: dict[str, list[str]] = {k: list(v) for k, v in DEFAULT_RL_PC_BINDINGS.items()}
        for action, keys in pc_bindings.items():
            if keys:
                merged[action] = list(keys)

        vk_bindings: dict[str, list[int]] = {}
        for action, keys in merged.items():
            codes: list[int] = []
            for key_name in keys:
                vk = self._vk_map.get(key_name)
                if vk is not None and vk not in codes:
                    codes.append(vk)
            if codes:
                vk_bindings[action] = codes
        self._bindings = vk_bindings

    def _is_action_down(self, action: str) -> bool:
        if not self._available or self._user32 is None:
            return False
        for vk in self._bindings.get(action, ()):
            if self._user32.GetAsyncKeyState(vk) & 0x8000:
                return True
        return False

    def poll(self) -> RawSample | None:
        """Poll ONLY mapped RL vehicle actions (zero hooks, zero SendInput, zero text logging)."""
        if not self._available:
            return None
        fwd = self._is_action_down("ThrottleForward")
        rev = self._is_action_down("ThrottleReverse")
        right = self._is_action_down("SteerRight")
        left = self._is_action_down("SteerLeft")
        pitch_up = self._is_action_down("PitchUp")
        pitch_down = self._is_action_down("PitchDown")
        roll_r = self._is_action_down("RollRight")
        roll_l = self._is_action_down("RollLeft")
        boost = self._is_action_down("Boost")
        jump = self._is_action_down("Jump")
        brake = self._is_action_down("Handbrake") or rev

        throttle = (1.0 if fwd else 0.0) - (1.0 if rev else 0.0)
        steer = (1.0 if right else 0.0) - (1.0 if left else 0.0)
        pitch = (1.0 if pitch_down else 0.0) - (1.0 if pitch_up else 0.0)
        roll = (1.0 if roll_r else 0.0) - (1.0 if roll_l else 0.0)
        return RawSample(
            steer=steer,
            pitch=pitch,
            roll=roll,
            speed_uu=0.0,
            source_name="kbm:tainput",
            throttle=throttle,
            boost=boost,
            brake=brake,
            jump=jump,
            dodge=False,
            airborne=False,
            speed_is_integrated=True,
        )


class ManeuverSimulator:
    """Deterministic continuous Rocket League maneuver waveform generator (explicit sim mode only)."""

    def __init__(self, preset: str = "speedflip") -> None:
        self._preset = preset if preset in MANEUVER_PRESETS else "speedflip"

    @property
    def preset(self) -> str:
        return self._preset

    @preset.setter
    def preset(self, value: str) -> None:
        if value not in MANEUVER_PRESETS:
            raise ValueError(f"Unknown maneuver preset: {value!r}")
        self._preset = value

    def sample(self, elapsed_s: float) -> RawSample:
        t = float(elapsed_s)
        if self._preset == "speedflip":
            phase = t % 2.0
            if phase < 0.25:
                u = phase / 0.25
                steer = -0.35 * math.sin(u * math.pi)
                pitch = 0.25
                roll = 0.0
                speed = 1150.0 + 900.0 * u
                return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:speedflip", throttle=1.0, boost=True, jump=False, dodge=False, airborne=False)
            elif phase < 0.50:
                u = (phase - 0.25) / 0.25
                steer = 0.57 * math.sin(u * math.pi * 0.5)
                pitch = 0.82 * math.sin(u * math.pi * 0.5)
                roll = 0.08 * math.sin(u * math.pi)
                speed = 1480.0 + 420.0 * u
                return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:speedflip", throttle=1.0, boost=True, jump=True, dodge=(phase >= 0.30), airborne=True)
            elif phase < 1.15:
                u = (phase - 0.50) / 0.65
                steer = 0.57 * (1.0 - u) + 0.12 * math.sin(u * math.pi)
                pitch = -0.95 * math.sin(min(1.0, u * 1.4) * math.pi * 0.5)
                roll = 0.42 * math.sin(u * math.pi)
                speed = 1900.0 + 380.0 * u
                return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:speedflip", throttle=1.0, boost=True, jump=False, dodge=False, airborne=True)
            else:
                u = (phase - 1.15) / 0.85
                steer = 0.18 * math.sin(u * 2.0 * math.pi) * (1.0 - u)
                pitch = 0.15 * (1.0 - u)
                roll = 0.10 * (1.0 - u) * math.cos(u * 2.0 * math.pi)
                speed = 2280.0 - 220.0 * u
                return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:speedflip", throttle=1.0, boost=False, jump=False, dodge=False, airborne=False)

        if self._preset == "supersonic_drift":
            steer = 0.92 * math.sin(t * 1.8)
            pitch = 0.10 * math.cos(t * 0.9)
            roll = 0.05 * math.sin(t * 3.1)
            speed = 2235.0 + 60.0 * math.sin(t * 1.1)
            return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:supersonic_drift", throttle=1.0, boost=True, brake=False, airborne=False)

        if self._preset == "micro_dribble":
            steer = 0.24 * math.sin(t * 2.6) + 0.07 * math.sin(t * 7.3)
            pitch = 0.18 * math.cos(t * 1.9)
            roll = 0.0
            speed = 820.0 + 260.0 * math.sin(t * 0.8)
            return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:micro_dribble", throttle=0.65, boost=False, airborne=False)

        if self._preset == "half_flip":
            phase = t % 2.2
            if phase < 0.35:
                return RawSample(0.0, -0.98, 0.0, 700.0, "sim:half_flip", throttle=-1.0, boost=False, jump=True, dodge=(phase >= 0.08), airborne=True)
            elif phase < 0.95:
                u = (phase - 0.35) / 0.60
                steer = 0.15 * math.sin(u * math.pi)
                pitch = 0.98 * math.sin(u * math.pi)
                roll = 0.95 * math.sin(u * math.pi)
                speed = 900.0 + 600.0 * u
                return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:half_flip", throttle=1.0, boost=True, jump=False, dodge=False, airborne=True)
            else:
                u = (phase - 0.95) / 1.25
                steer = 0.08 * math.sin(u * 2.0 * math.pi) * (1.0 - u)
                speed = 1500.0 + 650.0 * u
                return RawSample(clamp(steer, -1.0, 1.0), 0.0, 0.0, clamp(speed, 0.0, 2300.0), "sim:half_flip", throttle=1.0, boost=False, jump=False, dodge=False, airborne=False)

        # full_sweep
        steer = math.sin(t * 1.7)
        pitch = math.cos(t * 1.1)
        roll = 0.35 * math.sin(t * 2.3)
        speed = 1150.0 + 1100.0 * (0.5 + 0.5 * math.sin(t * 0.55))
        return RawSample(clamp(steer, -1.0, 1.0), clamp(pitch, -1.0, 1.0), clamp(roll, -1.0, 1.0), clamp(speed, 0.0, 2300.0), "sim:full_sweep", throttle=1.0, boost=(speed > 1400.0), airborne=False)


def default_rocket_league_log_path() -> Path:
    """Return the standard Rocket League Launch.log path for the current user."""
    user_profile = os.environ.get("USERPROFILE") or str(Path.home())
    return Path(user_profile) / "Documents" / "My Games" / "Rocket League" / "TAGame" / "Logs" / "Launch.log"


class LaunchLogWatcher:
    """Passive read-only byte-offset tailer for Rocket League Launch.log."""

    def __init__(self, log_path: Path | str | None = None, max_events: int = 10) -> None:
        self.log_path = Path(log_path) if log_path else default_rocket_league_log_path()
        self._offset = 0
        self._map_name = "Unknown"
        self._match_state = "WAITING"
        self._exists = False
        self._events: deque[str] = deque(maxlen=max(1, int(max_events)))
        self._bytes_read_total = 0

    @property
    def map_name(self) -> str:
        return self._map_name

    @property
    def match_state(self) -> str:
        return self._match_state

    def poll(self) -> dict:
        """Read any newly appended log bytes without modifying the file."""
        if not self.log_path.is_file():
            self._exists = False
            self._offset = 0
            return self.status()

        self._exists = True
        try:
            size = self.log_path.stat().st_size
            # Detect truncation or log rotation
            if size < self._offset:
                self._offset = 0
                self._events.append("[log rotated/truncated -> offset reset]")
            if size > self._offset:
                with self.log_path.open("rb") as fh:
                    fh.seek(self._offset)
                    chunk = fh.read()
                self._offset += len(chunk)
                self._bytes_read_total += len(chunk)
                text = chunk.decode("utf-8", errors="replace")
                for raw_line in text.splitlines():
                    line = raw_line.strip()
                    if line:
                        self._parse_line(line)
        except OSError:
            pass
        return self.status()

    def _parse_line(self, line: str) -> None:
        low = line.lower()
        match = MAP_LOAD_RE.search(line)
        if not match and ("map" in low or "stadium" in low or "park" in low or "arena" in low):
            match = MAP_TOKEN_RE.search(line)
        if match:
            found = match.group(1)
            self._map_name = found
            if "menu" in found.lower():
                self._match_state = "MENU"
            elif "freeplay" in low or "training" in low:
                self._match_state = "TRAINING"
            else:
                self._match_state = "IN_MATCH"
            self._events.append(f"MAP -> {found} ({self._match_state})")
            return

        if "match ended" in low or "leave match" in low or "returned to main menu" in low:
            self._match_state = "MENU"
            self._events.append(line[:120])
        elif "match started" in low or "game started" in low or "begin match" in low:
            self._match_state = "IN_MATCH"
            self._events.append(line[:120])
        elif "freeplay" in low or "training" in low:
            self._match_state = "TRAINING"
            self._events.append(line[:120])

    def status(self) -> dict:
        return {
            "path": str(self.log_path),
            "exists": self._exists,
            "offset": self._offset,
            "bytes_read_total": self._bytes_read_total,
            "map_name": self._map_name,
            "match_state": self._match_state,
            "recent_events": list(self._events),
        }

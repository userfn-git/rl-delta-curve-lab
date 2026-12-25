"""Strictly read-only TAInput.ini synchronizer & pro-player JSON profile loader."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from .curves import CurveConfig

# Standard Rocket League UE3 key name -> Win32 Virtual-Key code mapping (read-only gameplay actions only)
UE3_KEY_TO_VK: dict[str, int] = {
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    "Zero": 0x30,
    "One": 0x31,
    "Two": 0x32,
    "Three": 0x33,
    "Four": 0x34,
    "Five": 0x35,
    "Six": 0x36,
    "Seven": 0x37,
    "Eight": 0x38,
    "Nine": 0x39,
    "SpaceBar": 0x20,
    "LeftShift": 0xA0,
    "RightShift": 0xA1,
    "LeftControl": 0xA2,
    "RightControl": 0xA3,
    "LeftAlt": 0xA4,
    "RightAlt": 0xA5,
    "Tab": 0x09,
    "Enter": 0x0D,
    "Escape": 0x1B,
    "BackSpace": 0x08,
    "Up": 0x26,
    "Down": 0x28,
    "Left": 0x25,
    "Right": 0x27,
    "LeftMouseButton": 0x01,
    "RightMouseButton": 0x02,
    "MiddleMouseButton": 0x04,
    "ThumbMouseButton": 0x05,
    "ThumbMouseButton2": 0x06,
    "CapsLock": 0x14,
}

# Standard fallback KBM bindings when no custom TAInput.ini exists yet
DEFAULT_RL_PC_BINDINGS: dict[str, list[str]] = {
    "ThrottleForward": ["W"],
    "ThrottleReverse": ["S"],
    "SteerRight": ["D"],
    "SteerLeft": ["A"],
    "PitchUp": ["S"],
    "PitchDown": ["W"],
    "RollRight": ["E"],
    "RollLeft": ["Q"],
    "AirRoll": ["LeftShift"],
    "Handbrake": ["LeftShift"],
    "Boost": ["LeftMouseButton"],
    "Jump": ["RightMouseButton"],
}

_KV_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.+?)\s*$")
_TUPLE_ACTION_RE = re.compile(r'Action\s*=\s*"([^"]+)"', re.IGNORECASE)
_TUPLE_KEY_RE = re.compile(r'Key\s*=\s*"([^"]+)"', re.IGNORECASE)
_TUPLE_DZ_RE = re.compile(r"DeadZone\s*=\s*([-+]?[0-9]*\.?[0-9]+)", re.IGNORECASE)
_TUPLE_SPEED_RE = re.compile(r"(?:Speed|Scale)\s*=\s*([-+]?[0-9]*\.?[0-9]+)", re.IGNORECASE)
_TUPLE_CMD_RE = re.compile(r'Command\s*=\s*"([^"]+)"', re.IGNORECASE)


def discover_tainput_path(custom_path: Path | str | None = None) -> Path | None:
    """Locate Rocket League TAInput.ini read-only (custom path -> Documents -> OneDrive Documents)."""
    if custom_path:
        p = Path(custom_path).expanduser()
        return p

    candidates: list[Path] = []
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        candidates.append(Path(user_profile) / "Documents" / "My Games" / "Rocket League" / "TAGame" / "Config" / "TAInput.ini")
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        candidates.append(Path(onedrive) / "Documents" / "My Games" / "Rocket League" / "TAGame" / "Config" / "TAInput.ini")
    candidates.append(Path.home() / "Documents" / "My Games" / "Rocket League" / "TAGame" / "Config" / "TAInput.ini")

    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0] if candidates else None


@dataclass
class TAInputProfile:
    """Parsed read-only snapshot of Rocket League TAInput.ini settings and bindings."""

    source_path: str = ""
    exists: bool = False
    sha256: str = ""
    gamepad_deadzone: float | None = None
    dodge_deadzone: float | None = None
    steering_sensitivity: float | None = None
    aerial_sensitivity: float | None = None
    keyboard_input_accel_s: float | None = None
    keyboard_aerial_safety: bool | None = None
    axis_deadzones: dict[str, float] = field(default_factory=dict)
    axis_speeds: dict[str, float] = field(default_factory=dict)
    pc_bindings: dict[str, list[str]] = field(default_factory=dict)
    gamepad_bindings: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_float(raw: str) -> float | None:
    try:
        return float(raw.strip().strip('"'))
    except ValueError:
        return None


def _parse_bool(raw: str) -> bool | None:
    low = raw.strip().strip('"').lower()
    if low in ("true", "1", "yes"):
        return True
    if low in ("false", "0", "no"):
        return False
    return None


def _record_binding(target: dict[str, list[str]], action: str, key: str) -> None:
    lst = target.setdefault(action, [])
    if key not in lst:
        lst.append(key)


def parse_tainput_text(text: str, source_path: str = "") -> TAInputProfile:
    """Parse Rocket League TAInput.ini text into a structured TAInputProfile."""
    prof = TAInputProfile(
        source_path=source_path,
        exists=True,
        sha256=hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest(),
    )
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";") or line.startswith("#") or line.startswith("//"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue

        m = _KV_RE.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        low_key = key.lower()

        # Scalar sensitivity / deadzone / KBM properties
        if section in ("tagame.playerinput_ta", "engine.playerinput", ""):
            if low_key == "gamepaddeadzone":
                fv = _parse_float(val)
                if fv is not None:
                    prof.gamepad_deadzone = fv
                continue
            if low_key in ("dodgeinputthreshold", "gamepaddodgedeadzone"):
                fv = _parse_float(val)
                if fv is not None:
                    prof.dodge_deadzone = fv
                continue
            if low_key == "steeringsensitivity":
                fv = _parse_float(val)
                if fv is not None:
                    prof.steering_sensitivity = fv
                continue
            if low_key == "aerialsensitivity":
                fv = _parse_float(val)
                if fv is not None:
                    prof.aerial_sensitivity = fv
                continue
            if low_key == "keyboardinputaccelerationtime":
                fv = _parse_float(val)
                if fv is not None:
                    prof.keyboard_input_accel_s = fv
                continue
            if low_key == "keyboardaerialsafety":
                bv = _parse_bool(val)
                if bv is not None:
                    prof.keyboard_aerial_safety = bv
                continue

        # Parse PCBindings / GamepadBindings / Bindings tuples
        if low_key in ("pcbindings", "gamepadbindings", "bindings"):
            m_act = _TUPLE_ACTION_RE.search(val)
            m_key = _TUPLE_KEY_RE.search(val)
            m_dz = _TUPLE_DZ_RE.search(val)
            m_spd = _TUPLE_SPEED_RE.search(val)
            m_cmd = _TUPLE_CMD_RE.search(val)

            if m_act and m_key:
                act_name = m_act.group(1).strip()
                key_name = m_key.group(1).strip()
                if low_key == "pcbindings":
                    _record_binding(prof.pc_bindings, act_name, key_name)
                elif low_key == "gamepadbindings":
                    _record_binding(prof.gamepad_bindings, act_name, key_name)
                else:
                    if key_name.startswith("XboxTypeS_"):
                        _record_binding(prof.gamepad_bindings, act_name, key_name)
                    else:
                        _record_binding(prof.pc_bindings, act_name, key_name)

                if m_dz:
                    dzv = _parse_float(m_dz.group(1))
                    if dzv is not None:
                        prof.axis_deadzones[act_name] = dzv
                if m_spd:
                    spv = _parse_float(m_spd.group(1))
                    if spv is not None:
                        prof.axis_speeds[act_name] = spv
            elif m_cmd and m_key:
                cmd_name = m_cmd.group(1).strip()
                if m_dz:
                    dzv = _parse_float(m_dz.group(1))
                    if dzv is not None:
                        prof.axis_deadzones[cmd_name] = dzv
                if m_spd:
                    spv = _parse_float(m_spd.group(1))
                    if spv is not None:
                        prof.axis_speeds[cmd_name] = spv

    return prof


def load_pro_profile_json(path: Path | str) -> dict[str, Any]:
    """Load a user-supplied JSON pro-player settings profile (zero fabricated defaults)."""
    p = Path(path).expanduser()
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Pro profile JSON must be an object")

    patch: dict[str, Any] = {}
    key_map = {
        "deadzone": "deadzone",
        "controller_deadzone": "deadzone",
        "dodge_deadzone": "dodge_deadzone",
        "deadzone_shape": "deadzone_shape",
        "steering_sensitivity": "sensitivity",
        "sensitivity": "sensitivity",
        "curve": "family",
        "family": "family",
        "exponent": "exponent",
        "exp_k": "exp_k",
        "speed_coupling": "speed_coupling",
        "tau_ms": "tau_ms",
    }
    for src_key, dst_key in key_map.items():
        if src_key in raw and raw[src_key] is not None:
            patch[dst_key] = raw[src_key]

    return {
        "player_name": str(raw.get("player_name") or p.stem),
        "source": str(raw.get("source") or str(p)),
        "notes": str(raw.get("notes") or ""),
        "aerial_sensitivity": raw.get("aerial_sensitivity"),
        "steering_sensitivity": raw.get("steering_sensitivity"),
        "patch": patch,
    }


def profile_to_curve_patch(profile: TAInputProfile) -> dict[str, Any]:
    """Convert non-None real TAInput.ini values into a CurveConfig / tau_ms update patch."""
    patch: dict[str, Any] = {}
    if profile.gamepad_deadzone is not None:
        patch["deadzone"] = profile.gamepad_deadzone
    if profile.dodge_deadzone is not None:
        patch["dodge_deadzone"] = profile.dodge_deadzone
    if profile.steering_sensitivity is not None:
        patch["sensitivity"] = profile.steering_sensitivity
    if profile.keyboard_input_accel_s is not None:
        patch["tau_ms"] = max(0.0, profile.keyboard_input_accel_s * 1000.0)
    return patch


def export_sync_snippet(
    cfg: CurveConfig,
    tau_ms: float,
    profile: TAInputProfile | None,
    out_dir: Path | str,
) -> Path:
    """Write a reviewable TAInput_sync_snippet.ini inside our own exports/ dir (never touches game files)."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / "TAInput_sync_snippet.ini"

    cur_dz = f"{profile.gamepad_deadzone:.4f}" if (profile and profile.gamepad_deadzone is not None) else "not-found"
    cur_dodge = f"{profile.dodge_deadzone:.4f}" if (profile and profile.dodge_deadzone is not None) else "not-found"
    cur_steer = f"{profile.steering_sensitivity:.4f}" if (profile and profile.steering_sensitivity is not None) else "not-found"
    cur_air = f"{profile.aerial_sensitivity:.4f}" if (profile and profile.aerial_sensitivity is not None) else "not-found"
    cur_kbm = f"{profile.keyboard_input_accel_s:.4f}" if (profile and profile.keyboard_input_accel_s is not None) else "not-found"
    src_path = profile.source_path if profile else "none"
    src_status = "SYNCED" if (profile and profile.exists) else "NOT FOUND"

    lines = [
        "; RL Delta-Curve Lab v2.2.1 - Reviewable TAInput.ini Comparison Snippet",
        "; READ-ONLY SOURCE: This tool NEVER modifies Rocket League's TAInput.ini directly.",
        f"; Source Path  : {src_path} ({src_status})",
        f"; Active Curve : {cfg.family} (exp={cfg.exponent:.3f}, exp_k={cfg.exp_k:.3f}, speed_coupling={cfg.speed_coupling:.3f})",
        f"; Current Game Values -> Deadzone={cur_dz}, DodgeDZ={cur_dodge}, SteerSens={cur_steer}, AirSens={cur_air}, KbmAccelS={cur_kbm}",
        "",
        "[TAGame.PlayerInput_TA]",
        f"GamepadDeadzone={cfg.deadzone:.4f}",
        f"DodgeInputThreshold={cfg.dodge_deadzone:.4f}",
        f"SteeringSensitivity={cfg.sensitivity:.4f}",
        f"AerialSensitivity={profile.aerial_sensitivity:.4f}" if (profile and profile.aerial_sensitivity is not None) else "; AerialSensitivity=(unchanged)",
        f"KeyboardInputAccelerationTime={max(0.0, tau_ms / 1000.0):.4f}",
        "",
    ]
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


class TAInputSyncWatcher:
    """Strictly read-only watcher that detects changes to TAInput.ini by mtime & SHA-256."""

    def __init__(self, custom_path: Path | str | None = None) -> None:
        self.path: Path | None = discover_tainput_path(custom_path)
        self._last_sig: tuple[int, int] | None = None
        self._last_sha256: str = ""
        self._profile: TAInputProfile | None = None
        self._sync_count = 0

    @property
    def profile(self) -> TAInputProfile | None:
        return self._profile

    def poll(self) -> tuple[bool, TAInputProfile | None]:
        """Poll TAInput.ini read-only; returns (changed, profile)."""
        if self.path is None or not self.path.is_file():
            changed = self._profile is not None and self._profile.exists
            self._last_sig = None
            self._last_sha256 = ""
            if self._profile is None or self._profile.exists:
                self._profile = TAInputProfile(
                    source_path=str(self.path) if self.path else "",
                    exists=False,
                )
            return (changed, self._profile)

        try:
            st = self.path.stat()
            sig = (int(st.st_mtime_ns), int(st.st_size))
            if self._last_sig == sig and self._profile is not None and self._profile.exists:
                return (False, self._profile)
            raw_text = self.path.read_text(encoding="utf-8", errors="replace")
            digest = hashlib.sha256(raw_text.encode("utf-8", errors="replace")).hexdigest()
            self._last_sig = sig
            if digest == self._last_sha256 and self._profile is not None:
                return (False, self._profile)
            self._last_sha256 = digest
            self._profile = parse_tainput_text(raw_text, source_path=str(self.path))
            self._sync_count += 1
            return (True, self._profile)
        except OSError:
            return (False, self._profile)

    def to_curve_patch(self, profile: TAInputProfile | None = None) -> dict[str, Any]:
        prof = profile if profile is not None else self._profile
        if prof is None or not prof.exists:
            return {}
        return profile_to_curve_patch(prof)

    def status(self) -> dict[str, Any]:
        prof = self._profile
        return {
            "path": str(self.path) if self.path else "",
            "exists": bool(prof.exists) if prof else False,
            "sync_count": self._sync_count,
            "sha256_short": prof.sha256[:12] if (prof and prof.sha256) else "",
            "gamepad_deadzone": prof.gamepad_deadzone if prof else None,
            "dodge_deadzone": prof.dodge_deadzone if prof else None,
            "steering_sensitivity": prof.steering_sensitivity if prof else None,
            "aerial_sensitivity": prof.aerial_sensitivity if prof else None,
            "keyboard_input_accel_s": prof.keyboard_input_accel_s if prof else None,
            "keyboard_aerial_safety": prof.keyboard_aerial_safety if prof else None,
            "pc_bindings": prof.pc_bindings if prof else {},
            "axis_deadzones": prof.axis_deadzones if prof else {},
            "axis_speeds": prof.axis_speeds if prof else {},
        }

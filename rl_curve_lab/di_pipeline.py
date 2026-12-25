"""Safe internal Dependency Injection, middleware hooks, sim-only signal injector, and passive 4-slot binding schema.

Strictly internal to rl-delta-curve-lab: ZERO OS hooks, ZERO process/memory access, ZERO input injection.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable

from .sources import RawSample

VALID_SIGNAL_KINDS: tuple[str, ...] = (
    "none",
    "jitter_pulse",
    "deadzone_drift",
    "speedflip_impulse",
)

QUAD_GESTURE_SLOTS: tuple[str, ...] = (
    "tap",
    "hold",
    "double_tap",
    "modifier_combo",
)


class ServiceContainer:
    """Lightweight typed Dependency Injection registry wiring internal lab subsystems."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._instances: dict[str, Any] = {}
        self._factories: dict[str, Callable[[], Any]] = {}

    def register(self, name: str, instance: Any) -> None:
        with self._lock:
            self._instances[str(name)] = instance

    def register_factory(self, name: str, factory: Callable[[], Any]) -> None:
        with self._lock:
            self._factories[str(name)] = factory

    def has(self, name: str) -> bool:
        with self._lock:
            return name in self._instances or name in self._factories

    def resolve(self, name: str) -> Any:
        with self._lock:
            if name in self._instances:
                return self._instances[name]
            factory = self._factories.get(name)
            if factory is None:
                raise KeyError(f"Service not registered: {name!r}")
            obj = factory()
            self._instances[name] = obj
            return obj

    def list_services(self) -> list[str]:
        with self._lock:
            return sorted(set(self._instances.keys()) | set(self._factories.keys()))


class TelemetryHookPipeline:
    """Exception-isolated internal middleware hook pipeline around DeltaCurveEngine.step()."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._before: list[tuple[str, Callable[[RawSample], RawSample]]] = []
        self._after: list[tuple[str, Callable[[dict[str, Any], list[Any]], None]]] = []
        self._calls_before = 0
        self._calls_after = 0
        self._errors = 0
        self._last_error = ""

    def register_before_step(self, name: str, fn: Callable[[RawSample], RawSample]) -> None:
        with self._lock:
            self._before = [(n, f) for (n, f) in self._before if n != name]
            self._before.append((str(name), fn))

    def register_after_step(self, name: str, fn: Callable[[dict[str, Any], list[Any]], None]) -> None:
        with self._lock:
            self._after = [(n, f) for (n, f) in self._after if n != name]
            self._after.append((str(name), fn))

    def unregister(self, name: str) -> None:
        with self._lock:
            self._before = [(n, f) for (n, f) in self._before if n != name]
            self._after = [(n, f) for (n, f) in self._after if n != name]

    def run_before_step(self, sample: RawSample) -> RawSample:
        with self._lock:
            hooks = list(self._before)
        cur = sample
        for name, fn in hooks:
            try:
                cur = fn(cur)
                self._calls_before += 1
            except Exception as exc:
                with self._lock:
                    self._errors += 1
                    self._last_error = f"before:{name}: {str(exc)[:120]}"
        return cur

    def run_after_step(self, tel_dict: dict[str, Any], events: list[Any]) -> None:
        with self._lock:
            hooks = list(self._after)
        for name, fn in hooks:
            try:
                fn(tel_dict, events)
                self._calls_after += 1
            except Exception as exc:
                with self._lock:
                    self._errors += 1
                    self._last_error = f"after:{name}: {str(exc)[:120]}"

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "before_hooks": [n for n, _ in self._before],
                "after_hooks": [n for n, _ in self._after],
                "calls_before": self._calls_before,
                "calls_after": self._calls_after,
                "errors": self._errors,
                "last_error": self._last_error,
            }


class SyntheticSignalInjector:
    """Offline SIM-MODE-ONLY test signal injector (strictly no-op in live/xinput/kbm)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._kind = "none"
        self._amplitude = 0.25
        self._expires_at = 0.0
        self._injections_applied = 0

    def configure(self, kind: str = "none", amplitude: float = 0.25, duration_s: float = 3.0) -> dict[str, Any]:
        k = str(kind).strip().lower()
        if k not in VALID_SIGNAL_KINDS:
            raise ValueError(f"Unsupported signal kind: {kind!r}")
        amp = max(0.0, min(1.0, float(amplitude)))
        dur = max(0.1, min(60.0, float(duration_s)))
        with self._lock:
            self._kind = k
            self._amplitude = amp
            self._expires_at = 0.0 if k == "none" else (time.monotonic() + dur)
            return self.status()

    def apply(self, sample: RawSample, elapsed_s: float, *, mode: str) -> RawSample:
        """Apply perturbation ONLY when mode == 'sim'; strictly untouched for real hardware."""
        if mode != "sim":
            return sample
        with self._lock:
            kind = self._kind
            if kind == "none":
                return sample
            if self._expires_at > 0.0 and time.monotonic() >= self._expires_at:
                self._kind = "none"
                return sample
            amp = self._amplitude
            self._injections_applied += 1

        s, p, r = sample.steer, sample.pitch, sample.roll
        dodge = sample.dodge
        jump = sample.jump
        if kind == "jitter_pulse":
            pulse = amp * (1.0 if int(elapsed_s * 60.0) % 2 == 0 else -1.0)
            s = max(-1.0, min(1.0, s + pulse))
        elif kind == "deadzone_drift":
            drift = amp * 0.12 * math.sin(elapsed_s * 17.0)
            s = max(-1.0, min(1.0, s + drift))
            p = max(-1.0, min(1.0, p + drift * 0.7))
        elif kind == "speedflip_impulse":
            s = max(-1.0, min(1.0, 0.84 * max(0.4, amp)))
            p = max(-1.0, min(1.0, 0.94 * max(0.4, amp)))
            jump = True
            dodge = True

        return RawSample(
            steer=s,
            pitch=p,
            roll=r,
            speed_uu=sample.speed_uu,
            source_name=f"{sample.source_name}+inj:{kind}",
            throttle=sample.throttle,
            boost=sample.boost,
            brake=sample.brake,
            jump=jump,
            dodge=dodge,
            airborne=sample.airborne,
            speed_is_integrated=sample.speed_is_integrated,
        )

    def status(self) -> dict[str, Any]:
        with self._lock:
            rem = max(0.0, self._expires_at - time.monotonic()) if self._kind != "none" else 0.0
            return {
                "kind": self._kind,
                "amplitude": self._amplitude,
                "remaining_s": round(rem, 2),
                "sim_only": True,
                "injections_applied": self._injections_applied,
            }


class QuadBindingProfile:
    """Strictly passive read-only 4-slot-per-button movement binding schema for training/diagnostics.

    Stores metadata ONLY (tap / hold / double_tap / modifier_combo). Never emits OS or game input.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._bindings: dict[str, dict[str, str]] = {
            "jump_btn": {
                "tap": "first_jump",
                "hold": "high_jump_hold_200ms",
                "double_tap": "fast_aerial_or_dodge",
                "modifier_combo": "directional_speedflip_cone_check",
            },
            "boost_btn": {
                "tap": "feather_boost",
                "hold": "full_boost_991_uu_s2",
                "double_tap": "kickoff_pulse_timing",
                "modifier_combo": "aerial_lift_sync",
            },
            "powerslide_btn": {
                "tap": "landing_recover_tap",
                "hold": "sharp_drift_turn",
                "double_tap": "wavedash_landing_cue",
                "modifier_combo": "free_air_roll_toggle",
            },
            "airroll_btn": {
                "tap": "micro_align_touch",
                "hold": "continuous_air_roll",
                "double_tap": "half_flip_cancel_roll",
                "modifier_combo": "tornado_spin_diagnostic",
            },
        }

    def set_slot(self, button: str, slot: str, label: str) -> dict[str, Any]:
        if slot not in QUAD_GESTURE_SLOTS:
            raise ValueError(f"Unsupported gesture slot: {slot!r}")
        with self._lock:
            entry = self._bindings.setdefault(str(button), {s: "" for s in QUAD_GESTURE_SLOTS})
            entry[slot] = str(label)[:64]
            return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "passive_read_only": True,
                "slots_per_button": list(QUAD_GESTURE_SLOTS),
                "bindings": {k: dict(v) for k, v in self._bindings.items()},
            }

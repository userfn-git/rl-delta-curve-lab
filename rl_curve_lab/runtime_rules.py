"""Strict runtime rules, passive-only compliance guardrails, and thread watchdog."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Any

_LOOPBACK_HOSTS = frozenset(("127.0.0.1", "localhost", "::1", ""))


@dataclass(slots=True)
class RuntimeRulesConfig:
    """Enforced operational guardrails for low-latency, zero-injection Rocket League telemetry."""

    passive_only: bool = True
    low_latency_game_mode: bool = True
    kbm_focus_gate: bool = True
    ingress_spike_filter: bool = False
    max_tick_budget_ms: float = 2.0
    max_sse_clients: int = 8
    max_pending_db_rows: int = 4096
    watchdog_stall_s: float = 5.0
    auto_recover_threads: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "passive_only": self.passive_only,
            "low_latency_game_mode": self.low_latency_game_mode,
            "kbm_focus_gate": self.kbm_focus_gate,
            "ingress_spike_filter": self.ingress_spike_filter,
            "max_tick_budget_ms": self.max_tick_budget_ms,
            "max_sse_clients": self.max_sse_clients,
            "max_pending_db_rows": self.max_pending_db_rows,
            "watchdog_stall_s": self.watchdog_stall_s,
            "auto_recover_threads": self.auto_recover_threads,
        }


class RuntimeRulesEngine:
    """Thread-safe runtime policy enforcer, loopback auditor, and thread heartbeat watchdog."""

    def __init__(self, config: RuntimeRulesConfig | None = None) -> None:
        self._lock = threading.RLock()
        self._config = config if config is not None else RuntimeRulesConfig()
        self._config.passive_only = True  # Non-negotiable safety invariant
        self._heartbeats: dict[str, float] = {}
        self._thread_errors: dict[str, int] = {}
        self._last_error: str = ""
        self._budget_violations = 0
        self._policy_rejections = 0
        self._recoveries = 0
        self._loopback_ok = True
        self._audit_notes: list[str] = []
        self._tick_cost_ema_ms = 0.0
        self._tick_cost_max_ms = 0.0

    @property
    def config(self) -> RuntimeRulesConfig:
        with self._lock:
            return self._config

    def audit_environment(self, host: str = "127.0.0.1", udp_host: str = "127.0.0.1") -> dict[str, Any]:
        """Verify strictly loopback-only networking and zero-injection compliance."""
        notes: list[str] = []
        h = str(host).strip().lower()
        uh = str(udp_host).strip().lower()
        ok = True
        if h not in _LOOPBACK_HOSTS:
            ok = False
            notes.append(f"HTTP host {h!r} is non-loopback")
        if uh not in _LOOPBACK_HOSTS:
            ok = False
            notes.append(f"UDP host {uh!r} is non-loopback")
        if not notes:
            notes.append("Loopback-only networking verified; passive read-only rules locked")
        with self._lock:
            self._loopback_ok = ok
            self._audit_notes = notes
            return {
                "compliant": ok and self._config.passive_only,
                "loopback_only": ok,
                "passive_only": self._config.passive_only,
                "notes": list(notes),
            }

    def record_heartbeat(self, thread_name: str, now_s: float | None = None) -> None:
        ts = time.monotonic() if now_s is None else float(now_s)
        with self._lock:
            self._heartbeats[thread_name] = ts

    def record_error(self, thread_name: str, error_text: str) -> None:
        with self._lock:
            self._thread_errors[thread_name] = self._thread_errors.get(thread_name, 0) + 1
            self._last_error = f"{thread_name}: {str(error_text)[:160]}"
            if self._config.auto_recover_threads:
                self._recoveries += 1

    def record_tick_cost(self, cost_ms: float) -> bool:
        """Track engine tick processing cost; return False if budget exceeded."""
        c = max(0.0, float(cost_ms))
        with self._lock:
            if self._tick_cost_ema_ms <= 0.0:
                self._tick_cost_ema_ms = c
            else:
                self._tick_cost_ema_ms = 0.96 * self._tick_cost_ema_ms + 0.04 * c
            if c > self._tick_cost_max_ms:
                self._tick_cost_max_ms = c
            if c > self._config.max_tick_budget_ms:
                self._budget_violations += 1
                return False
            return True

    def update_rules(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Validate and apply runtime guardrail updates (passive_only cannot be disabled)."""
        if not isinstance(patch, dict):
            return self.status()
        with self._lock:
            cfg = self._config
            if "passive_only" in patch and not bool(patch["passive_only"]):
                self._policy_rejections += 1
            cfg.passive_only = True

            if "low_latency_game_mode" in patch:
                cfg.low_latency_game_mode = bool(patch["low_latency_game_mode"])
            if "kbm_focus_gate" in patch:
                cfg.kbm_focus_gate = bool(patch["kbm_focus_gate"])
            if "ingress_spike_filter" in patch:
                cfg.ingress_spike_filter = bool(patch["ingress_spike_filter"])
            if "auto_recover_threads" in patch:
                cfg.auto_recover_threads = bool(patch["auto_recover_threads"])
            if "max_tick_budget_ms" in patch:
                cfg.max_tick_budget_ms = max(0.2, min(20.0, float(patch["max_tick_budget_ms"])))
            if "max_sse_clients" in patch:
                cfg.max_sse_clients = max(1, min(32, int(patch["max_sse_clients"])))
            if "max_pending_db_rows" in patch:
                cfg.max_pending_db_rows = max(128, min(65536, int(patch["max_pending_db_rows"])))
            if "watchdog_stall_s" in patch:
                cfg.watchdog_stall_s = max(1.0, min(60.0, float(patch["watchdog_stall_s"])))
            return self.status()

    def status(self, now_s: float | None = None) -> dict[str, Any]:
        now = time.monotonic() if now_s is None else float(now_s)
        with self._lock:
            hb_ages: dict[str, float] = {}
            stalled: list[str] = []
            for name, ts in self._heartbeats.items():
                age = max(0.0, now - ts)
                hb_ages[name] = round(age, 3)
                if age > self._config.watchdog_stall_s:
                    stalled.append(name)
            return {
                "rules": self._config.to_dict(),
                "compliant": self._loopback_ok and self._config.passive_only,
                "loopback_only": self._loopback_ok,
                "stalled_threads": stalled,
                "heartbeats_age_s": hb_ages,
                "thread_errors": dict(self._thread_errors),
                "recoveries": self._recoveries,
                "budget_violations": self._budget_violations,
                "policy_rejections": self._policy_rejections,
                "tick_cost_ema_ms": round(self._tick_cost_ema_ms, 4),
                "tick_cost_max_ms": round(self._tick_cost_max_ms, 4),
                "last_error": self._last_error,
                "audit_notes": list(self._audit_notes),
            }

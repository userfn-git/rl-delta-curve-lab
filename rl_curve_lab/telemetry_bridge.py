"""Passive read-only outbound Telemetry Bridge (localhost UDP + atomic JSON state file)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import threading
import time


class TelemetryBridge:
    """Strictly passive outbound publisher: UDP loopback + atomic JSON state snapshot.

    Never injects OS input, never hooks keyboards/mice, and never reads/writes game memory.
    """

    def __init__(
        self,
        state_path: Path | str = "logs/newton_bridge_state.json",
        udp_host: str = "127.0.0.1",
        udp_port: int = 9090,
        min_interval_s: float = 0.05,
        file_interval_s: float = 0.50,
        enabled: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self.state_path = Path(state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        # Restrict outbound UDP strictly to loopback if caller passes empty host
        self.udp_host = udp_host or "127.0.0.1"
        self.udp_port = int(udp_port)
        self.min_interval_s = max(0.0, float(min_interval_s))
        self.file_interval_s = max(self.min_interval_s, float(file_interval_s))
        self.enabled = bool(enabled)

        self._last_emit_s = 0.0
        self._last_file_write_s = 0.0
        self._packets_sent = 0
        self._state_writes = 0
        self._last_event = "INIT"
        self._sock: socket.socket | None = None

        if self.enabled and self.udp_port > 0:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setblocking(False)
                self._sock = sock
            except OSError:
                self._sock = None

    def should_publish(self, force: bool = False) -> bool:
        """Fast lock-protected check so 240 Hz callers skip payload construction when gated."""
        if not self.enabled:
            return False
        if force:
            return True
        now = time.monotonic()
        with self._lock:
            return self._last_emit_s <= 0.0 or (now - self._last_emit_s) >= self.min_interval_s

    def _write_atomic_json(self, raw_bytes: bytes) -> None:
        tmp_path = self.state_path.with_name(f".{self.state_path.name}.tmp.{os.getpid()}")
        with tmp_path.open("wb") as fh:
            fh.write(raw_bytes)
            fh.flush()
        os.replace(tmp_path, self.state_path)
        self._state_writes += 1

    def publish(self, payload: dict, force: bool = False) -> bool:
        """Emit a compact JSON telemetry frame via loopback UDP (20 Hz) and throttled atomic file (2 Hz)."""
        if not self.enabled:
            return False
        now = time.monotonic()
        with self._lock:
            if not force and self._last_emit_s > 0.0 and (now - self._last_emit_s) < self.min_interval_s:
                return False
            self._last_emit_s = now
            self._last_event = str(payload.get("event", "TICK"))
            raw = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")

            if force or self._last_file_write_s <= 0.0 or (now - self._last_file_write_s) >= self.file_interval_s:
                self._last_file_write_s = now
                try:
                    self._write_atomic_json(raw)
                except OSError:
                    pass

            if self._sock is not None and self.udp_port > 0:
                try:
                    self._sock.sendto(raw, (self.udp_host, self.udp_port))
                    self._packets_sent += 1
                except OSError:
                    pass
            return True

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": self.enabled,
                "udp_target": f"{self.udp_host}:{self.udp_port}" if (self.enabled and self.udp_port > 0) else "disabled",
                "state_path": str(self.state_path),
                "min_interval_s": self.min_interval_s,
                "file_interval_s": self.file_interval_s,
                "packets_sent": self._packets_sent,
                "state_writes": self._state_writes,
                "last_event": self._last_event,
            }

    def close(self) -> None:
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None

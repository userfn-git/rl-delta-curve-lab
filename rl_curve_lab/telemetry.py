"""Thread-safe ring buffer and rotating JSONL telemetry logger."""

from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import threading
import time

DEFAULT_MAX_LOG_BYTES = 25 * 1024 * 1024  # 25 MB


class TelemetryRingLogger:
    """In-memory ring buffer paired with a Windows-lock-resilient rotating JSONL writer."""

    def __init__(
        self,
        log_dir: Path | str = "logs",
        filename: str = "delta_telemetry.jsonl",
        ring_size: int = 512,
        max_bytes: int = DEFAULT_MAX_LOG_BYTES,
        flush_every: int = 128,
    ) -> None:
        self._lock = threading.Lock()
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.log_dir / filename
        self.summary_path = self.log_dir / "session_summary.json"
        self._ring: deque[dict] = deque(maxlen=max(16, int(ring_size)))
        self._max_bytes = max(1024, int(max_bytes))
        self._next_rotate_bytes = self._max_bytes
        self._flush_every = max(1, int(flush_every))
        self._pending = 0
        self._written_count = 0
        self._io_errors = 0
        self._rotation_recoveries = 0
        self._fh = self.jsonl_path.open("a", encoding="utf-8")
        try:
            self._current_bytes = int(self._fh.tell())
        except OSError:
            self._current_bytes = 0

    def _rotate_if_needed(self) -> None:
        if self._current_bytes < self._next_rotate_bytes:
            return
        try:
            self._fh.flush()
            self._fh.close()
        except OSError:
            pass

        rotated = self.jsonl_path.with_suffix(".jsonl.1")
        try:
            if rotated.exists():
                rotated.unlink()
            self.jsonl_path.replace(rotated)
            self._fh = self.jsonl_path.open("a", encoding="utf-8")
            self._current_bytes = 0
            self._next_rotate_bytes = self._max_bytes
            return
        except OSError:
            # Windows lock resilience (WinError 32 when antivirus or external reader holds handle):
            # Never leave _fh closed and never crash the 240 Hz telemetry engine thread!
            self._rotation_recoveries += 1
            try:
                self._fh = self.jsonl_path.open("w", encoding="utf-8")
                self._current_bytes = 0
                self._next_rotate_bytes = self._max_bytes
            except OSError:
                try:
                    self._fh = self.jsonl_path.open("a", encoding="utf-8")
                    self._next_rotate_bytes = self._current_bytes + max(65536, self._max_bytes // 4)
                except OSError:
                    self._io_errors += 1

    def record(self, sample: dict) -> None:
        """Append a telemetry dict to the ring buffer and JSONL log."""
        line = json.dumps(sample, separators=(",", ":")) + "\n"
        line_bytes = len(line.encode("utf-8"))
        with self._lock:
            self._ring.append(sample)
            try:
                if self._fh.closed:
                    self._fh = self.jsonl_path.open("a", encoding="utf-8")
                self._rotate_if_needed()
                if not self._fh.closed:
                    self._fh.write(line)
                    self._current_bytes += line_bytes
                    self._written_count += 1
                    self._pending += 1
                    if self._pending >= self._flush_every:
                        self._fh.flush()
                        self._pending = 0
            except OSError:
                self._io_errors += 1

    def recent(self, limit: int = 64) -> list[dict]:
        with self._lock:
            if limit <= 0 or limit >= len(self._ring):
                return list(self._ring)
            return list(self._ring)[-limit:]

    @property
    def written_count(self) -> int:
        with self._lock:
            return self._written_count

    @property
    def io_errors(self) -> int:
        with self._lock:
            return self._io_errors

    @property
    def rotation_recoveries(self) -> int:
        with self._lock:
            return self._rotation_recoveries

    def write_summary(self, summary: dict) -> Path:
        payload = {
            **summary,
            "generated_at_unix": time.time(),
            "jsonl_path": str(self.jsonl_path),
            "jsonl_records_written": self.written_count,
            "jsonl_io_errors": self.io_errors,
            "jsonl_rotation_recoveries": self.rotation_recoveries,
        }
        self.summary_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return self.summary_path

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                try:
                    self._fh.flush()
                    self._fh.close()
                except OSError:
                    pass
                self._pending = 0

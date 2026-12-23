"""Thread-safe ring buffer and rotating JSONL telemetry logger."""

from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import threading
import time

DEFAULT_MAX_LOG_BYTES = 10 * 1024 * 1024  # 10 MB


class TelemetryRingLogger:
    """In-memory ring buffer paired with a rotating buffered JSONL file writer."""

    def __init__(
        self,
        log_dir: Path | str = "logs",
        filename: str = "delta_telemetry.jsonl",
        ring_size: int = 512,
        max_bytes: int = DEFAULT_MAX_LOG_BYTES,
        flush_every: int = 32,
    ) -> None:
        self._lock = threading.Lock()
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.log_dir / filename
        self.summary_path = self.log_dir / "session_summary.json"
        self._ring: deque[dict] = deque(maxlen=max(16, int(ring_size)))
        self._max_bytes = max(1024, int(max_bytes))
        self._flush_every = max(1, int(flush_every))
        self._pending = 0
        self._written_count = 0
        self._fh = self.jsonl_path.open("a", encoding="utf-8")

    def _rotate_if_needed(self) -> None:
        if self._fh.tell() < self._max_bytes:
            return
        self._fh.flush()
        self._fh.close()
        rotated = self.jsonl_path.with_suffix(".jsonl.1")
        if rotated.exists():
            rotated.unlink()
        self.jsonl_path.replace(rotated)
        self._fh = self.jsonl_path.open("a", encoding="utf-8")

    def record(self, sample: dict) -> None:
        """Append a telemetry dict to the ring buffer and JSONL log."""
        line = json.dumps(sample, separators=(",", ":")) + "\n"
        with self._lock:
            self._ring.append(sample)
            self._rotate_if_needed()
            self._fh.write(line)
            self._written_count += 1
            self._pending += 1
            if self._pending >= self._flush_every:
                self._fh.flush()
                self._pending = 0

    def recent(self, limit: int = 64) -> list[dict]:
        with self._lock:
            if limit <= 0 or limit >= len(self._ring):
                return list(self._ring)
            return list(self._ring)[-limit:]

    @property
    def written_count(self) -> int:
        with self._lock:
            return self._written_count

    def write_summary(self, summary: dict) -> Path:
        payload = {
            **summary,
            "generated_at_unix": time.time(),
            "jsonl_path": str(self.jsonl_path),
            "jsonl_records_written": self.written_count,
        }
        self.summary_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return self.summary_path

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.flush()
                self._fh.close()
                self._pending = 0

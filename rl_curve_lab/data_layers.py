"""4-Layer local telemetry storage driven by 1 Main Trunk Bridge + 4 isolated sub-bridges.

Topology (100% local, zero cloud DB, strict 1-to-1 field parity with TickTelemetry):
    Local Engine -> MainTrunkBridge
                      ├── L1RamBridge       -> Layer 1: Hot RAM Ring + Shared Broadcast Cache
                      ├── L2JsonlBridge     -> Layer 2: Raw Append-Only JSONL Stream
                      ├── L3SqliteBridge    -> Layer 3: Normalized SQLite WAL (lazy-open on flush)
                      └── L4AnalyticsBridge -> Layer 4: Gold Aggregates + exports/l4_analytics_latest.json
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any


class _BaseSubBridge:
    """Exception-isolated sub-bridge base exposing uniform health telemetry."""

    def __init__(self, name: str, layer: str) -> None:
        self.name = name
        self.layer = layer
        self.connected = True
        self.items_transferred = 0
        self.errors = 0
        self.last_error = ""

    def record_error(self, exc: Exception) -> None:
        self.errors += 1
        self.last_error = str(exc)[:160]

    def bridge_status(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "layer": self.layer,
            "connected": self.connected,
            "items_transferred": self.items_transferred,
            "errors": self.errors,
            "last_error": self.last_error,
        }


class L1RamBridge(_BaseSubBridge):
    """Bridge 1 -> Layer 1: Hot bounded RAM ring + shared broadcast cache stats."""

    def __init__(self, capacity: int = 512) -> None:
        super().__init__("L1RamBridge", "L1_HOT_RAM")
        self._capacity = max(16, int(capacity))
        self._ring: deque[dict[str, Any]] = deque(maxlen=self._capacity)
        self._broadcast: dict[str, Any] = {
            "active_clients": 0,
            "cache_hits": 0,
            "snapshot_builds": 0,
        }

    def push(self, tel_dict: Any) -> None:
        if isinstance(tel_dict, dict):
            row = {
                "tick_index": int(tel_dict.get("tick_index", 0)),
                "dt_ms": float(tel_dict.get("dt_ms", 0.0)),
                "speed_uu": float(tel_dict.get("speed_uu", 0.0)),
                "raw_steer": float(tel_dict.get("raw_steer", 0.0)),
                "curved_steer": float(tel_dict.get("curved_steer", 0.0)),
                "smooth_steer": float(tel_dict.get("smooth_steer", 0.0)),
                "effective_exp_k": float(tel_dict.get("effective_exp_k", 0.0)),
                "ema_alpha": float(tel_dict.get("ema_alpha", 1.0)),
                "point_pull_delta": float(tel_dict.get("point_pull_delta", 0.0)),
            }
        else:
            row = {
                "tick_index": tel_dict.tick_index,
                "dt_ms": tel_dict.dt_ms,
                "speed_uu": tel_dict.speed_uu,
                "raw_steer": tel_dict.raw_steer,
                "curved_steer": tel_dict.curved_steer,
                "smooth_steer": tel_dict.smooth_steer,
                "effective_exp_k": tel_dict.effective_exp_k,
                "ema_alpha": tel_dict.ema_alpha,
                "point_pull_delta": tel_dict.point_pull_delta,
            }
        self._ring.append(row)
        self.items_transferred += 1

    def set_broadcast_stats(self, active_clients: int, cache_hits: int, snapshot_builds: int) -> None:
        self._broadcast = {
            "active_clients": int(active_clients),
            "cache_hits": int(cache_hits),
            "snapshot_builds": int(snapshot_builds),
        }

    def layer_status(self) -> dict[str, Any]:
        return {
            "capacity": self._capacity,
            "depth": len(self._ring),
            "ticks_ingested": self.items_transferred,
            "broadcast": dict(self._broadcast),
        }


class L2JsonlBridge(_BaseSubBridge):
    """Bridge 2 -> Layer 2: Tracks the append-only raw JSONL ingestion stream."""

    def __init__(self, jsonl_path: Path | str) -> None:
        super().__init__("L2JsonlBridge", "L2_RAW_JSONL")
        self._jsonl_path = str(jsonl_path)

    def sync_stats(self, path: Path | str, records_written: int) -> None:
        self._jsonl_path = str(path)
        self.items_transferred = int(records_written)

    def layer_status(self) -> dict[str, Any]:
        return {
            "path": self._jsonl_path,
            "records_written": self.items_transferred,
        }


class L3SqliteBridge(_BaseSubBridge):
    """Bridge 3 -> Layer 3: Normalized local SQLite WAL store (lazy-opened ONLY on flush)."""

    def __init__(self, db_path: Path, session_id: str, max_pending_rows: int = 4096) -> None:
        super().__init__("L3SqliteBridge", "L3_SQLITE_WAL")
        self.db_path = db_path
        self.session_id = session_id
        self._max_pending = max(128, int(max_pending_rows))
        self._conn: sqlite3.Connection | None = None
        self._pending_samples: list[tuple] = []
        self._pending_events: list[tuple] = []
        self._pending_replays: list[tuple] = []
        self._rows_samples = 0
        self._rows_events = 0
        self._rows_replays = 0
        self._session_meta: tuple[float, str, str, str, int, int, int] = (
            time.time(),
            "live",
            "speed_exp",
            "speedflip",
            240,
            0,
            0,
        )
        self._dropped_overflow = 0

    def queue_sample(self, row: tuple) -> None:
        if len(self._pending_samples) >= self._max_pending:
            self._pending_samples.pop(0)
            self._dropped_overflow += 1
        self._pending_samples.append(row)

    def queue_event(self, row: tuple) -> None:
        if len(self._pending_events) >= self._max_pending:
            self._pending_events.pop(0)
            self._dropped_overflow += 1
        self._pending_events.append(row)

    def queue_replay(self, row: tuple) -> None:
        self._pending_replays.append(row)

    def update_session_meta(self, meta: tuple[float, str, str, str, int, int, int]) -> None:
        self._session_meta = meta

    def _ensure_open(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA busy_timeout=1500")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                started_at REAL,
                ended_at REAL,
                mode TEXT,
                curve_family TEXT,
                maneuver TEXT,
                target_hz INTEGER,
                total_ticks INTEGER,
                total_mistakes INTEGER
            );
            CREATE TABLE IF NOT EXISTS telemetry_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                tick_index INTEGER,
                ts REAL,
                dt_ms REAL,
                speed_uu REAL,
                raw_steer REAL,
                raw_pitch REAL,
                curved_steer REAL,
                curved_pitch REAL,
                smooth_steer REAL,
                smooth_pitch REAL,
                effective_exp_k REAL,
                ema_alpha REAL,
                point_pull_delta REAL,
                d_steer_dt REAL,
                curvature_inv_uu REAL,
                boost_amt REAL,
                omega_norm REAL,
                in_cone INTEGER,
                flip_cancel INTEGER,
                friction_bleed INTEGER,
                source_name TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_samples_session_tick
                ON telemetry_samples(session_id, tick_index);
            CREATE TABLE IF NOT EXISTS diagnostic_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                seq INTEGER,
                ts TEXT,
                level TEXT,
                code TEXT,
                message TEXT,
                fix TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_events_session_code
                ON diagnostic_events(session_id, code);
            CREATE TABLE IF NOT EXISTS replay_records (
                sha256 TEXT PRIMARY KEY,
                filename TEXT,
                map_name TEXT,
                player_name TEXT,
                team0_score INTEGER,
                team1_score INTEGER,
                recorded_at REAL
            );
            CREATE TABLE IF NOT EXISTS session_aggregates (
                session_id TEXT PRIMARY KEY,
                sample_count INTEGER,
                avg_dt_ms REAL,
                p99_dt_ms REAL,
                avg_speed_uu REAL,
                peak_speed_uu REAL,
                cone_hit_rate REAL,
                boost_waste_total REAL,
                friction_bleed_ticks INTEGER,
                mistake_count INTEGER,
                avg_point_pull_delta REAL,
                updated_at REAL
            );
            """
        )
        self._conn = conn
        return conn

    def flush(self, agg_row: tuple | None = None, ended_at: float | None = None) -> int:
        has_work = bool(
            self._pending_samples
            or self._pending_events
            or self._pending_replays
            or agg_row is not None
            or self._conn is not None
        )
        if not has_work:
            return 0
        samples = self._pending_samples
        events = self._pending_events
        replays = self._pending_replays
        self._pending_samples = []
        self._pending_events = []
        self._pending_replays = []

        conn = self._ensure_open()
        started_at, mode, fam, maneuver, hz, total_ticks, total_mistakes = self._session_meta
        written = 0
        with conn:
            conn.execute(
                """
                INSERT INTO sessions(session_id, started_at, ended_at, mode, curve_family, maneuver, target_hz, total_ticks, total_mistakes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    ended_at = excluded.ended_at,
                    mode = excluded.mode,
                    curve_family = excluded.curve_family,
                    maneuver = excluded.maneuver,
                    target_hz = excluded.target_hz,
                    total_ticks = excluded.total_ticks,
                    total_mistakes = excluded.total_mistakes
                """,
                (self.session_id, started_at, ended_at, mode, fam, maneuver, hz, total_ticks, total_mistakes),
            )
            if samples:
                conn.executemany(
                    """
                    INSERT INTO telemetry_samples(
                        session_id, tick_index, ts, dt_ms, speed_uu,
                        raw_steer, raw_pitch, curved_steer, curved_pitch, smooth_steer, smooth_pitch,
                        effective_exp_k, ema_alpha, point_pull_delta, d_steer_dt, curvature_inv_uu,
                        boost_amt, omega_norm, in_cone, flip_cancel, friction_bleed, source_name
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    samples,
                )
                self._rows_samples += len(samples)
                written += len(samples)
            if events:
                conn.executemany(
                    """
                    INSERT INTO diagnostic_events(session_id, seq, ts, level, code, message, fix)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    events,
                )
                self._rows_events += len(events)
                written += len(events)
            if replays:
                conn.executemany(
                    """
                    INSERT INTO replay_records(sha256, filename, map_name, player_name, team0_score, team1_score, recorded_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(sha256) DO UPDATE SET
                        filename = excluded.filename,
                        map_name = excluded.map_name,
                        player_name = excluded.player_name,
                        team0_score = excluded.team0_score,
                        team1_score = excluded.team1_score,
                        recorded_at = excluded.recorded_at
                    """,
                    replays,
                )
                self._rows_replays += len(replays)
                written += len(replays)
            if agg_row is not None:
                conn.execute(
                    """
                    INSERT INTO session_aggregates(
                        session_id, sample_count, avg_dt_ms, p99_dt_ms,
                        avg_speed_uu, peak_speed_uu, cone_hit_rate, boost_waste_total,
                        friction_bleed_ticks, mistake_count, avg_point_pull_delta, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        sample_count = excluded.sample_count,
                        avg_dt_ms = excluded.avg_dt_ms,
                        p99_dt_ms = excluded.p99_dt_ms,
                        avg_speed_uu = excluded.avg_speed_uu,
                        peak_speed_uu = excluded.peak_speed_uu,
                        cone_hit_rate = excluded.cone_hit_rate,
                        boost_waste_total = excluded.boost_waste_total,
                        friction_bleed_ticks = excluded.friction_bleed_ticks,
                        mistake_count = excluded.mistake_count,
                        avg_point_pull_delta = excluded.avg_point_pull_delta,
                        updated_at = excluded.updated_at
                    """,
                    agg_row,
                )
        self.items_transferred += written
        return written

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
            self._conn = None

    def layer_status(self) -> dict[str, Any]:
        return {
            "path": str(self.db_path),
            "journal_mode": "WAL",
            "opened": self._conn is not None,
            "pending_samples": len(self._pending_samples),
            "pending_events": len(self._pending_events),
            "rows_samples": self._rows_samples,
            "rows_events": self._rows_events,
            "rows_replays": self._rows_replays,
            "dropped_overflow": self._dropped_overflow,
        }


class L4AnalyticsBridge(_BaseSubBridge):
    """Bridge 4 -> Layer 4: Gold session aggregates and exports/l4_analytics_latest.json."""

    def __init__(self, gold_path: Path, session_id: str) -> None:
        super().__init__("L4AnalyticsBridge", "L4_ANALYTICS_GOLD")
        self.gold_path = gold_path
        self.session_id = session_id
        self._dt_ring: deque[float] = deque(maxlen=512)
        self._tick_count = 0
        self._sum_dt_ms = 0.0
        self._sum_speed = 0.0
        self._peak_speed = 0.0
        self._cone_hits = 0
        self._bleed_ticks = 0
        self._last_boost_waste = 0.0
        self._mistake_count = 0
        self._sum_abs_pull_delta = 0.0
        self._last_agg: dict[str, Any] = {
            "session_id": session_id,
            "sample_count": 0,
            "avg_dt_ms": 0.0,
            "p99_dt_ms": 0.0,
            "avg_speed_uu": 0.0,
            "peak_speed_uu": 0.0,
            "cone_hit_rate": 0.0,
            "boost_waste_total": 0.0,
            "friction_bleed_ticks": 0,
            "mistake_count": 0,
            "avg_point_pull_delta": 0.0,
            "updated_at": 0.0,
        }

    def accumulate(self, tel_dict: Any, mistake_delta: int) -> None:
        if isinstance(tel_dict, dict):
            dt_ms = float(tel_dict.get("dt_ms", 0.0))
            spd = float(tel_dict.get("speed_uu", 0.0))
            in_cone = tel_dict.get("speedflip_in_cone")
            bleed = tel_dict.get("friction_bleed")
            bw = float(tel_dict.get("rl_boost_wasted", self._last_boost_waste))
            pull = float(tel_dict.get("point_pull_delta", 0.0))
        else:
            dt_ms = tel_dict.dt_ms
            spd = tel_dict.speed_uu
            in_cone = tel_dict.speedflip_in_cone
            bleed = tel_dict.friction_bleed
            bw = tel_dict.rl_boost_wasted
            pull = tel_dict.point_pull_delta
        self._tick_count += 1
        self._sum_dt_ms += dt_ms
        self._sum_speed += spd
        if spd > self._peak_speed:
            self._peak_speed = spd
        if in_cone:
            self._cone_hits += 1
        if bleed:
            self._bleed_ticks += 1
        self._last_boost_waste = bw
        self._mistake_count += mistake_delta
        self._sum_abs_pull_delta += (-pull if pull < 0.0 else pull)
        if (self._tick_count & 3) == 0 or len(self._dt_ring) < 32:
            self._dt_ring.append(dt_ms)

    def materialize(self, write_gold_json: bool = False) -> tuple:
        now = time.time()
        n = self._tick_count
        if n > 0:
            avg_dt = self._sum_dt_ms / n
            avg_spd = self._sum_speed / n
            cone_rate = self._cone_hits / n
            avg_pull = self._sum_abs_pull_delta / n
        else:
            avg_dt = 0.0
            avg_spd = 0.0
            cone_rate = 0.0
            avg_pull = 0.0

        if self._dt_ring:
            srt = sorted(self._dt_ring)
            idx = min(len(srt) - 1, max(0, int(math.ceil(0.99 * len(srt))) - 1))
            p99_dt = srt[idx]
        else:
            p99_dt = avg_dt

        self._last_agg = {
            "session_id": self.session_id,
            "sample_count": n,
            "avg_dt_ms": round(avg_dt, 4),
            "p99_dt_ms": round(p99_dt, 4),
            "avg_speed_uu": round(avg_spd, 2),
            "peak_speed_uu": round(self._peak_speed, 2),
            "cone_hit_rate": round(cone_rate, 5),
            "boost_waste_total": round(self._last_boost_waste, 3),
            "friction_bleed_ticks": self._bleed_ticks,
            "mistake_count": self._mistake_count,
            "avg_point_pull_delta": round(avg_pull, 5),
            "updated_at": now,
        }
        self.items_transferred += 1
        if write_gold_json:
            self.gold_path.parent.mkdir(parents=True, exist_ok=True)
            self.gold_path.write_text(json.dumps(self._last_agg, indent=2) + "\n", encoding="utf-8")
        return (
            self.session_id,
            n,
            avg_dt,
            p99_dt,
            avg_spd,
            self._peak_speed,
            cone_rate,
            self._last_boost_waste,
            self._bleed_ticks,
            self._mistake_count,
            avg_pull,
            now,
        )

    def layer_status(self) -> dict[str, Any]:
        out = dict(self._last_agg)
        out["gold_path"] = str(self.gold_path)
        return out


class MainTrunkBridge:
    """Root trunk bridge fanning out from the local engine to 4 isolated layer sub-bridges."""

    def __init__(
        self,
        l1: L1RamBridge,
        l2: L2JsonlBridge,
        l3: L3SqliteBridge,
        l4: L4AnalyticsBridge,
        sample_stride: int = 4,
        session_id: str = "",
    ) -> None:
        self.l1 = l1
        self.l2 = l2
        self.l3 = l3
        self.l4 = l4
        self._sample_stride = max(1, int(sample_stride))
        self.session_id = session_id
        self.dispatched_ticks = 0
        self.trunk_errors = 0

    def dispatch_tick(
        self,
        tel_dict: dict[str, Any],
        events: list[Any],
        *,
        mode: str,
        curve_family: str,
        maneuver: str,
        target_hz: int,
    ) -> None:
        self.dispatched_ticks += 1
        # Bridge 1 -> L1 Hot RAM
        try:
            self.l1.push(tel_dict)
        except Exception as exc:
            self.l1.record_error(exc)
            self.trunk_errors += 1

        # Bridge 4 -> L4 live accumulators (RAM-only O(1))
        mistake_delta = 0
        for ev in events:
            lv = ev.level if hasattr(ev, "level") else ev.get("level", "")
            if lv == "MISTAKE":
                mistake_delta += 1
        try:
            self.l4.accumulate(tel_dict, mistake_delta)
        except Exception as exc:
            self.l4.record_error(exc)
            self.trunk_errors += 1

        # Bridge 3 -> L3 pending RAM batch buffers (zero SQLite I/O on 240 Hz thread!)
        try:
            tick_idx = int(tel_dict.get("tick_index", self.dispatched_ticks)) if isinstance(tel_dict, dict) else tel_dict.tick_index
            if (tick_idx % self._sample_stride) == 0 or events:
                if not isinstance(tel_dict, dict):
                    tel_dict = tel_dict.to_dict()
                self.l3.queue_sample(
                    (
                        self.session_id,
                        tick_idx,
                        float(tel_dict.get("timestamp_unix", time.time())),
                        float(tel_dict.get("dt_ms", 0.0)),
                        float(tel_dict.get("speed_uu", 0.0)),
                        float(tel_dict.get("raw_steer", 0.0)),
                        float(tel_dict.get("raw_pitch", 0.0)),
                        float(tel_dict.get("curved_steer", 0.0)),
                        float(tel_dict.get("curved_pitch", 0.0)),
                        float(tel_dict.get("smooth_steer", 0.0)),
                        float(tel_dict.get("smooth_pitch", 0.0)),
                        float(tel_dict.get("effective_exp_k", 0.0)),
                        float(tel_dict.get("ema_alpha", 1.0)),
                        float(tel_dict.get("point_pull_delta", 0.0)),
                        float(tel_dict.get("d_steer_dt", 0.0)),
                        float(tel_dict.get("curvature_inv_uu", 0.0)),
                        float(tel_dict.get("rl_boost_amount", 100.0)),
                        float(tel_dict.get("rl_omega_norm", 0.0)),
                        1 if tel_dict.get("speedflip_in_cone") else 0,
                        1 if tel_dict.get("rl_flip_cancel") else 0,
                        1 if tel_dict.get("friction_bleed") else 0,
                        str(tel_dict.get("source_name", "")),
                    )
                )
            for ev in events:
                if hasattr(ev, "seq"):
                    self.l3.queue_event((self.session_id, ev.seq, ev.ts, ev.level, ev.code, ev.message, ev.fix))
                else:
                    self.l3.queue_event(
                        (
                            self.session_id,
                            int(ev.get("seq", 0)),
                            str(ev.get("ts", "")),
                            str(ev.get("level", "")),
                            str(ev.get("code", "")),
                            str(ev.get("message", "")),
                            str(ev.get("fix", "")),
                        )
                    )
            self.l3.update_session_meta(
                (
                    self.l3._session_meta[0],
                    mode,
                    curve_family,
                    maneuver,
                    int(target_hz),
                    self.dispatched_ticks,
                    self.l4._mistake_count,
                )
            )
        except Exception as exc:
            self.l3.record_error(exc)
            self.trunk_errors += 1

    def status(self) -> dict[str, Any]:
        return {
            "name": "MainTrunkBridge",
            "dispatched_ticks": self.dispatched_ticks,
            "connected_sub_bridges": 4,
            "trunk_errors": self.trunk_errors,
            "healthy": (
                self.l1.connected and self.l2.connected and self.l3.connected and self.l4.connected
            ),
        }


class DataLayerManager:
    """Unified 4-Layer Local Database section (1 MainTrunkBridge + 4 isolated sub-bridges)."""

    def __init__(
        self,
        logs_dir: Path | str,
        exports_dir: Path | str,
        sample_stride: int = 4,
        l1_capacity: int = 512,
        max_pending_rows: int = 4096,
    ) -> None:
        self.logs_dir = Path(logs_dir)
        self.exports_dir = Path(exports_dir)
        self._lock = threading.RLock()
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

        self.l1_bridge = L1RamBridge(capacity=l1_capacity)
        self.l2_bridge = L2JsonlBridge(self.logs_dir / "delta_telemetry.json")
        self.l3_bridge = L3SqliteBridge(
            self.logs_dir / "rl_telemetry_l3.sqlite3",
            session_id=self.session_id,
            max_pending_rows=max_pending_rows,
        )
        self.l4_bridge = L4AnalyticsBridge(
            self.exports_dir / "l4_analytics_latest.json",
            session_id=self.session_id,
        )
        self.trunk = MainTrunkBridge(
            l1=self.l1_bridge,
            l2=self.l2_bridge,
            l3=self.l3_bridge,
            l4=self.l4_bridge,
            sample_stride=sample_stride,
            session_id=self.session_id,
        )

    def ingest_tick(
        self,
        tel_dict: dict[str, Any],
        events: list[Any],
        *,
        mode: str,
        curve_family: str,
        maneuver: str,
        target_hz: int,
    ) -> None:
        with self._lock:
            self.trunk.dispatch_tick(
                tel_dict,
                events,
                mode=mode,
                curve_family=curve_family,
                maneuver=maneuver,
                target_hz=target_hz,
            )

    def set_l2_stats(self, path: Path | str, records_written: int) -> None:
        with self._lock:
            try:
                self.l2_bridge.sync_stats(path, records_written)
            except Exception as exc:
                self.l2_bridge.record_error(exc)

    def set_broadcast_stats(self, active_clients: int, cache_hits: int, snapshot_builds: int) -> None:
        with self._lock:
            self.l1_bridge.set_broadcast_stats(active_clients, cache_hits, snapshot_builds)

    def record_replays(self, replays: list[dict[str, Any]]) -> None:
        now = time.time()
        with self._lock:
            for rep in replays:
                if not isinstance(rep, dict):
                    continue
                sha = str(rep.get("sha256", "") or rep.get("filename", ""))
                if not sha:
                    continue
                self.l3_bridge.queue_replay(
                    (
                        sha,
                        str(rep.get("filename", "")),
                        str(rep.get("map_name", "")),
                        str(rep.get("player_name", "")),
                        int(rep.get("team0_score", 0)),
                        int(rep.get("team1_score", 0)),
                        now,
                    )
                )

    def flush(self, write_gold_json: bool = False) -> dict[str, Any]:
        with self._lock:
            agg_row: tuple | None = None
            try:
                if self.trunk.dispatched_ticks > 0 or write_gold_json:
                    agg_row = self.l4_bridge.materialize(write_gold_json=write_gold_json)
            except Exception as exc:
                self.l4_bridge.record_error(exc)
            try:
                ended_at = time.time() if write_gold_json else None
                self.l3_bridge.flush(agg_row=agg_row, ended_at=ended_at)
            except Exception as exc:
                self.l3_bridge.record_error(exc)
            return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "session_id": self.session_id,
                "trunk_bridge": self.trunk.status(),
                "bridges": {
                    "l1": self.l1_bridge.bridge_status(),
                    "l2": self.l2_bridge.bridge_status(),
                    "l3": self.l3_bridge.bridge_status(),
                    "l4": self.l4_bridge.bridge_status(),
                },
                "l1_hot_ram": self.l1_bridge.layer_status(),
                "l2_raw_jsonl": self.l2_bridge.layer_status(),
                "l3_sqlite_wal": self.l3_bridge.layer_status(),
                "l4_analytics": self.l4_bridge.layer_status(),
            }

    def close(self) -> dict[str, Any]:
        with self._lock:
            if self.trunk.dispatched_ticks > 0 or self.l3_bridge._conn is not None:
                self.flush(write_gold_json=True)
            self.l3_bridge.close()
            return self.status()

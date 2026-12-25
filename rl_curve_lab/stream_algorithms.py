"""Ingress, buffering/jitter-smoothing, per-interface pacing, and egress shaping algorithms."""

from __future__ import annotations

from collections import deque
import math
import threading
import time
from typing import Any


def _median3(a: float, b: float, c: float) -> float:
    if a <= b:
        if b <= c:
            return b
        return c if a <= c else a
    if a <= c:
        return a
    return c if b <= c else b


class IngressFilterAlgorithm:
    """O(1) median-of-3 impulse spike suppressor for incoming hardware axes."""

    def __init__(self, spike_threshold: float = 0.65) -> None:
        self._threshold = max(0.05, float(spike_threshold))
        self._s_hist = [0.0, 0.0, 0.0]
        self._p_hist = [0.0, 0.0, 0.0]
        self._r_hist = [0.0, 0.0, 0.0]
        self._count = 0
        self.spikes_suppressed = 0

    def filter_axes(
        self,
        steer: float,
        pitch: float,
        roll: float,
        enabled: bool = True,
    ) -> tuple[float, float, float]:
        sh, ph, rh = self._s_hist, self._p_hist, self._r_hist
        sh[0], sh[1], sh[2] = sh[1], sh[2], steer
        ph[0], ph[1], ph[2] = ph[1], ph[2], pitch
        rh[0], rh[1], rh[2] = rh[1], rh[2], roll
        self._count += 1
        if not enabled or self._count < 3:
            return (steer, pitch, roll)

        ms = _median3(sh[0], sh[1], sh[2])
        mp = _median3(ph[0], ph[1], ph[2])
        mr = _median3(rh[0], rh[1], rh[2])
        th = self._threshold
        # Suppress only isolated 1-sample reversals/spikes without slowing genuine steps
        if abs(steer - ms) > th and abs(sh[0] - sh[2]) < th * 0.5:
            out_s = ms
            self.spikes_suppressed += 1
        else:
            out_s = steer
        if abs(pitch - mp) > th and abs(ph[0] - ph[2]) < th * 0.5:
            out_p = mp
            self.spikes_suppressed += 1
        else:
            out_p = pitch
        if abs(roll - mr) > th and abs(rh[0] - rh[2]) < th * 0.5:
            out_r = mr
            self.spikes_suppressed += 1
        else:
            out_r = roll
        return (out_s, out_p, out_r)

    def status(self) -> dict[str, Any]:
        return {
            "algorithm": "median3_impulse_suppressor",
            "threshold": self._threshold,
            "samples_seen": self._count,
            "spikes_suppressed": self.spikes_suppressed,
        }


class TokenBucketEgressShaper:
    """Monotonic token-bucket rate limiter preventing burst flooding on egress channels."""

    def __init__(self, rate_hz: float = 20.0, burst: float = 3.0, name: str = "egress") -> None:
        self.name = name
        self.rate_hz = max(0.5, float(rate_hz))
        self.burst = max(1.0, float(burst))
        self._tokens = self.burst
        self._last_s = time.monotonic()
        self._lock = threading.Lock()
        self.passed_count = 0
        self.dropped_count = 0

    def allow(self, now_s: float | None = None) -> bool:
        now = time.monotonic() if now_s is None else float(now_s)
        with self._lock:
            elapsed = max(0.0, now - self._last_s)
            self._last_s = now
            self._tokens = min(self.burst, self._tokens + elapsed * self.rate_hz)
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                self.passed_count += 1
                return True
            self.dropped_count += 1
            return False

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "algorithm": "token_bucket",
                "name": self.name,
                "rate_hz": self.rate_hz,
                "burst": self.burst,
                "tokens_available": round(self._tokens, 2),
                "passed_count": self.passed_count,
                "dropped_count": self.dropped_count,
            }


class BoundedJitterBuffer:
    """Fixed-capacity circular buffer estimating inter-arrival EMA dt and jitter variance."""

    def __init__(self, maxlen: int = 128, ema_alpha: float = 0.08) -> None:
        self._maxlen = max(8, int(maxlen))
        self._alpha = max(0.01, min(0.5, float(ema_alpha)))
        self._buf: deque[float] = deque(maxlen=self._maxlen)
        self._lock = threading.Lock()
        self._ema_dt_ms = 0.0
        self._ema_abs_dev_ms = 0.0
        self._max_spike_ms = 0.0
        self.total_samples = 0
        self.drop_oldest_count = 0

    def push_dt_ms(self, dt_ms: float) -> float:
        v = 0.0 if dt_ms < 0.0 else float(dt_ms)
        with self._lock:
            if len(self._buf) == self._maxlen:
                self.drop_oldest_count += 1
            self._buf.append(v)
            self.total_samples += 1
            if self._ema_dt_ms <= 0.0:
                self._ema_dt_ms = v
                self._ema_abs_dev_ms = 0.0
            else:
                dev = abs(v - self._ema_dt_ms)
                a = self._alpha
                self._ema_dt_ms = (1.0 - a) * self._ema_dt_ms + a * v
                self._ema_abs_dev_ms = (1.0 - a) * self._ema_abs_dev_ms + a * dev
            if v > self._max_spike_ms:
                self._max_spike_ms = v
            return self._ema_abs_dev_ms

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "algorithm": "bounded_circular_ema_jitter_buffer",
                "capacity": self._maxlen,
                "depth": len(self._buf),
                "ema_dt_ms": round(self._ema_dt_ms, 3),
                "jitter_ms": round(self._ema_abs_dev_ms, 3),
                "max_spike_ms": round(self._max_spike_ms, 3),
                "total_samples": self.total_samples,
                "drop_oldest_count": self.drop_oldest_count,
            }


class InterfacePacingSuite:
    """Unified registry of ingress, buffer/cache, per-interface, and egress stream algorithms."""

    def __init__(self) -> None:
        self.ingress = IngressFilterAlgorithm(spike_threshold=0.65)
        self.jitter_buffer = BoundedJitterBuffer(maxlen=128, ema_alpha=0.08)
        self.egress_udp = TokenBucketEgressShaper(rate_hz=20.0, burst=4.0, name="luajit_udp")
        self.egress_sse = TokenBucketEgressShaper(rate_hz=30.0, burst=6.0, name="sse_shared")
        self.interface_profiles: dict[str, dict[str, Any]] = {
            "dx_hud": {
                "strategy": "latest_frame_wins_interlocked_coalesce",
                "target_hz": 35,
                "cache_policy": "single_slot_pending_swap",
                "transport": "127.0.0.1 SSE shared snapshot",
            },
            "web_console": {
                "strategy": "event_batched_text_first",
                "target_hz": 8,
                "cache_policy": "zero_canvas_redraw_when_hidden",
                "transport": "127.0.0.1 SSE (?view=console)",
            },
            "web_charts": {
                "strategy": "visual_ring_decimated",
                "target_hz": 25,
                "cache_policy": "shared_ttl_curve_cache",
                "transport": "127.0.0.1 SSE (?view=charts)",
            },
            "luajit_udp": {
                "strategy": "token_bucket_delta_compact",
                "target_hz": 20,
                "file_hz": 2,
                "cache_policy": "atomic_replace_throttled",
                "transport": "127.0.0.1 UDP:9090 + LuaJIT monitor",
            },
        }

    def stability_grade(self) -> str:
        j = self.jitter_buffer.status()
        jit = float(j["jitter_ms"])
        if j["total_samples"] < 5:
            return "WARMING"
        if jit < 1.0:
            return "STABLE"
        if jit < 3.0:
            return "JITTER_WARN"
        return "SPIKE"

    def status(self) -> dict[str, Any]:
        return {
            "ingress": self.ingress.status(),
            "cache_buffer": self.jitter_buffer.status(),
            "interfaces": {k: dict(v) for k, v in self.interface_profiles.items()},
            "egress": {
                "udp": self.egress_udp.status(),
                "sse": self.egress_sse.status(),
            },
            "stability_grade": self.stability_grade(),
        }

"""Passive read-only pure-stdlib Machine Learning telemetry advisor, block mapper & skill verifier."""

from __future__ import annotations

import math
import threading
from typing import Any

# Canonical normalized prototypes: (abs_steer, pitch, abs_roll, speed_norm, omega_norm, airborne)
_MANEUVER_PROTOTYPES: dict[str, tuple[float, float, float, float, float, float]] = {
    "speedflip": (0.72, 0.85, 0.25, 0.78, 0.70, 1.0),
    "supersonic_drift": (0.85, 0.35, 0.15, 0.98, 0.25, 0.0),
    "micro_dribble": (0.45, 0.38, 0.02, 0.38, 0.10, 0.0),
    "half_flip": (0.30, -0.75, 0.85, 0.55, 0.80, 1.0),
    "aerial_control": (0.45, 0.40, 0.70, 0.65, 0.85, 1.0),
    "idle": (0.01, 0.01, 0.01, 0.01, 0.01, 0.0),
}

TRACKED_SKILLS: tuple[str, ...] = (
    "speedflip",
    "supersonic_drift",
    "micro_dribble",
    "half_flip",
    "full_sweep",
)


_MANEUVER_PROTOTYPES_NORMED: tuple[tuple[str, float, float, float, float, float, float, float], ...] = tuple(
    (
        name,
        p[0], p[1], p[2], p[3], p[4], p[5],
        math.sqrt(p[0]*p[0] + p[1]*p[1] + p[2]*p[2] + p[3]*p[3] + p[4]*p[4] + p[5]*p[5]),
    )
    for name, p in _MANEUVER_PROTOTYPES.items()
)

def _cosine_sim(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    a0, a1, a2, a3, a4, a5 = a
    b0, b1, b2, b3, b4, b5 = b
    dot = a0*b0 + a1*b1 + a2*b2 + a3*b3 + a4*b4 + a5*b5
    na = a0*a0 + a1*a1 + a2*a2 + a3*a3 + a4*a4 + a5*a5
    nb = b0*b0 + b1*b1 + b2*b2 + b3*b3 + b4*b4 + b5*b5
    denom = math.sqrt(na * nb)
    return (dot / denom) if denom > 1e-9 else 0.0


def _classify_arena_zone(pos_x_uu: float, pos_y_uu: float, pos_z_uu: float) -> str:
    """Purely kinematic canonical Rocket League pitch-zone mapping (zero memory access)."""
    ax = abs(pos_x_uu)
    ay = abs(pos_y_uu)
    if ax >= 3800.0:
        return "SIDE_WALL_BLOCK"
    if ay >= 4800.0 and ax <= 893.0 and pos_z_uu <= 642.0:
        return "GOAL_BOX"
    if ay >= 4800.0:
        return "BACKBOARD_BLOCK"
    if pos_z_uu >= 1800.0:
        return "CEILING_BLOCK"
    return "MIDFIELD"


def _empty_skill_record() -> dict[str, Any]:
    return {
        "ticks": 0,
        "max_smooth_mag": 0.0,
        "active_arrow_ticks": 0,
        "cone_hits": 0,
        "flip_cancels": 0,
        "min_boost": 100.0,
        "block_ticks": 0,
        "verified": False,
        "score": 0.0,
        "status": "PENDING",
    }


def _evaluate_skill(skill: str, rec: dict[str, Any]) -> None:
    ticks = rec["ticks"]
    if ticks <= 0:
        rec["verified"] = False
        rec["score"] = 0.0
        rec["status"] = "PENDING"
        return

    active_ratio = rec["active_arrow_ticks"] / float(ticks)
    block_ratio = rec["block_ticks"] / float(ticks)
    max_mag = rec["max_smooth_mag"]

    score = 0.0
    score += min(45.0, active_ratio * 90.0)
    score += min(25.0, (max_mag / 0.45) * 25.0)
    if skill == "speedflip":
        if rec["cone_hits"] >= 1:
            score += 20.0
        if rec["flip_cancels"] >= 1:
            score += 10.0
        verified = (max_mag >= 0.25) and (rec["active_arrow_ticks"] >= 1) and (rec["cone_hits"] >= 1)
    elif skill == "half_flip":
        score += 20.0 if rec["flip_cancels"] >= 1 else min(15.0, active_ratio * 30.0)
        score += 10.0 if max_mag >= 0.45 else 0.0
        verified = (max_mag >= 0.25) and (rec["active_arrow_ticks"] >= 1)
    else:
        score += 30.0 if max_mag >= 0.25 else (max_mag / 0.25) * 20.0
        verified = (max_mag >= 0.25) and (rec["active_arrow_ticks"] >= 1)

    score -= min(25.0, block_ratio * 25.0)
    score = max(0.0, min(100.0, score))
    rec["score"] = round(score, 1)
    rec["verified"] = bool(verified)
    if verified:
        rec["status"] = "VERIFIED"
    elif block_ratio > 0.65 and max_mag < 0.12:
        rec["status"] = "BLOCKED"
    else:
        rec["status"] = "PARTIAL"


class PassiveMLAdvisor:
    """O(1) online Welford anomaly detector, cosine classifier, block mapper, skill verifier & advisor."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._samples = 0
            self._dt_mean = 0.0
            self._dt_var = 0.0
            self._d1_mean = 0.0
            self._d1_var = 0.0
            self._anomaly_score = 0.0
            self._anomaly_count = 0
            self._predicted = "idle"
            self._confidence = 0.0
            self._consistency_ema = 100.0
            self._chatter_ema = 0.0
            self._bleed_ema = 0.0
            self._cone_angle_ema = 36.0
            self._rec_dz = 0.05
            self._rec_k = 2.5
            self._rec_kv = 2.5
            self._reason = "Collecting baseline telemetry"

            # Input-mapping block detector state
            self._block_counts = {
                "deadzone_block": 0,
                "axial_cross_block": 0,
                "curve_crush_block": 0,
                "saturation_block": 0,
            }
            self._block_active = {
                "deadzone_block": False,
                "axial_cross_block": False,
                "curve_crush_block": False,
                "saturation_block": False,
            }

            # Passive kinematic arena zone mapper
            self._arena_zone = "MIDFIELD"
            self._arena_zone_counts: dict[str, int] = {
                "MIDFIELD": 0,
                "SIDE_WALL_BLOCK": 0,
                "BACKBOARD_BLOCK": 0,
                "GOAL_BOX": 0,
                "CEILING_BLOCK": 0,
            }

            # Per-skill live verification matrix
            self._skills: dict[str, dict[str, Any]] = {name: _empty_skill_record() for name in TRACKED_SKILLS}

    def observe_tick(
        self,
        tel_dict: dict[str, Any],
        deadzone: float = 0.05,
        current_k: float = 2.5,
        current_kv: float = 2.5,
        active_maneuver: str = "",
    ) -> None:
        if isinstance(tel_dict, dict):
            dt_ms = float(tel_dict.get("dt_ms", 0.0))
            d1 = abs(float(tel_dict.get("d_steer_dt", 0.0)))
            raw_s_signed = float(tel_dict.get("raw_steer", 0.0))
            raw_p = float(tel_dict.get("raw_pitch", 0.0))
            raw_r = abs(float(tel_dict.get("raw_roll", 0.0)))
            smooth_s = float(tel_dict.get("smooth_steer", 0.0))
            smooth_p = float(tel_dict.get("smooth_pitch", 0.0))
            spd_v = float(tel_dict.get("speed_uu", 0.0))
            om_v = float(tel_dict.get("rl_omega_norm", 0.0))
            pos_x = float(tel_dict.get("pos_x_uu", 0.0))
            pos_y = float(tel_dict.get("pos_y_uu", 0.0))
            pos_z = float(tel_dict.get("rl_pos_z", 0.0))
            air_f = 0.0 if tel_dict.get("rl_grounded", True) else 1.0
            bleed = 1.0 if tel_dict.get("friction_bleed", False) else 0.0
            cone_deg = float(tel_dict.get("speedflip_angle_deg", 0.0))
            cone_in = bool(tel_dict.get("speedflip_in_cone", False))
            flip_cancel = bool(tel_dict.get("rl_flip_cancel", False))
            boost_amt = float(tel_dict.get("rl_boost_amount", 100.0))
            src_name = str(tel_dict.get("source_name", ""))
        else:
            dt_ms = tel_dict.dt_ms
            d1 = abs(tel_dict.d_steer_dt)
            raw_s_signed = tel_dict.raw_steer
            raw_p = tel_dict.raw_pitch
            raw_r = abs(tel_dict.raw_roll)
            smooth_s = tel_dict.smooth_steer
            smooth_p = tel_dict.smooth_pitch
            spd_v = tel_dict.speed_uu
            om_v = tel_dict.rl_omega_norm
            pos_x = tel_dict.pos_x_uu
            pos_y = tel_dict.pos_y_uu
            pos_z = tel_dict.rl_pos_z
            air_f = 0.0 if tel_dict.rl_grounded else 1.0
            bleed = 1.0 if tel_dict.friction_bleed else 0.0
            cone_deg = tel_dict.speedflip_angle_deg
            cone_in = tel_dict.speedflip_in_cone
            flip_cancel = tel_dict.rl_flip_cancel
            boost_amt = tel_dict.rl_boost_amount
            src_name = tel_dict.source_name
        raw_s = -raw_s_signed if raw_s_signed < 0.0 else raw_s_signed
        raw_p_abs = -raw_p if raw_p < 0.0 else raw_p
        spd_n = 0.0 if spd_v < 0.0 else (1.0 if spd_v > 2300.0 else spd_v * (1.0 / 2300.0))
        om_n = 0.0 if om_v < 0.0 else (1.0 if om_v > 5.5 else om_v * (1.0 / 5.5))

        raw_mag = math.hypot(raw_s_signed, raw_p)
        smooth_mag = math.hypot(smooth_s, smooth_p)
        abs_smooth_s = abs(smooth_s)
        abs_smooth_p = abs(smooth_p)

        # Input-mapping block flags
        dz_block = (raw_mag > 0.015) and (smooth_mag <= 1e-6)
        axial_block = (
            ((raw_s > 0.015) and (abs_smooth_s <= 1e-6) and (raw_p_abs > 0.10))
            or ((raw_p_abs > 0.015) and (abs_smooth_p <= 1e-6) and (raw_s > 0.10))
        )
        crush_block = (raw_mag >= 0.20) and (smooth_mag < 0.06)
        sat_block = (max(abs_smooth_s, abs_smooth_p) >= 0.995) and (max(raw_s, raw_p_abs) < 0.95)
        any_block = dz_block or axial_block or crush_block or sat_block

        zone = _classify_arena_zone(pos_x, pos_y, pos_z)

        with self._lock:
            self._samples += 1
            n = self._samples

            # 1. Online exponentially-weighted Welford z-score anomaly detector
            if n == 1:
                self._dt_mean = dt_ms
                self._dt_var = 0.25
                self._d1_mean = d1
                self._d1_var = 1.0
                z_max = 0.0
            else:
                alpha = 0.03 if n > 30 else (1.0 / n)
                dt_diff = dt_ms - self._dt_mean
                dt_std = math.sqrt(max(0.04, self._dt_var))
                z_dt = abs(dt_diff) / dt_std
                self._dt_mean += alpha * dt_diff
                self._dt_var = (1.0 - alpha) * (self._dt_var + alpha * dt_diff * dt_diff)

                d1_diff = d1 - self._d1_mean
                d1_std = math.sqrt(max(0.25, self._d1_var))
                z_d1 = abs(d1_diff) / d1_std
                self._d1_mean += alpha * d1_diff
                self._d1_var = (1.0 - alpha) * (self._d1_var + alpha * d1_diff * d1_diff)
                z_max = z_dt if z_dt >= z_d1 else z_d1

            score = max(0.0, min(1.0, z_max / 6.0))
            self._anomaly_score = 0.7 * self._anomaly_score + 0.3 * score
            if n > 20 and z_max > 3.5:
                self._anomaly_count += 1

            # 2. Cosine-similarity maneuver pattern classifier
            if raw_s < 0.03 and raw_p_abs < 0.03 and spd_n < 0.03 and air_f == 0.0:
                best_name = "idle"
                best_sim = 1.0
            else:
                best_name = "idle"
                best_sim = -2.0
                a_norm = math.sqrt(
                    raw_s*raw_s + raw_p*raw_p + raw_r*raw_r
                    + spd_n*spd_n + om_n*om_n + air_f*air_f
                )
                if a_norm > 1e-9:
                    inv_a = 1.0 / a_norm
                    for name, b0, b1, b2, b3, b4, b5, b_norm in _MANEUVER_PROTOTYPES_NORMED:
                        if b_norm > 1e-9:
                            sim = (
                                raw_s*b0 + raw_p*b1 + raw_r*b2
                                + spd_n*b3 + om_n*b4 + air_f*b5
                            ) * (inv_a / b_norm)
                            if sim > best_sim:
                                best_sim = sim
                                best_name = name
            self._predicted = best_name
            self._confidence = max(0.0, min(1.0, best_sim))

            # Execution consistency score (0..100)
            target_c = 100.0 - 35.0 * self._anomaly_score - 25.0 * bleed
            self._consistency_ema = 0.96 * self._consistency_ema + 0.04 * max(0.0, min(100.0, target_c))

            # 3. Input-mapping block tracking
            self._block_active["deadzone_block"] = dz_block
            self._block_active["axial_cross_block"] = axial_block
            self._block_active["curve_crush_block"] = crush_block
            self._block_active["saturation_block"] = sat_block
            if dz_block:
                self._block_counts["deadzone_block"] += 1
            if axial_block:
                self._block_counts["axial_cross_block"] += 1
            if crush_block:
                self._block_counts["curve_crush_block"] += 1
            if sat_block:
                self._block_counts["saturation_block"] += 1

            # 4. Passive kinematic arena zone tracking
            self._arena_zone = zone
            self._arena_zone_counts[zone] = self._arena_zone_counts.get(zone, 0) + 1

            # 5. Per-skill live verification matrix
            skill_key = ""
            if active_maneuver in self._skills:
                skill_key = active_maneuver
            elif src_name.startswith("sim:"):
                suffix = src_name[4:]
                if suffix in self._skills:
                    skill_key = suffix
            elif best_name in self._skills:
                skill_key = best_name

            if skill_key:
                rec = self._skills[skill_key]
                rec["ticks"] += 1
                if smooth_mag > rec["max_smooth_mag"]:
                    rec["max_smooth_mag"] = round(smooth_mag, 4)
                if smooth_mag >= 0.12:
                    rec["active_arrow_ticks"] += 1
                if cone_in:
                    rec["cone_hits"] += 1
                if flip_cancel:
                    rec["flip_cancels"] += 1
                if boost_amt < rec["min_boost"]:
                    rec["min_boost"] = round(boost_amt, 2)
                if any_block:
                    rec["block_ticks"] += 1
                _evaluate_skill(skill_key, rec)

            # 6. Advisory deadzone & curve optimizer (read-only suggestion)
            near_dz = 1.0 if (0.005 < raw_s <= max(0.06, deadzone + 0.02)) else 0.0
            self._chatter_ema = 0.98 * self._chatter_ema + 0.02 * near_dz
            self._bleed_ema = 0.98 * self._bleed_ema + 0.02 * bleed
            if 10.0 <= cone_deg <= 65.0 and (tel_dict.get("rl_dodge_active") if isinstance(tel_dict, dict) else tel_dict.rl_dodge_active):
                self._cone_angle_ema = 0.90 * self._cone_angle_ema + 0.10 * cone_deg

            rec_dz = deadzone
            rec_k = current_k
            rec_kv = current_kv
            reasons: list[str] = []
            if self._chatter_ema > 0.25:
                rec_dz = min(0.18, round(deadzone + 0.01, 3))
                reasons.append("raise DZ to dampen near-zero drift")
            if self._bleed_ema > 0.18:
                rec_kv = min(5.0, round(current_kv + 0.3, 2))
                reasons.append("raise k(v) to reduce supersonic bleed")
            if self._cone_angle_ema < 29.0 and n > 60:
                rec_k = max(0.5, round(current_k - 0.2, 2))
                reasons.append("lower k to widen diagonal speedflip angle")
            elif self._cone_angle_ema > 43.0 and n > 60:
                rec_k = min(5.0, round(current_k + 0.2, 2))
                reasons.append("raise k to tighten diagonal speedflip angle")
            if crush_block:
                rec_k = max(0.5, round(current_k - 0.25, 2))
                reasons.append("curve crush detected: lower k or k(v)")

            self._rec_dz = rec_dz
            self._rec_k = rec_k
            self._rec_kv = rec_kv
            self._reason = "; ".join(reasons) if reasons else "Current tuning balanced"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            verified_count = sum(1 for r in self._skills.values() if r["verified"])
            return {
                "engine": "pure_stdlib_passive_ml_v2",
                "samples_seen": self._samples,
                "predicted_maneuver": self._predicted,
                "confidence": round(self._confidence, 3),
                "consistency_score": round(self._consistency_ema, 1),
                "anomaly_score": round(self._anomaly_score, 3),
                "anomaly_count": self._anomaly_count,
                "recommended_deadzone": self._rec_dz,
                "recommended_exp_k": self._rec_k,
                "recommended_speed_coupling": self._rec_kv,
                "recommendation_reason": self._reason,
                "mapping_blocks": {
                    "active": dict(self._block_active),
                    "counts": dict(self._block_counts),
                    "total_blocks": sum(self._block_counts.values()),
                },
                "arena_zone": {
                    "current": self._arena_zone,
                    "counts": dict(self._arena_zone_counts),
                    "source": "kinematic_only_no_memory_read",
                },
                "skill_verification": {
                    "verified_count": verified_count,
                    "total_skills": len(TRACKED_SKILLS),
                    "skills": {k: dict(v) for k, v in self._skills.items()},
                },
                "advisory_only": True,
            }

"""Auto Rocket League .replay mover (SHA-256 verified), pure-stdlib UE3 binary parser & JSON/CSV exporter."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
from typing import Any


def discover_demos_dir(custom_dir: Path | str | None = None) -> Path | None:
    """Locate Rocket League TAGame\\Demos folder (custom -> Documents -> OneDrive Documents)."""
    if custom_dir:
        return Path(custom_dir).expanduser()

    candidates: list[Path] = []
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        candidates.append(Path(user_profile) / "Documents" / "My Games" / "Rocket League" / "TAGame" / "Demos")
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        candidates.append(Path(onedrive) / "Documents" / "My Games" / "Rocket League" / "TAGame" / "Demos")
    candidates.append(Path.home() / "Documents" / "My Games" / "Rocket League" / "TAGame" / "Demos")

    for cand in candidates:
        if cand.is_dir():
            return cand
    return candidates[0] if candidates else None


class _BinaryReader:
    """Safe bounds-checked little-endian Unreal Engine 3 binary reader."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._len = len(data)
        self.pos = 0

    @property
    def remaining(self) -> int:
        return self._len - self.pos

    def _need(self, n: int) -> None:
        if n < 0 or self.pos + n > self._len:
            raise EOFError(f"Need {n} bytes at offset {self.pos} (len={self._len})")

    def read_bytes(self, n: int) -> bytes:
        self._need(n)
        out = self._data[self.pos : self.pos + n]
        self.pos += n
        return out

    def read_u8(self) -> int:
        return struct.unpack("<B", self.read_bytes(1))[0]

    def read_i32(self) -> int:
        return struct.unpack("<i", self.read_bytes(4))[0]

    def read_u32(self) -> int:
        return struct.unpack("<I", self.read_bytes(4))[0]

    def read_u64(self) -> int:
        return struct.unpack("<Q", self.read_bytes(8))[0]

    def read_f32(self) -> float:
        return struct.unpack("<f", self.read_bytes(4))[0]

    def read_fstring(self) -> str:
        """Read UE3 length-prefixed ANSI (length >= 0) or UTF-16LE (length < 0) FString."""
        length = self.read_i32()
        if length == 0:
            return ""
        if length > 0:
            if length > 16_777_216 or length > self.remaining:
                raise ValueError(f"Invalid ANSI FString length: {length}")
            raw = self.read_bytes(length)
            return raw[:-1].decode("latin-1", errors="replace") if raw.endswith(b"\x00") else raw.decode("latin-1", errors="replace")
        char_count = -length
        byte_count = char_count * 2
        if byte_count > 16_777_216 or byte_count > self.remaining:
            raise ValueError(f"Invalid UTF-16 FString length: {char_count}")
        raw = self.read_bytes(byte_count)
        return raw[:-2].decode("utf-16-le", errors="replace") if raw.endswith(b"\x00\x00") else raw.decode("utf-16-le", errors="replace")


def _read_properties(reader: _BinaryReader, max_props: int = 2048) -> dict[str, Any]:
    """Read UE3 typed property map terminated by 'None'."""
    props: dict[str, Any] = {}
    for _ in range(max_props):
        if reader.remaining < 4:
            break
        name = reader.read_fstring()
        if name == "None" or name == "":
            break
        prop_type = reader.read_fstring()
        size = reader.read_u64()

        if prop_type == "IntProperty":
            props[name] = reader.read_i32()
        elif prop_type == "FloatProperty":
            props[name] = reader.read_f32()
        elif prop_type in ("StrProperty", "NameProperty"):
            props[name] = reader.read_fstring()
        elif prop_type == "QWordProperty":
            props[name] = str(reader.read_u64())
        elif prop_type == "BoolProperty":
            props[name] = bool(reader.read_u8())
        elif prop_type == "ByteProperty":
            enum_type = reader.read_fstring()
            if enum_type == "None":
                props[name] = reader.read_u8()
            elif enum_type.startswith("OnlinePlatform_"):
                props[name] = enum_type
            elif enum_type == "OnlinePlatform" or size > 1:
                enum_val = reader.read_fstring()
                props[name] = enum_val
            else:
                if size == 0 and reader.remaining >= 4:
                    peek_len = struct.unpack_from("<i", reader._data, reader.pos)[0]
                    if 0 <= peek_len <= 128:
                        props[name] = reader.read_fstring()
                    else:
                        props[name] = reader.read_u8()
                else:
                    props[name] = reader.read_u8()
        elif prop_type == "ArrayProperty":
            count = reader.read_u32()
            if count > 4096:
                raise ValueError(f"ArrayProperty '{name}' count too large: {count}")
            items = [_read_properties(reader) for _ in range(count)]
            props[name] = items
        elif prop_type == "StructProperty":
            struct_type = reader.read_fstring()
            if size == 0:
                props[name] = {"_struct": struct_type, **_read_properties(reader)}
            else:
                raw_struct = reader.read_bytes(int(size))
                props[name] = {"_struct": struct_type, "_hex": raw_struct.hex()}
        else:
            if size > reader.remaining:
                raise ValueError(f"Unknown property '{name}' ({prop_type}) exceeds buffer")
            props[name] = reader.read_bytes(int(size)).hex()
    return props


def _normalize_player_stats(raw_stats: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_stats, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_stats:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "name": str(item.get("Name", "")),
                "platform": str(item.get("Platform", "")),
                "team": int(item.get("Team", 0)) if item.get("Team") is not None else 0,
                "score": int(item.get("Score", 0)) if item.get("Score") is not None else 0,
                "goals": int(item.get("Goals", 0)) if item.get("Goals") is not None else 0,
                "assists": int(item.get("Assists", 0)) if item.get("Assists") is not None else 0,
                "saves": int(item.get("Saves", 0)) if item.get("Saves") is not None else 0,
                "shots": int(item.get("Shots", 0)) if item.get("Shots") is not None else 0,
                "bot": bool(item.get("bBot", False)),
            }
        )
    return out


def _normalize_goals(raw_goals: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_goals, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_goals:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "frame": int(item.get("frame", item.get("Frame", 0))) if (item.get("frame") is not None or item.get("Frame") is not None) else 0,
                "player_name": str(item.get("PlayerName", "")),
                "player_team": int(item.get("PlayerTeam", 0)) if item.get("PlayerTeam") is not None else 0,
            }
        )
    return out


def parse_replay_bytes(raw: bytes, replay_file: str = "") -> dict[str, Any]:
    """Parse real UE3 Rocket League .replay binary header & body summary (zero fake curve extraction)."""
    sha256_hex = hashlib.sha256(raw).hexdigest()
    result: dict[str, Any] = {
        "replay_file": replay_file,
        "sha256": sha256_hex,
        "size_bytes": len(raw),
        "header_ok": False,
        "parse_error": "",
        "major_version": 0,
        "minor_version": 0,
        "net_version": None,
        "replay_type": "",
        "map_name": "",
        "player_name": "",
        "replay_name": "",
        "date": "",
        "match_type": "",
        "team_size": 0,
        "team0_score": 0,
        "team1_score": 0,
        "num_frames": 0,
        "record_fps": 0.0,
        "duration_s": 0.0,
        "goals": [],
        "player_stats": [],
        "keyframes_count": 0,
        "keyframes": [],
        "netstream_bytes": 0,
        "netstream_decoded": False,
        "properties": {},
    }

    if len(raw) < 20:
        result["parse_error"] = "File too small to be a UE3 .replay"
        return result

    try:
        reader = _BinaryReader(raw)
        header_size = reader.read_u32()
        _header_crc = reader.read_u32()
        header_start = reader.pos
        header_end = header_start + header_size
        if header_end > len(raw):
            result["parse_error"] = f"Header size {header_size} exceeds file length {len(raw)}"
            return result

        major = reader.read_u32()
        minor = reader.read_u32()
        net_version: int | None = None
        if major > 868 or (major == 868 and minor >= 18):
            net_version = reader.read_u32()
        replay_type = reader.read_fstring()

        # Parse properties strictly within header boundary slice
        hdr_slice = _BinaryReader(raw[reader.pos : header_end])
        props = _read_properties(hdr_slice)

        num_frames = int(props.get("NumFrames", 0) or 0)
        record_fps = float(props.get("RecordFPS", 0.0) or 0.0)
        duration_s = (num_frames / record_fps) if record_fps > 0.0 else 0.0

        result.update(
            {
                "header_ok": True,
                "major_version": major,
                "minor_version": minor,
                "net_version": net_version,
                "replay_type": replay_type,
                "map_name": str(props.get("MapName", "")),
                "player_name": str(props.get("PlayerName", "")),
                "replay_name": str(props.get("ReplayName", "")),
                "date": str(props.get("Date", "")),
                "match_type": str(props.get("MatchType", "")),
                "team_size": int(props.get("TeamSize", 0) or 0),
                "team0_score": int(props.get("Team0Score", 0) or 0),
                "team1_score": int(props.get("Team1Score", 0) or 0),
                "num_frames": num_frames,
                "record_fps": round(record_fps, 4),
                "duration_s": round(duration_s, 3),
                "goals": _normalize_goals(props.get("Goals")),
                "player_stats": _normalize_player_stats(props.get("PlayerStats")),
                "properties": props,
            }
        )

        # Safely attempt post-header body section parse (Levels, KeyFrames, NetStream size)
        if header_end + 8 <= len(raw):
            body_reader = _BinaryReader(raw[header_end:])
            try:
                body_size = body_reader.read_u32()
                _body_crc = body_reader.read_u32()
                if body_size <= body_reader.remaining + 8:
                    levels_count = body_reader.read_u32()
                    if levels_count <= 256:
                        for _ in range(levels_count):
                            body_reader.read_fstring()
                        kf_count = body_reader.read_u32()
                        if kf_count <= 50_000:
                            keyframes = []
                            for _ in range(kf_count):
                                t_s = body_reader.read_f32()
                                frame = body_reader.read_u32()
                                fpos = body_reader.read_u32()
                                keyframes.append({"time_s": round(t_s, 3), "frame": frame, "file_pos": fpos})
                            result["keyframes_count"] = kf_count
                            result["keyframes"] = keyframes[:200]
                        if body_reader.remaining >= 4:
                            ns_len = body_reader.read_u32()
                            if ns_len <= body_reader.remaining:
                                result["netstream_bytes"] = ns_len
            except (EOFError, ValueError, struct.error):
                # Newer patch layouts can shift trailing body tables; keep verified header intact
                pass
    except (EOFError, ValueError, struct.error) as exc:
        result["parse_error"] = str(exc)

    return result


def parse_replay_file(path: Path | str) -> dict[str, Any]:
    """Read and parse a .replay file from disk without modifying it."""
    p = Path(path)
    return parse_replay_bytes(p.read_bytes(), replay_file=p.name)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _unique_dest_path(directory: Path, filename: str) -> Path:
    dest = directory / filename
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    idx = 1
    while True:
        cand = directory / f"{stem}_{idx}{suffix}"
        if not cand.exists():
            return cand
        idx += 1


def export_replay_reports(parsed: dict[str, Any], out_dir: Path | str) -> dict[str, str]:
    """Export structured JSON, players CSV, and goals CSV for a single parsed replay."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(parsed.get("replay_file") or "replay").stem
    safe_stem = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in stem) or "replay"

    json_path = target_dir / f"{safe_stem}.json"
    players_csv = target_dir / f"{safe_stem}_players.csv"
    goals_csv = target_dir / f"{safe_stem}_goals.csv"

    json_path.write_text(json.dumps(parsed, indent=2, default=str), encoding="utf-8")

    with players_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Name", "Platform", "Team", "Score", "Goals", "Assists", "Saves", "Shots", "Bot"])
        for pl in parsed.get("player_stats", []):
            writer.writerow(
                [
                    pl.get("name", ""),
                    pl.get("platform", ""),
                    pl.get("team", 0),
                    pl.get("score", 0),
                    pl.get("goals", 0),
                    pl.get("assists", 0),
                    pl.get("saves", 0),
                    pl.get("shots", 0),
                    pl.get("bot", False),
                ]
            )

    with goals_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Frame", "TimeS", "PlayerName", "PlayerTeam"])
        fps = float(parsed.get("record_fps") or 0.0)
        for gl in parsed.get("goals", []):
            frame = int(gl.get("frame", 0))
            time_s = round(frame / fps, 3) if fps > 0.0 else 0.0
            writer.writerow([frame, time_s, gl.get("player_name", ""), gl.get("player_team", 0)])

    return {
        "json": str(json_path),
        "players_csv": str(players_csv),
        "goals_csv": str(goals_csv),
    }


def _compact_replay_summary(parsed: dict[str, Any], archived_path: str, export_paths: dict[str, str]) -> dict[str, Any]:
    return {
        "replay_file": parsed.get("replay_file", ""),
        "archived_path": archived_path,
        "sha256": parsed.get("sha256", ""),
        "size_bytes": parsed.get("size_bytes", 0),
        "header_ok": bool(parsed.get("header_ok", False)),
        "map_name": parsed.get("map_name", ""),
        "player_name": parsed.get("player_name", ""),
        "replay_name": parsed.get("replay_name", ""),
        "date": parsed.get("date", ""),
        "match_type": parsed.get("match_type", ""),
        "team0_score": parsed.get("team0_score", 0),
        "team1_score": parsed.get("team1_score", 0),
        "num_frames": parsed.get("num_frames", 0),
        "record_fps": parsed.get("record_fps", 0.0),
        "duration_s": parsed.get("duration_s", 0.0),
        "goals_count": len(parsed.get("goals", [])),
        "players_count": len(parsed.get("player_stats", [])),
        "keyframes_count": parsed.get("keyframes_count", 0),
        "netstream_bytes": parsed.get("netstream_bytes", 0),
        "netstream_decoded": bool(parsed.get("netstream_decoded", False)),
        "exports": export_paths,
        "parse_error": parsed.get("parse_error", ""),
    }


class ReplayPipelineWatcher:
    """Watches TAGame\\Demos, safely SHA-256 verifies Move/Copy, parses UE3 headers, and exports JSON/CSV."""

    def __init__(
        self,
        demos_dir: Path | str | None = None,
        archive_dir: Path | str = "replays/archive",
        exports_dir: Path | str = "exports/replays",
        action: str = "move",
        settle_polls: int = 2,
    ) -> None:
        self.demos_dir: Path | None = discover_demos_dir(demos_dir)
        self.archive_dir = Path(archive_dir)
        self.exports_dir = Path(exports_dir)
        self.action = action if action in ("move", "copy", "off") else "move"
        self.settle_polls = max(1, int(settle_polls))

        self._seen_sigs: dict[str, tuple[int, int, int]] = {}
        self._processed_hashes: set[str] = set()
        self._processed_paths: set[str] = set()
        self._summaries: list[dict[str, Any]] = []
        self._moved_count = 0
        self._copied_count = 0
        self._parsed_count = 0
        self._last_error = ""

    def _write_index(self) -> None:
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        index_json = self.exports_dir / "replays_index.json"
        summary_csv = self.exports_dir / "replays_summary.csv"
        index_json.write_text(json.dumps(self._summaries, indent=2), encoding="utf-8")
        with summary_csv.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                [
                    "ReplayFile",
                    "MapName",
                    "PlayerName",
                    "Date",
                    "MatchType",
                    "Team0Score",
                    "Team1Score",
                    "NumFrames",
                    "RecordFPS",
                    "DurationS",
                    "Goals",
                    "Players",
                    "KeyFrames",
                    "NetStreamBytes",
                    "NetStreamDecoded",
                    "SHA256",
                    "JSONPath",
                ]
            )
            for s in self._summaries:
                writer.writerow(
                    [
                        s.get("replay_file", ""),
                        s.get("map_name", ""),
                        s.get("player_name", ""),
                        s.get("date", ""),
                        s.get("match_type", ""),
                        s.get("team0_score", 0),
                        s.get("team1_score", 0),
                        s.get("num_frames", 0),
                        s.get("record_fps", 0.0),
                        s.get("duration_s", 0.0),
                        s.get("goals_count", 0),
                        s.get("players_count", 0),
                        s.get("keyframes_count", 0),
                        s.get("netstream_bytes", 0),
                        s.get("netstream_decoded", False),
                        s.get("sha256", ""),
                        s.get("exports", {}).get("json", ""),
                    ]
                )

    def _can_read_fully(self, path: Path) -> bool:
        try:
            with path.open("rb") as fh:
                fh.read(16)
            return True
        except OSError:
            return False

    def scan_once(self) -> list[dict[str, Any]]:
        """Scan Demos directory once; safely move/copy settled .replay files, parse, and export JSON/CSV."""
        if self.action == "off" or self.demos_dir is None or not self.demos_dir.is_dir():
            return []

        newly_processed: list[dict[str, Any]] = []
        try:
            candidates = sorted(self.demos_dir.glob("*.replay"))
        except OSError as exc:
            self._last_error = str(exc)
            return []

        for src in candidates:
            if not src.is_file():
                continue
            key = str(src.resolve())
            if self.action == "copy" and key in self._processed_paths:
                continue
            try:
                st = src.stat()
            except OSError:
                continue
            sig_size = int(st.st_size)
            sig_mtime = int(st.st_mtime_ns)
            prev = self._seen_sigs.get(key)
            if prev is not None and prev[0] == sig_size and prev[1] == sig_mtime:
                count = prev[2] + 1
            else:
                count = 1
            self._seen_sigs[key] = (sig_size, sig_mtime, count)
            if count < self.settle_polls or sig_size <= 0 or not self._can_read_fully(src):
                continue

            try:
                src_sha = _sha256_file(src)
                self.archive_dir.mkdir(parents=True, exist_ok=True)
                dest = _unique_dest_path(self.archive_dir, src.name)
                shutil.copy2(str(src), str(dest))
                dst_sha = _sha256_file(dest)
                if dst_sha != src_sha:
                    dest.unlink(missing_ok=True)
                    raise IOError(f"SHA-256 mismatch copying {src.name}: src={src_sha} dst={dst_sha}")

                if self.action == "move":
                    # Only unlink original AFTER destination SHA-256 matches identically
                    src.unlink()
                    self._moved_count += 1
                    self._seen_sigs.pop(key, None)
                else:
                    self._copied_count += 1
                    self._processed_paths.add(key)

                parsed = parse_replay_file(dest)
                parsed["replay_file"] = dest.name
                export_paths = export_replay_reports(parsed, self.exports_dir)
                summary = _compact_replay_summary(parsed, str(dest), export_paths)
                self._summaries.append(summary)
                if len(self._summaries) > 50:
                    self._summaries = self._summaries[-50:]
                self._processed_hashes.add(src_sha)
                self._parsed_count += 1
                self._last_error = ""
                newly_processed.append(summary)
            except (OSError, IOError, ValueError) as exc:
                self._last_error = str(exc)

        if newly_processed:
            self._write_index()
        return newly_processed

    def status(self) -> dict[str, Any]:
        exists = bool(self.demos_dir and self.demos_dir.is_dir())
        latest = self._summaries[-1] if self._summaries else None
        return {
            "demos_dir": str(self.demos_dir) if self.demos_dir else "",
            "demos_exists": exists,
            "archive_dir": str(self.archive_dir),
            "exports_dir": str(self.exports_dir),
            "action": self.action,
            "moved_count": self._moved_count,
            "copied_count": self._copied_count,
            "parsed_count": self._parsed_count,
            "last_error": self._last_error,
            "latest": latest,
            "recent": list(reversed(self._summaries[-10:])),
        }

# RL Delta-Curve Lab

> **Isolated, zero-Admin Rocket League Telemetry Cockpit, Live Mistake & Scoped Action Console, standalone pure LuaJIT/Lua 5.4 monitor, canonical RL physics, read-only `TAInput.ini` sync, auto `.replay` mover/exporter, and native Windows DirectX GPU Cockpit (`v2.2.0`).**

![Version: v2.2.0](https://img.shields.io/badge/Version-v2.2.0-00e5ff)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Lua 5.1 / LuaJIT / 5.4](https://img.shields.io/badge/Lua-5.1%20%7C%20LuaJIT%20%7C%205.4-2C2D72?logo=lua&logoColor=white)
![Windows: DirectX GPU Cockpit](https://img.shields.io/badge/Windows-DirectX%20GPU%20Cockpit-0078D6?logo=windows&logoColor=white)
![Telemetry: Passive Read-Only](https://img.shields.io/badge/Telemetry-Passive%20Read--Only-0ea5e9)
![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b)

---

## What's New in `v2.2.0`

- **Motorsport Night-Carbon Telemetry Cockpit (DirectX GPU HUD & Web Scope):**
  - Frameless transparent glass DirectX window (`WindowStyle.None`, `AllowsTransparency`, draggable titlebar, `OPACITY` slider, `TOP`, `CLICK`, `CONSOLE`, and `COMPACT HUD` strip).
  - 1-click glowing pill selectors for Input Source (`LIVE`, `XINPUT`, `KBM`, `SIM`), Scenarios, and all 7 response equations.
  - Dual ghost `speed_exp` envelope (`v=0` violet vs `v=2300` amber + live cyan curve), 240° radial Speed + inner Boost Tank tachometer, 2D Speedflip `30°–42°` polar cone radar, 3D Air `ω/5.5 rad/s` meters, and full-width fixed-scale (`0..12 ms`, `-25..+25 1/s`) oscilloscope.
- **Built-In `TELEMETRY & MISTAKE CONSOLE` + Scoped RL Action Recorder (`rl_curve_lab/diagnostics.py`):**
  - Real-time execution mistake detector (`SUPERSONIC_BOOST_WASTE`, `FRICTION_BLEED`, `SPEEDFLIP_CONE_MISS`, `DEADZONE_CHATTER`, `JITTER_SPIKE`, `OMEGA_SATURATION`) plus positive feedback (`SPEEDFLIP_CONE_HIT`, `FLIP_CANCEL_OK`) with concrete fix hints.
  - **`REC ACTIONS`** & **`LUAJIT CONSOLE`** buttons placed directly after **`REFILL BOOST TANK`** in both DirectX and Web UIs.
  - Captures **only** scoped Rocket League vehicle telemetry/actions (`steer`, `pitch`, `roll`, `throttle`, `boost`, `brake`, `jump`, `dodge` — never OS text keystrokes) to `logs/sessions/rl_session_*.jsonl`, `.csv`, and `exports/latest_session_luajit.lua`.
  - Safe local command bar (`help`, `mistakes`, `rec start|stop`, `luajit`, `mode`, `curve`, `dz`, `k`, `kv`, `tau`, `engine`, `export`, `scan`, `refill`, `status`, `clear`) routed exclusively over localhost `127.0.0.1` HTTP APIs (zero shell execution, zero `Process.Start` in `RLDeltaDxHud.cs`).
- **Standalone Pure LuaJIT / Lua 5.4 Diagnostic Console (`lua/rl_diagnostics.lua`, `lua/rl_console_monitor.lua`):**
  - Fast out-of-process ANSI console without PowerShell: `--live` (tails `logs/delta_telemetry.jsonl`), `--analyze [path]` (prints mistake breakdown & tuning fixes), and `--self-test`.
  - Multi-language 4096-LUT exports continue to write `curve_lut_4096.json`, `curve_lut_4096.hpp` (C++), `curve_lut_4096.rs` (Rust), `curve_lut_4096.lua` (Lua), and `TAInput_sync_snippet.ini`.

---

## Core Capabilities (`v2.0.0` – `v2.2.0`)

- **Normalized Exponential & Speed-Coupled Curves (`exponential`, `speed_exp`):** Smooth `k -> 0` Taylor limit `(exp(k*a) - 1) / (exp(k) - 1)` plus live speed coupling `k_eff(v) = clamp(k_base + k_speed * (v / 2300), -8, 8)`.
- **Full Canonical Rocket League Physics (`rl_curve_lab/rl_physics.py` & `lua/rl_physics.lua`):** `DefaultGravityZ = -650.0 uu/s²`, piecewise throttle (`1600 -> 160 -> 0 uu/s²`), boost (`991.67 uu/s²`), brake (`-3500`), coast (`-525`), boost economy (`100/3` per s = `3.0 s` full tank), Fast-Aerial vertical lift, and Flip Cancel.
- **Modular Pure Lua 5.1 / LuaJIT / 5.4 Engine (`lua/`):** `rl_curves.lua`, `rl_physics.lua`, `tainput_parser.lua`, `rl_delta_engine.lua`, `rl_diagnostics.lua`, `rl_console_monitor.lua`, `newton_curve_bridge.lua`, and `test_lua_engine.lua`.
- **Read-Only `TAInput.ini` Live Sync & Zero Fake Data (`rl_curve_lab/tainput_sync.py`):** Auto-discovers `TAGame\Config\TAInput.ini` read-only and never modifies Rocket League config files. `live` mode reports genuine `0.0` idle.
- **Auto Replay Pipeline & PowerShell Object Bridge (`rl_curve_lab/replay_pipeline.py` + `windows_dx_hud/RLReplayBridge.ps1`):** SHA-256 verified safe move from `TAGame\Demos` to `replays\archive\`, pure-stdlib UE3 binary header/body parser (`netstream_decoded = false`), and JSON/CSV exports.
- **Native Windows DirectX GPU Cockpit (`windows_dx_hud/RLDeltaDxHud.cs`):** Standalone out-of-process **WPF Direct3D Tier 2** cockpit compiled locally via `.NET Framework 4.x csc.exe` (strict C# 5.0, pure 7-bit ASCII, zero Admin).

---

## Verified Benchmarks (`v1.2.0` vs `v2.1.0`, Python 3.12, 20,000 ticks each)

| Workload | µs / tick | Theoretical Max Hz | Overhead vs 240 Hz (`4166 µs`) |
|---|---:|---:|---:|
| `v1.2.0` Baseline (`power` + Newton-Euler only) | **`18.214`** | **`54,903 Hz`** | `0.44%` |
| `v2.1.0` Direct (`speed_exp` + Full RL Physics + Engine) | **`110.735`** | **`9,031 Hz`** | `2.66%` |
| `v2.1.0` 4096-LUT (`exponential` + Full RL Physics + Engine) | **`99.510`** | **`10,049 Hz`** | `2.39%` |

*(To benchmark and self-test the pure LuaJIT / Lua 5.4 engine locally on Windows, run `luajit lua\test_lua_engine.lua` and `luajit lua\rl_console_monitor.lua --self-test`.)*

---

## Windows 11 Zero-Admin Quick Start (`D:\rl-delta-curve-lab`)

### Option 1 — Git Update + DirectX GPU Cockpit (Recommended)

```powershell
cd D:\rl-delta-curve-lab
git pull origin release/v1.0.0
powershell -ExecutionPolicy Bypass -File .\bootstrap_windows.ps1 -Ui dx -Mode live -Curve speed_exp
```

### Option 2 — Fresh Clone or Single-File Bundle

```powershell
git clone -b release/v1.0.0 https://github.com/userfn-git/rl-delta-curve-lab.git D:\rl-delta-curve-lab
cd D:\rl-delta-curve-lab
powershell -ExecutionPolicy Bypass -File .\bootstrap_windows.ps1
```

Or download the self-extracting bundle (defaults `-InstallDir` to `D:\rl-delta-curve-lab`):

```powershell
Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/userfn-git/rl-delta-curve-lab/release/v1.0.0/dist/RL-Delta-Curve-Lab-Setup.ps1" -OutFile "D:\RL-Delta-Curve-Lab-Setup.ps1"
powershell -ExecutionPolicy Bypass -File "D:\RL-Delta-Curve-Lab-Setup.ps1" -Ui dx -Mode live -Curve speed_exp
```

---

## Standalone LuaJIT Console Quick Usage

```powershell
# Live ANSI mistake & RL action monitor (no PowerShell needed inside loop)
luajit lua\rl_console_monitor.lua --live

# Analyze the latest recorded session or telemetry log
luajit lua\rl_console_monitor.lua --analyze

# Verify LuaJIT diagnostics & curve/physics math
luajit lua\rl_console_monitor.lua --self-test
luajit lua\test_lua_engine.lua
```

---

## Version History

| Version | Highlights |
|---|---|
| **`v2.2.0`** | Motorsport Night-Carbon Telemetry Cockpit (DirectX + Web), Live Mistake & Scoped Action Console (`REC ACTIONS` + `LUAJIT CONSOLE`), `rl_diagnostics.lua`, standalone `rl_console_monitor.lua` |
| `v2.1.0` | Modular pure Lua 5.1/LuaJIT/5.4 engine (`lua/`), Windows default path `D:\rl-delta-curve-lab` |
| `v2.0.0` | `exponential` & `speed_exp` curves, canonical RL physics (`g=-650`), read-only `TAInput.ini` sync, SHA-256 auto `.replay` mover/exporter, DirectX GPU HUD |

---

## Safety & Anti-Cheat Compliance

- **Zero DLL injection & zero DirectX `IDXGISwapChain` hooking** (out-of-process WPF Direct3D window).
- **Zero input injection** (`SendInput`, `SetWindowsHookEx`, `keybd_event`, `mouse_event`, virtual gamepads are never used).
- **Zero arbitrary keylogging** (session recording logs ONLY scoped Rocket League vehicle telemetry/actions).
- **Zero game memory access** (`OpenProcess`, `ReadProcessMemory`, `WriteProcessMemory`, `ffi.cdef` are never used).
- **Zero writes to Rocket League config files** (`TAInput.ini` and `Launch.log` are strictly read-only).
- **Zero shell execution in DirectX HUD** (`RLDeltaDxHud.cs` never calls `Process.Start`, `cmd.exe`, or `powershell`; `POST /api/luajit-console` launches the hardcoded `lua/rl_console_monitor.lua --live` script with `shell=False` and zero user arguments).
- **Verified replay moves** (`Move` unlinks the source `.replay` only after exact SHA-256 copy verification).
- **Zero Administrator rights required.**

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 `userfn-git`.

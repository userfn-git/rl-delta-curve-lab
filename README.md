# RL Delta-Curve Lab

> **Isolated, zero-Admin Rocket League response-curve, canonical RL physics, modular pure Lua 5.4 / LuaJIT engine, read-only `TAInput.ini` sync, auto `.replay` mover/exporter, and native Windows DirectX GPU HUD (`v2.1.0`).**

![Version: v2.1.0](https://img.shields.io/badge/Version-v2.1.0-8b5cf6)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Lua 5.1 / LuaJIT / 5.4](https://img.shields.io/badge/Lua-5.1%20%7C%20LuaJIT%20%7C%205.4-2C2D72?logo=lua&logoColor=white)
![Windows: DirectX GPU HUD](https://img.shields.io/badge/Windows-DirectX%20GPU%20HUD-0078D6?logo=windows&logoColor=white)
![Telemetry: Passive Read-Only](https://img.shields.io/badge/Telemetry-Passive%20Read--Only-0ea5e9)
![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b)

---

## What's New in `v2.1.0`

- **Modular Pure Lua 5.1 / LuaJIT / 5.4 Engine (`lua/`):** Complete 1-to-1 mathematical mirror of the Python physics and curve engine with zero C FFI, zero OS hooks, and zero input injection:
  - [`lua/rl_curves.lua`](lua/rl_curves.lua) — All 7 odd-symmetric curve families (`power`, `s_curve`, `dual_zone`, `cubic_bezier`, `newton_poly`, `exponential`, `speed_exp`), 2D `cross`/`circle` deadzones, pure Lua 4096-LUT compiler & sampler, RL curvature `κ(v)`, turning radius `R(v)`, torque leakage, and `30°–42°` Speedflip cone check.
  - [`lua/rl_physics.lua`](lua/rl_physics.lua) — Canonical RL piecewise Throttle/Boost/Brake/Coast, Boost economy (`100/3` per s + `1e-6` dust cutoff + supersonic waste counter), UE3 gravity `-650.0 uu/s²`, Fast-Aerial jump/hold/2nd-jump/boost `sin(pitch)` lift, exact `dt`-invariant asymmetric air torque/damping, spherical `‖ω‖ ≤ 5.5 rad/s` cap, Dodge & Flip Cancel.
  - [`lua/tainput_parser.lua`](lua/tainput_parser.lua) — Strictly read-only `TAInput.ini` parser (`GamepadDeadzone`, `DodgeInputThreshold`, `SteeringSensitivity`, `AerialSensitivity`, `PCBindings`, `GamepadBindings`).
  - [`lua/rl_delta_engine.lua`](lua/rl_delta_engine.lua) — Full stateful `DeltaCurveEngine` integrating curves, 4096-LUT hot recompile, exact `dt`-invariant smoothing, derivatives, RK2 planar pose, RL physics, Newton–Euler aero drag/power, and a 20,000-tick `benchmark()`.
  - [`lua/newton_curve_bridge.lua`](lua/newton_curve_bridge.lua) — Backward-compatible top-level facade re-exporting every symbolic function plus `curves`, `rl_physics`, `delta_engine`, and `tainput`.
  - [`lua/test_lua_engine.lua`](lua/test_lua_engine.lua) — Standalone Lua test, `PARITY_JSON` emitter (for `< 1e-9` Python↔Lua parity), and 20,000-tick benchmark (`lua5.4 lua/test_lua_engine.lua`).
- **Windows Default Install Path Changed to `D:\rl-delta-curve-lab`:** The self-extracting bundle now defaults `-InstallDir` to `D:\rl-delta-curve-lab` when drive `D:\` exists (falling back to the current directory only if `D:\` is absent).

---

## Core Capabilities (`v2.0.0` + `v2.1.0`)

- **Normalized Exponential & Speed-Coupled Curves (`exponential`, `speed_exp`):** Smooth `k -> 0` Taylor limit `(exp(k*a) - 1) / (exp(k) - 1)` plus live speed coupling `k_eff(v) = clamp(k_base + k_speed * (v / 2300), -8, 8)`.
- **Full Canonical Rocket League Physics (`rl_curve_lab/rl_physics.py` & `lua/rl_physics.lua`):** Shared single physics engine across all customization profiles (`--profile-json`, `TAInput.ini`, `CurveConfig`). Canonical `DefaultGravityZ = -650.0 uu/s²`, piecewise throttle (`1600 -> 160 -> 0 uu/s²`), boost (`991.67 uu/s²`), brake (`-3500`), coast (`-525`), boost economy (`100/3` per s = `3.0 s` full tank), Fast-Aerial vertical lift, and Flip Cancel.
- **Read-Only `TAInput.ini` Live Sync & Zero Fake Data (`rl_curve_lab/tainput_sync.py`):** Auto-discovers `TAGame\Config\TAInput.ini` (Documents + OneDrive), hot-syncs real deadzones/sensitivities/KBM bindings, writes reviewable `exports/TAInput_sync_snippet.ini`, and never modifies Rocket League's config files. `live` mode reports genuine `0.0` idle (zero fake sine waves).
- **Auto Replay Pipeline & PowerShell Object Bridge (`rl_curve_lab/replay_pipeline.py` + `windows_dx_hud/RLReplayBridge.ps1`):** SHA-256 verified safe move from `TAGame\Demos` to `replays\archive\`, pure-stdlib UE3 binary header/body parser (`netstream_decoded = false`), JSON/CSV exports, and clean PowerShell `[PSCustomObject]` hydration (`Move-RLReplayFile`, `Import-RLReplayObject`, `Sync-RLReplayToLab`).
- **Native Windows DirectX GPU HUD (`windows_dx_hud/RLDeltaDxHud.cs`):** Standalone out-of-process **WPF Direct3D Tier 2** window with optional translucent **Always-On-Top HUD Overlay** & `Click-Through`, built locally via `.NET Framework 4.x csc.exe` (zero browser, zero DLL injection, zero Admin).

---

## Verified Benchmarks (`v1.2.0` vs `v2.1.0`, Python 3.12, 20,000 ticks each)

| Workload | µs / tick | Theoretical Max Hz | Overhead vs 240 Hz (`4166 µs`) |
|---|---:|---:|---:|
| `v1.2.0` Baseline (`power` + Newton-Euler only) | **`18.214`** | **`54,903 Hz`** | `0.44%` |
| `v2.1.0` Direct (`speed_exp` + Full RL Physics + Engine) | **`110.735`** | **`9,031 Hz`** | `2.66%` |
| `v2.1.0` 4096-LUT (`exponential` + Full RL Physics + Engine) | **`99.510`** | **`10,049 Hz`** | `2.39%` |

*(To benchmark the pure Lua engine locally on Windows or Linux with Lua 5.4 / LuaJIT installed, run `lua5.4 lua/test_lua_engine.lua` or `luajit lua/test_lua_engine.lua`.)*

---

## Windows 11 Zero-Admin Quick Start (`D:\rl-delta-curve-lab`)

### Option 1 — Git Clone / Update + DirectX GPU HUD (Recommended)

```powershell
$dir = "D:\rl-delta-curve-lab"
if (Test-Path "$dir\.git") {
    Set-Location $dir
    git fetch origin release/v1.0.0
    git reset --hard origin/release/v1.0.0
} else {
    git clone -b release/v1.0.0 https://github.com/userfn-git/rl-delta-curve-lab.git $dir
    Set-Location $dir
}
powershell -NoExit -ExecutionPolicy Bypass -File .\bootstrap_windows.ps1 -Ui dx -Mode live -Curve speed_exp -ReplayAction move
```

### Option 2 — Single-File Zero-Admin Bundle (No `git` Required)

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$out = "D:\RL-Delta-Curve-Lab-Setup.ps1"
Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/userfn-git/rl-delta-curve-lab/release/v1.0.0/dist/RL-Delta-Curve-Lab-Setup.ps1" -OutFile $out
powershell -NoExit -ExecutionPolicy Bypass -File $out -Ui dx -Mode live -Curve speed_exp -ReplayAction move
```

*(The bundle defaults `-InstallDir` to `D:\rl-delta-curve-lab` automatically whenever `D:\` exists. Add `-HudOverlay` to start in compact translucent overlay mode, or `-Ui web -OpenBrowser` for the fallback HTML5 scope.)*

---

## Pure Lua 5.4 / LuaJIT Quick Usage

```lua
local lab = require("lua.newton_curve_bridge")

local eng = lab.delta_engine.DeltaCurveEngine.new({
    config = { family = "speed_exp", deadzone = 0.05, exp_k = 2.5, speed_coupling = 2.5 },
    tau_s = 0.0,
    use_lut = false,
})

local tel = eng:step({
    steer = 0.57, pitch = 0.82, roll = 0.15,
    throttle = 1.0, boost = true, jump = true,
    integrate_speed = true,
}, 1.0 / 240.0)

print(tel.speed_uu, tel.effective_exp_k, tel.rl_boost_amount, tel.rl_omega_norm)
```

---

## Safety & Anti-Cheat Compliance

- **Zero DLL injection & zero DirectX `IDXGISwapChain` hooking** (DirectX HUD is an independent out-of-process WPF Direct3D window).
- **Zero input injection** (`SendInput`, `SetWindowsHookEx`, `keybd_event`, `mouse_event`, virtual gamepads are never used).
- **Zero game memory access** (`OpenProcess`, `ReadProcessMemory`, `WriteProcessMemory`, `ffi.cdef` are never used).
- **Zero writes to Rocket League config files** (`TAInput.ini` and `Launch.log` are opened strictly read-only).
- **Verified replay moves** (`Move` unlinks the source `.replay` only after exact SHA-256 copy verification).
- **Zero Administrator rights required.**

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 `userfn-git`.

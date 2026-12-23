# RL Delta-Curve Lab

> **Isolated, zero-Admin Rocket League response-curve, canonical RL physics, read-only `TAInput.ini` sync, auto `.replay` mover/exporter, and native Windows DirectX GPU HUD (`v2.0.0`).**

![Version: v2.0.0](https://img.shields.io/badge/Version-v2.0.0-8b5cf6)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Dependencies: stdlib only](https://img.shields.io/badge/Dependencies-stdlib%20only-22c55e)
![Windows: DirectX GPU HUD](https://img.shields.io/badge/Windows-DirectX%20GPU%20HUD-0078D6?logo=windows&logoColor=white)
![Telemetry: Passive Read-Only](https://img.shields.io/badge/Telemetry-Passive%20Read--Only-0ea5e9)
![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b)

---

## What's New in `v2.0.0`

- **Normalized Exponential & Speed-Coupled Curves (`exponential`, `speed_exp`):** Smooth `k -> 0` Taylor limit `(exp(k*a) - 1) / (exp(k) - 1)` plus live speed coupling `k_eff(v) = clamp(k_base + k_speed * (v / 2300), -8, 8)`.
- **Full Canonical Rocket League Physics (`rl_curve_lab/rl_physics.py`):**
  - Shared single physics engine across all customization profiles (`--profile-json`, `TAInput.ini`, `CurveConfig`).
  - Piecewise ground Throttle curve (`1600 -> 160 -> 0 uu/s²` at `0/1400/1410 uu/s`), Boost (`991.67 uu/s²`), Braking (`-3500 uu/s²`), and Coasting (`-525 uu/s²`).
  - **Boost Economy:** Finite `0..100` tank burning exactly `100/3` (`33.3333`) per second (`3.0 s` full burn, configurable `infinite_boost`), plus supersonic boost-waste tracking (`>= 2295 uu/s`).
  - **Canonical Gravity & Fast-Aerial Lift:** UE3 `DefaultGravityZ = -650.0 uu/s²`, first-jump impulse (`291.67 uu/s`), jump hold (`1458.33 uu/s²` up to `0.2 s`), second-jump impulse (`+291.67 uu/s` within `1.25 s`), pitch-angle vertical boost thrust (`991.67 * sin(pitch)`), continuous analog air roll, exact `dt`-invariant asymmetric air torque/damping (`Roll=38.34/4.47`, `Pitch=12.15/2.79*(1-|u|)`, `Yaw=9.11/1.88*(1-|u|)`), spherical `‖ω‖ ≤ 5.5 rad/s` cap, Dodge impulse, and **Flip Cancel** (opposing pitch zeroes `wy` while keeping roll `wx` alive).
- **Read-Only `TAInput.ini` Live Sync & Zero Fake Data (`rl_curve_lab/tainput_sync.py`):**
  - Auto-discovers `%USERPROFILE%\Documents\My Games\Rocket League\TAGame\Config\TAInput.ini` (with OneDrive fallback), parses deadzones/sensitivities/KBM bindings, hot-syncs into the engine, and writes a reviewable `exports/TAInput_sync_snippet.ini` (**never writes to Rocket League's config folder**).
  - `live` / `auto` modes read real XInput + scoped `TAInput.ini`-bound KBM gameplay controls with real integrated speed and **zero fake sine-wave fallback** (idle reports `0.0`).
- **Auto Replay Pipeline & PowerShell Object Bridge (`rl_curve_lab/replay_pipeline.py` + `windows_dx_hud/RLReplayBridge.ps1`):**
  - Watches `TAGame\Demos`, waits for file-size stability and unlock, verifies exact SHA-256 copy match, and safely moves (`-ReplayAction move`) `.replay` files into `replays/archive/` without deleting originals before verification.
  - Pure-stdlib UE3 binary parser reads real header properties (`MapName`, `PlayerName`, `Team0Score`, `Team1Score`, `NumFrames`, `RecordFPS`, `Goals`, `PlayerStats`), `KeyFrames`, and `NetStream` byte count (honestly setting `netstream_decoded = false` — zero fabricated stick curves).
  - Exports `<stem>.json`, `<stem>_players.csv`, `<stem>_goals.csv`, `replays_index.json`, and `replays_summary.csv` into `exports/replays/`.
  - `RLReplayBridge.ps1` provides `Move-RLReplayFile`, `Import-RLReplayObject` (`ConvertFrom-Json` / `Import-Csv` -> `[PSCustomObject]`), and `Sync-RLReplayToLab` (clean PowerShell object hydration — zero game-process or memory injection).
- **Native Windows DirectX GPU HUD (`windows_dx_hud/RLDeltaDxHud.cs`):**
  - Standalone out-of-process **WPF Direct3D hardware-accelerated window** (`RenderCapability.Tier >> 16`, Tier 2 GPU) with compact translucent **Always-On-Top HUD Overlay** & `Click-Through` toggle — compiled on Windows via built-in `.NET Framework 4.x csc.exe` (zero downloads, zero browser, zero DLL injection, zero Admin).
  - Fixed-scale `dt ms [0..12]` (amber) and `d(steer)/dt [-25..+25 1/s]` (cyan) plot with legend (no auto-scale jumping), `Mode: live / sim` separation, and live `TAInput.ini` / Replay Pipeline banner.

---

## Verified Benchmarks (`v1.2.0` vs `v2.0.0`, 20,000 ticks each)

Measured directly in `.venv` (Python 3.12) via `.venv/bin/python -m rl_curve_lab.benchmark`:

| Workload | µs / tick | Theoretical Max Hz | Overhead vs 240 Hz (`4166 µs`) |
|---|---:|---:|---:|
| `v1.2.0` Baseline (`power` + Newton-Euler only) | **`18.214`** | **`54,903 Hz`** | `0.44%` |
| `v2.0.0` Direct (`speed_exp` + Full RL Physics + Engine) | **`110.735`** | **`9,031 Hz`** | `2.66%` |
| `v2.0.0` 4096-LUT (`exponential` + Full RL Physics + Engine) | **`99.510`** | **`10,049 Hz`** | `2.39%` |

| Verification Check | Result |
|---|---|
| Unit & integration test suite (`tests/test_delta_lab.py`) | **23 / 23 PASS (`OK`)** |
| Roslyn C# 5.0 compile check (`windows_dx_hud/RLDeltaDxHud.cs`) | **0 Errors** (`/langversion:5`) |
| Pure 7-bit ASCII check (`.ps1` + `.cs` + bundle) | **PASS** |
| `dt`-invariance across `60 / 120 / 240 / 1000 Hz` (smoothing / RL air) | **`2.22e-16`** / **`2.10e-13`** |
| 4096-LUT max abs error (`power` / `exponential` / `speed_exp` / `newton_poly`) | `3.13e-06` / `7.18e-06` / `2.34e-06` / `1.41e-05` |
| Headless 240 Hz `speed_exp` smoke run (`243` ticks) | **`239.99 Hz`** (`dt_avg = 4.1668 ms`, `p99 = 4.6974 ms`) |

*(Architectural note: `v1.2.0` ran only `evaluate_stick_2d + NewtonEulerSolver.step`, while `v2.0.0` runs the full thread-safe `DeltaCurveEngine.step` including Boost economy, Fast-Aerial Z lift, spherical `5.5 rad/s` air torque/damping, Dodge/Flip-Cancel, RK2 pose, and `TickTelemetry` — still under `2.7%` of a `240 Hz` budget.)*

---

## Windows 11 Zero-Admin Quick Start

### Option 1 — Git Clone / Update + DirectX GPU HUD (Recommended)

```powershell
$dir = "C:\Users\Public\rl-delta-curve-lab"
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
$out = "C:\Users\Public\RL-Delta-Curve-Lab-Setup.ps1"
Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/userfn-git/rl-delta-curve-lab/release/v1.0.0/dist/RL-Delta-Curve-Lab-Setup.ps1" -OutFile $out
powershell -NoExit -ExecutionPolicy Bypass -File $out -InstallDir "C:\Users\Public\rl-delta-curve-lab" -Ui dx -Mode live -Curve speed_exp -ReplayAction move
```

Add `-HudOverlay` to launch straight into the compact translucent Always-On-Top DirectX strip, or `-Ui web -OpenBrowser` for the fallback HTML5 Web Scope.

---

## Pro-Player JSON Profiles (`--profile-json`)

Both defensive and offensive styles share the exact same canonical RL physics engine (`rl_physics.py`) and differ only in customization profiles. Paste real Liquipedia values into a copy of [`profiles/pro_profile_template.json`](profiles/pro_profile_template.json) (no fabricated player numbers are shipped):

```powershell
.\.venv\Scripts\python.exe launch_rl_delta_lab.py --ui dx --mode live --profile-json profiles\my_player.json
```

---

## PowerShell Replay Bridge (`windows_dx_hud/RLReplayBridge.ps1`)

```powershell
Import-Module .\windows_dx_hud\RLReplayBridge.ps1
$obj = Import-RLReplayObject -ReplayJsonPath .\exports\replays\match.json
$obj.Players | Format-Table Name, Team, Score, Goals, Saves
Sync-RLReplayToLab -Port 8765
```

---

## Local HTTP / SSE Control Plane (`127.0.0.1:8765`)

| Method & Endpoint | Description |
|---|---|
| `GET /` | Fallback HTML5 Canvas Web Scope |
| `GET /api/state` | Live telemetry, `tainput`, `replays`, `lut`, `stats`, `curve_points` |
| `GET /api/stream` | SSE JSON stream (`~25 Hz`) consumed by DirectX HUD & Web Scope |
| `GET /api/replays` | Replay Pipeline status, archived counts, recent parsed replays |
| `POST /api/replays/scan` | Trigger immediate replay move/parse/export scan |
| `POST /api/config` | Hot-reload mode, curve family, `exp_k`, `speed_coupling`, `deadzone`, `tau_ms`, `refill_boost` |
| `POST /api/engine` | Toggle passive engine stepping & bridge (`{"enabled": true\|false}`) |
| `POST /api/export-lut` | Export 4096-LUT (`.json`/`.hpp`/`.rs`/`.lua`) + `exports/TAInput_sync_snippet.ini` |

---

## Safety & Anti-Cheat Compliance

- **Zero DLL injection & zero DirectX `IDXGISwapChain` hooking** (DirectX HUD is a standalone out-of-process WPF Direct3D window).
- **Zero input injection** (`SendInput`, `SetWindowsHookEx`, `keybd_event`, `mouse_event`, virtual gamepads are never used).
- **Zero game memory access** (`OpenProcess`, `ReadProcessMemory`, `WriteProcessMemory` are never used).
- **Zero writes to Rocket League config files** (`TAInput.ini` and `Launch.log` are opened strictly read-only).
- **Verified replay moves** (`Move` unlinks the source `.replay` only after exact SHA-256 copy verification).
- **Zero Administrator rights required.**

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 `userfn-git`.

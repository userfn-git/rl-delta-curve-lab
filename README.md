# RL Delta-Curve Lab

> **Isolated, zero-Admin, 100% passive Rocket League response-curve, 4096-LUT, delta-time (`dt`) kinematic engine, 1-Trunk/4-Bridge/4-Local-Layer telemetry database, passive ML verifier, standalone LuaJIT/Lua 5.4 monitor, Console-First Web Scope, and native Windows DirectX GPU Cockpit (`v2.2.1`).**

![Version: v2.2.1](https://img.shields.io/badge/Version-v2.2.1-00e5ff)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Lua 5.1 / LuaJIT / 5.4](https://img.shields.io/badge/Lua-5.1%20%7C%20LuaJIT%20%7C%205.4-2C2D72?logo=lua&logoColor=white)
![Dependencies: stdlib only](https://img.shields.io/badge/Dependencies-stdlib%20only-22c55e)
![Windows: DirectX GPU Cockpit](https://img.shields.io/badge/Windows-DirectX%20GPU%20Cockpit-0078D6?logo=windows&logoColor=white)
![Telemetry: Passive Read-Only](https://img.shields.io/badge/Telemetry-Passive%20Read--Only-0ea5e9)
![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b)

---

## Overview & Key Highlights

**RL Delta-Curve Lab** gives you a self-contained, reproducible lab to analyze, compare, visualize, verify, and compile controller response curves and delta-time (`dt`) kinematics tailored to Rocket League — **without modifying the game, injecting DLLs/input, or requiring Administrator privileges**.

- **3.08× Faster Hot-Path Engine (`v2.2.1`):** Recovers and beats the `v1.2.0` baseline (`10.8–12.3 µs/tick` baseline, `34.8 µs/tick` full `speed_exp` + RL physics, `86.1 µs/tick` complete live pipeline including Diagnostics + ML Advisor + 4-Layer DB ingest) while preserving **bit-exact checksums** and **`dt`-invariance (`2.22e-16`)**.
- **Zero External Dependencies:** Pure Python 3.10+ standard library (`ctypes`, `sqlite3`, `http.server`, `threading`, `hashlib`, `math`, `json`).
- **4-Interface Shared Single-Snapshot Broadcast:**
  - **DirectX GPU Cockpit (`RLDeltaDxHud.cs`):** Borderless-Fullscreen-safe overlay (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT`), lock-free `Interlocked` SSE coalescing, pre-cached WPF brushes, Dual-Vector Polar Radar, and **3 visual telemetry styles (`CYBER`, `THERMAL` heatmap ramp, `X-RAY` wireframe)**.
  - **Web Console-First (`?view=console`, default):** Ultra-lightweight command & status dashboard (zero `<canvas>` redraws when hidden) with 60 ms debounced sliders and continuous pill sync.
  - **Web Charts Window (`?view=charts` / `?view=full`):** Dedicated pop-out curve, tachometer, dual-vector radar, air omega, and fixed-scale oscilloscope view.
  - **LuaJIT / UDP Monitor (`127.0.0.1:9090`):** Pure portable Lua 5.1 / LuaJIT / 5.4 engine & ANSI console (`--live`, `--analyze`, `--self-test`).
- **1 Main Trunk Bridge + 4 Isolated Sub-Bridges → 4 Local Layers (`data_layers.py`):**
  - `MainTrunkBridge` dispatches every tick with strict 1-to-1 field parity (including moving-point trace: `ema_alpha`, `point_pull_delta`, `effective_exp_k`, `curvature_inv_uu`) into:
    - **L1 (`L1RamBridge`):** Hot 512-sample RAM ring + shared broadcast cache metrics.
    - **L2 (`L2JsonlBridge`):** Rotating raw JSONL stream (25 MB cap, `WinError 32`-resilient recovery).
    - **L3 (`L3SqliteBridge`):** Normalized local SQLite WAL store (`logs/rl_telemetry_l3.sqlite3`, lazy-opened on `flush()`).
    - **L4 (`L4AnalyticsBridge`):** Gold session aggregates + `exports/l4_analytics_latest.json`.
- **Stability, Focus Gate & Anti-Ping-Spike Fixes (`v2.2.1`):**
  - Eliminates the 1–2 minute Windows freeze (`WinError 32` rotation crash, `.NET DefaultConnectionLimit == 2`, per-frame brush leaks, un-coalesced `Dispatcher.BeginInvoke`).
  - Eliminates mid-match CPU/Defender ping spikes (replaces busy-wait spin with clean low-latency `sleep`, throttles bridge disk writes to `2 Hz` vs `20 Hz` UDP, throttles replay scans to `2.5 s`).
  - Focus-gates `TAInputKbmReader` to **Rocket League only** (`GetForegroundWindow` + `GetWindowTextW` — zero phantom HUD/browser clicks) and auto-scans XInput slots `0..3` with desk-drift threshold.
  - Adds passive Rocket League server/region/endpoint status (`GET /api/rl-status` from `Launch.log`).
- **All 5 Calibrated Skills + Passive ML Verifier & Block Detector (`ml_advisor.py`):**
  - Calibrated `speedflip` (hits `30°–42°` cone under default `speed_exp`!), `supersonic_drift`, `micro_dribble`, `half_flip`, and `full_sweep` with Dual-Vector Polar Radar (`RAW` dashed + `CURVED` arrowhead + 16-pt trail).
  - Real-time input-mapping block detection (`deadzone_block`, `axial_cross_block`, `curve_crush_block`, `saturation_block`), passive kinematic arena zone mapping (`MIDFIELD`, `SIDE_WALL_BLOCK`, `BACKBOARD_BLOCK`, `GOAL_BOX`, `CEILING_BLOCK`), and live 5-skill verification matrix.
- **Strict Rules, Stream Algorithms & Safe Internal DI (`runtime_rules.py`, `stream_algorithms.py`, `di_pipeline.py`):**
  - Enforced loopback-only `passive_only = True` rules + thread heartbeat watchdog + auto-recovery.
  - Median-3 ingress spike filter, bounded circular EMA jitter buffer, per-interface pacing profiles, and token-bucket egress shapers.
  - Internal `ServiceContainer`, exception-isolated `TelemetryHookPipeline`, **`sim`-only `SyntheticSignalInjector`** (no-op in `live`/`xinput`/`kbm`), and strictly passive 4-slot-per-button `QuadBindingProfile` schema (`tap`, `hold`, `double_tap`, `modifier_combo`).

---

## System Architecture

```mermaid
flowchart TD
    XI["XInputReader (Slots 0..3, read-only)"] --> ING["Ingress Filter + Rules + DI Hooks"]
    KB["TAInputKbmReader (RL Focus-Gated)"] --> ING
    SIM["ManeuverSimulator (5 Calibrated Skills)"] --> INJ["SyntheticSignalInjector (SIM-ONLY)"] --> ING
    LW["LaunchLogWatcher (Map & Server Status)"] --> ENG["DeltaCurveEngine (240 Hz, Lock-Free LUT)"]
    ING --> ENG
    ENG --> DIAG["Diagnostics + PassiveMLAdvisor (Verifier/Blocks/Zones)"]
    ENG --> TRUNK["MainTrunkBridge"]
    TRUNK --> B1["L1RamBridge -> Hot RAM + Shared Cache"]
    TRUNK --> B2["L2JsonlBridge -> Rotating JSONL (25 MB)"]
    TRUNK --> B3["L3SqliteBridge -> Local SQLite WAL"]
    TRUNK --> B4["L4AnalyticsBridge -> Gold Aggregates JSON"]
    B1 --> SSE["WebScopeServer Shared SSE Cache (127.0.0.1:8765)"]
    SSE --> DX["DirectX GPU HUD (CYBER / THERMAL / X-RAY)"]
    SSE --> WC["Web Console (?view=console default)"]
    SSE --> WV["Web Charts (?view=charts / ?view=full)"]
    ENG --> UDP["TelemetryBridge UDP:9090 (Token Bucket)"] --> LUA["LuaJIT / Lua 5.4 Monitor"]
```

---

## Mathematical Model

### 1. Deadzone, Odd-Symmetric Response & Moving-Point Pipeline

Every input tick evaluates:

1. **Deadzone (`apply_deadzone_1d` / `apply_deadzone_2d`):** Axial (`cross`, Rocket League default) or radial (`circle`) rescaling to `[-1, 1]` with exact upper-bound snap `|x| >= 1 => ±1.0`.
2. **Speed-Coupled Curvature (`effective_speed_exp_k`):**

   $$k_{\text{eff}}(v) = \operatorname{clamp}\!\left(k_{\text{base}} + k_{\text{speed}} \cdot \operatorname{clamp}\!\left(\frac{v}{2300}, 0, 1\right), -8, 8\right)$$

3. **Normalized Response (`eval_exponential` / `eval_speed_exp`):**

   $$f(a, v) = \frac{e^{k_{\text{eff}}(v)\cdot a} - 1}{e^{k_{\text{eff}}(v)} - 1} \quad \text{with smooth Taylor limit } a\!\left(1 + \frac{1}{2}k(a-1)\right) \text{ as } k \to 0$$

   Also supports `power`, `s_curve`, `dual_zone`, `cubic_bezier` (28-step bisection), and `newton_poly` (Newton divided differences).
4. **`dt`-Invariant Exponential Smoothing (Moving-Point Pull):**

   $$\alpha = 1 - e^{-\Delta t / \tau}, \qquad \Delta p = c_t - y_{t-1}, \qquad y_t = y_{t-1} + \alpha \cdot \Delta p$$

   Logged directly into L2 JSONL, L3 SQLite, and L4 aggregates as `ema_alpha`, `point_pull_delta`, `effective_exp_k`, and `curvature_inv_uu`.
5. **Canonical Rocket League Physics & Newton-Euler (`rl_physics.py`, `newton_euler.py`):**
   - `DefaultGravityZ = -650.0 uu/s²`, piecewise throttle (`1600 → 160 → 0 uu/s²`), boost (`991.67 uu/s²`, `100/3` burn/s), Fast-Aerial vertical boost projection, spherical angular cap `‖ω‖ ≤ 5.5 rad/s`, Flip Cancel (`wy = 0`), quadratic aero drag, and RK2 midpoint pose integration.

---

## Verified Benchmarks (`v2.2.0` vs `v2.2.1`, Python 3.12, 20,000 ticks each)

| Workload | `v2.2.0` µs / tick | **`v2.2.1` µs / tick** | Theoretical Max Hz | Overhead vs 240 Hz (`4166 µs`) | Speedup |
|---|---:|---:|---:|---:|---:|
| `v1.2.0` Baseline (`power` + Newton-Euler) | `17.309` | **`12.308`** | `81,248 Hz` | `0.30%` | `1.41×` |
| Direct (`speed_exp` + Full RL Physics) | `107.322` | **`34.798`** | `28,737 Hz` | `0.84%` | **`3.08×`** |
| 4096-LUT (`exponential` + Full RL Physics) | `97.493` | **`34.009`** | `29,404 Hz` | `0.82%` | **`2.87×`** |
| **Live Pipeline (Engine + Diag + ML + 4-Layer)** | — | **`86.098`** | `11,615 Hz` | `2.07%` | Faster than bare `v2.2.0` |

- **Exact Determinism (Checksums Unchanged):** `2844159.6804`, `2569711.2342`, `2542461.508`
- **4096-LUT Max Abs Error:** `power = 3.13e-6`, `exponential = 7.18e-6`, `speed_exp = 2.34e-6`, `newton_poly = 1.41e-5`
- **`dt`-Invariance (`60–1000 Hz`):** `max_smoothing_err = 2.22e-16`, `max_rl_air_err = 2.10e-13`

---

## Windows 11 Zero-Admin Quick Start

Requires **Git** and **real Python 3.10+** (not the Microsoft Store `WindowsApps` stub).

### Fresh Install (Clone + Launch)
```powershell
$RepoDir = "G:\userfn-git\repos\rl-delta-curve-lab"
if (-not (Test-Path -LiteralPath $RepoDir)) {
    git clone https://github.com/userfn-git/rl-delta-curve-lab.git $RepoDir
}
Set-Location -LiteralPath $RepoDir
git pull origin release/v1.0.0
powershell -ExecutionPolicy Bypass -File .\bootstrap_windows.ps1 -Ui both -Mode live
```

### Already Cloned (Single-File Bundle)
```powershell
Set-Location -LiteralPath "G:\userfn-git\repos\rl-delta-curve-lab"
powershell -ExecutionPolicy Bypass -File .\dist\RL-Delta-Curve-Lab-Setup.ps1 -Ui dx -Mode live
```

**Tip for DirectX Overlay in Fullscreen:** Set Rocket League to **Borderless Fullscreen** and toggle `COMPACT HUD` / `CLICK: ON` in `RLDeltaDxHud.exe`. Cycle visual modes via the `STYLE` pill or console: `style cyber`, `style thermal`, `style xray`.

---

## CLI Reference (`launch_rl_delta_lab.py`)

| Flag | Default | Description |
|---|---|---|
| `--mode` | `live` | `live`, `auto`, `xinput`, `kbm`, or `sim` (no fake data in `live`) |
| `--maneuver` | `speedflip` | `speedflip`, `supersonic_drift`, `micro_dribble`, `half_flip`, `full_sweep` |
| `--curve` | `speed_exp` | `speed_exp`, `exponential`, `power`, `s_curve`, `dual_zone`, `cubic_bezier`, `newton_poly` |
| `--hz` | `240` | Target tick rate (`10–1000 Hz`) |
| `--tau-ms` | `0.0` | `dt`-invariant EMA smoothing time constant (`ms`) |
| `--ui` | `dx` | `dx`, `web`, `both`, or `none` |
| `--port` | `8765` | Localhost HTTP/SSE port (auto-falls back to `port+1..port+15`) |
| `--replay-action` | `move` | `move`, `copy`, or `off` for `.replay` pipeline |
| `--hud-overlay` | off | Start DirectX HUD in compact non-focus-stealing strip |

---

## Local Web Scope HTTP / SSE API (`127.0.0.1:8765`)

- **Views:** `/?view=console` (default, zero canvas redraws), `/?view=charts` (pop-out graphs), `/?view=full`
- **GET:** `/api/state`, `/api/stream` (shared single-snapshot SSE, HTTP `429` above `max_sse_clients`), `/api/replays`, `/api/data-layers`, `/api/rules`, `/api/ml-advisor`, `/api/rl-status`, `/api/algorithms`, `/api/bindings`
- **POST:** `/api/config`, `/api/engine`, `/api/export-lut`, `/api/replays/scan`, `/api/record`, `/api/luajit-console`, `/api/diagnostics/clear`, `/api/rules`, `/api/bindings`, `/api/inject-signal` (strictly `sim`-only)

**Console Commands (DirectX HUD & Web):**
`help` | `style cyber|thermal|xray` | `thermal on|off` | `xray on|off` | `layers` / `db` | `rules` | `ml` | `verify` | `blocks` | `rlstatus` | `algo` | `focus rl|any` | `inject <kind|off>` | `mistakes` | `rec start|stop` | `luajit` | `mode <m>` | `curve <c>` | `dz|k|kv|tau <v>` | `engine on|off` | `export` | `scan` | `refill` | `status` | `clear`

---

## Standalone LuaJIT / Lua 5.4 Console

```bash
luajit lua/rl_console_monitor.lua --live
luajit lua/rl_console_monitor.lua --analyze logs/delta_telemetry.json
luajit lua/rl_console_monitor.lua --self-test
```

Multi-language 4096-LUT exports are written to `exports/curve_lut_4096.{json,hpp,rs,lua}` alongside `exports/TAInput_sync_snippet.ini`.

---

## Running Tests & Rebuilding Bundle

```bash
python3 -m rl_curve_lab.benchmark
python3 build_windows_bundle.py
python3 -m unittest discover -s tests -v
```

---

## Repository Layout

- `rl_curve_lab/` — Core Python stdlib engine: `curves.py`, `delta_engine.py`, `rl_physics.py`, `newton_euler.py`, `lut_compiler.py`, `data_layers.py`, `runtime_rules.py`, `stream_algorithms.py`, `di_pipeline.py`, `ml_advisor.py`, `sources.py`, `supervisor.py`, `web_scope.py`, `diagnostics.py`, `telemetry.py`, `telemetry_bridge.py`, `tainput_sync.py`, `replay_pipeline.py`, `tui_monitor.py`, `benchmark.py`
- `windows_dx_hud/` — Native C# 5.0 / 7-bit ASCII DirectX WPF HUD (`RLDeltaDxHud.cs`), `launch_dx_hud.ps1`, `RLReplayBridge.ps1`
- `lua/` — Pure portable Lua 5.1 / LuaJIT / 5.4 mirror (`rl_curves.lua`, `rl_physics.lua`, `rl_delta_engine.lua`, `tainput_parser.lua`, `rl_diagnostics.lua`, `rl_console_monitor.lua`, `newton_curve_bridge.lua`, `test_lua_engine.lua`)
- `dist/RL-Delta-Curve-Lab-Setup.ps1` — Single-file SHA-256 verified Windows installer bundle
- `tests/test_delta_lab.py` — Automated unit, integration, parity, safety & ASCII/C# 5.0 compliance suite

---

## Safety & Anti-Cheat Compliance

**RL Delta-Curve Lab is strictly 100% passive, out-of-process, and read-only.** It contains **zero**:
- `SendInput`, `keybd_event`, `mouse_event`, or auto-gameplay/dribble bots inside Rocket League
- `WriteProcessMemory`, `OpenProcess`, `CreateRemoteThread`, DLL injection, or memory reading
- `IDXGISwapChain` / Exclusive Fullscreen hooking or wallhack/ESP rendering
- `SetWindowsHookEx` or global text keylogging

Visual **`THERMAL`** and **`X-RAY`** modes in `RLDeltaDxHud.cs` are strictly cosmetic WPF telemetry color/wireframe themes. If you want an AI bot that physically drives and dribbles in **offline exhibition matches**, use the official **[RLBot](https://rlbot.org/)** framework instead.

---

## License

MIT — see [LICENSE](LICENSE).

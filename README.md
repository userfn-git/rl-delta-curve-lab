# RL Delta-Curve Lab

> **Isolated, zero-Admin, 100% passive Rocket League response-curve, 4096-LUT, and delta-time (`dt`) kinematic lab with live ANSI TUI and localhost Web Scope monitoring.**

![Version: v1.2.0](https://img.shields.io/badge/Version-v1.2.0-8b5cf6)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Dependencies: stdlib only](https://img.shields.io/badge/Dependencies-stdlib%20only-22c55e)
![Windows: Zero-Admin](https://img.shields.io/badge/Windows-Zero--Admin-0078D6?logo=windows&logoColor=white)
![Telemetry: Passive Read-Only](https://img.shields.io/badge/Telemetry-Passive%20Read--Only-0ea5e9)
![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b)

---

## Overview & Key Highlights

**RL Delta-Curve Lab** gives you a fully self-contained, reproducible environment to analyze, compare, visualize, and compile controller response curves and delta-time (`dt`) kinematic dynamics tailored to Rocket League — without modifying the game or requiring Administrator privileges.

- **Zero External Dependencies:** Pure Python 3.10+ standard library (`ctypes`, `http.server`, `threading`, `hashlib`, `math`, `json`).
- **Isolated & Zero-Admin Windows Execution:** Runs cleanly inside a local `.venv` using a standard user account — ideal even when Windows `Administrator Protection` or strict UAC policies block elevation.
- **Exact `dt`-Invariant Filtering:** Guarantees identical curve-smoothed trajectories across `60 Hz`, `120 Hz`, `240 Hz`, and `1000 Hz` polling rates.
- **4096-Entry LUT Compiler & Exporter:** Generates deterministic lookup tables verified with midpoint error checks and SHA-256 digests, exporting ready-to-drop **JSON**, **C++ (`.hpp`)**, **Rust (`.rs`)**, and **Lua 5.4 (`.lua`)** modules.
- **Dual Live Monitors:** Real-time ANSI terminal dashboard (with automatic Windows VT100 enablement for `conhost.exe` / PowerShell 5.1) plus an offline-capable `127.0.0.1:8765` HTML5 Canvas Web Scope powered by Server-Sent Events (SSE).
- **100% Passive & Read-Only:** Never calls `SendInput`, never reads or writes game memory, never injects DLLs, and never automates gameplay.

---

## System Architecture

```mermaid
flowchart TD
    A["XInputReader (Win32 ctypes, read-only)"] --> C["DeltaCurveEngine (RLock, 10-1000 Hz)"]
    B["ManeuverSimulator (5 continuous presets)"] --> C
    D["LaunchLogWatcher (read-only byte-offset tail)"] --> C
    C --> E["4096-LUT Compiler (.json / .hpp / .rs / .lua)"]
    C --> F["TelemetryRingLogger (512 ring + rotating JSONL)"]
    C --> G["ANSI TUI Monitor (21x9 curve + meters + HUD)"]
    C --> H["WebScopeServer (127.0.0.1:8765 HTTP + SSE)"]
    H -->|"POST /api/config (hot recompile)"| C
    H -->|"POST /api/export-lut"| E
```

---

## Mathematical Model

### 1. Deadzone Mapping (Odd-Symmetric)

- **1D / Axial (`cross`, Rocket League default):**

$$
\text{dz}_{1\text{D}}(x, d) = \begin{cases}
0 & |x| \le d \\
\operatorname{sgn}(x)\cdot\dfrac{|x|-d}{1-d} & |x| > d
\end{cases}
$$

- **2D Radial (`circle`):** Rescales magnitude $r = \sqrt{x^2 + y^2}$ smoothly from $[d, 1]$ to $[0, 1]$ while preserving stick angle $\operatorname{atan2}(x, y)$.

### 2. Odd-Symmetric Response Curve Families

For normalized post-deadzone magnitude $a \in [0, 1]$, every family preserves $f(0) = 0$, odd symmetry $f(-x) = -f(x)$, and clamping into $[-1, 1]$ after sensitivity scaling:

| Family | Definition on $a \in [0, 1]$ | Use Case |
|--------|------------------------------|----------|
| `power` | $a^p$ | Classic Rocket League exponential scaling (default $p = 1.35$) |
| `s_curve` | $(1 - b)\,a^p + b\,s(a^p)$, $s(u) = u^2(3 - 2u)$ | Fine micro-dribble control near center with smooth mid-ramp |
| `dual_zone` | Piecewise power curve joined at knee $(k_x, k_y)$ | Low-sensitivity center zone + aggressive outer flick zone |
| `cubic_bezier` | 28-step bisection solving $B_x(t) = a$, returning $B_y(t)$ | Custom designer-shaped response curves |
| `newton_poly` | $N(a) = \sum_{j=0}^{k} f[x_0,\dots,x_j]\prod_{i=0}^{j-1}(a - x_i)$ (Horner form) | Purely symbolic Newton divided-difference interpolation over arbitrary knots |

### 3. Exact `dt`-Invariant Exponential Filter & Derivatives

With time constant $\tau$ (seconds) and actual measured monotonic step $\Delta t$:

$$
\alpha = \begin{cases}
1 & \tau \le 0 \\
1 - e^{-\Delta t / \tau} & \tau > 0
\end{cases},
\qquad
y_k = y_{k-1} + \alpha(x_k - y_{k-1})
$$

Time-scaled 1st and 2nd derivatives track stick velocity and snap acceleration independently of loop rate:

$$
\dot{y}_k = \frac{y_k - y_{k-1}}{\Delta t},
\qquad
\ddot{y}_k = \frac{\dot{y}_k - \dot{y}_{k-1}}{\Delta t}
$$

### 4. Symbolic 3D Newton–Euler Rigid-Body Dynamics (`rl_curve_lab/newton_euler.py`)

With symbolic parameters $(m, \mathbf{I}=(I_x,I_y,I_z), \mathbf{G}, \boldsymbol{\zeta}, \omega_{\max}, c_{\text{slip}})$:

$$
\mathbf{F} = m\dot{\mathbf{v}},
\qquad
\boldsymbol{\tau} = \mathbf{G}\mathbf{u},
\qquad
\mathbf{I}\dot{\boldsymbol{\omega}} = \boldsymbol{\tau} - \boldsymbol{\omega}\times(\mathbf{I}\boldsymbol{\omega})
$$

- Driven axes advance with RK2 midpoint integration; zero-torque axes decay with exact `dt`-invariant damping $\omega_i \leftarrow \omega_i e^{-\zeta_i \Delta t}$.
- **Canonical Newtonian Aerodynamic Drag, Rolling Resistance & Terminal Velocity** (*Principia* Book II, SI speed $v = v_{\text{uu}} \cdot s_{\text{unit}}$):
  $$F_{\text{drag}} = \tfrac{1}{2}\rho C_d A\,v|v|, \qquad F_{\text{roll}} = \mu_r m g \operatorname{sgn}(v), \qquad F_{\text{net}} = F_{\text{drive}} - F_{\text{drag}} - F_{\text{roll}} = m a$$
  $$P_{\text{drag}} = \tfrac{1}{2}\rho C_d A\,|v|^3, \qquad P_{\text{total}} = F_{\text{net}} v + \boldsymbol{\tau}\cdot\boldsymbol{\omega}, \qquad v_t = \sqrt{\frac{2F_{\text{drive}}}{\rho C_d A}}$$
- Outputs angular velocity $\boldsymbol{\omega}$, linear momentum $p = m v$, lateral slip ratio $\frac{v_{\text{side}}}{v_{\text{side}} + |v|}$, drag force/power, and total mechanical power $P_{\text{total}}$.

### 5. Rocket League Ground Kinematics & Diagnostics

- **Piecewise-Linear Steering Curvature $\kappa(v)$** over `0..2300 uu/s` knots (`0.00690` down to `0.00088` `1/uu`) and minimum turning radius:
  $$R(v) = \frac{1}{\kappa(v)}$$
- **RK2 Midpoint Planar Integration:**
  $$\theta_{\text{mid}} = \theta_k + \tfrac{1}{2}\omega_k\Delta t, \quad x_{k+1} = x_k + v\cos(\theta_{\text{mid}})\Delta t, \quad y_{k+1} = y_k + v\sin(\theta_{\text{mid}})\Delta t$$
- **Supersonic Band & Friction Bleed (`2200–2300 uu/s`):**
  $$P_{\text{supersonic}} = \operatorname{clamp}\!\left(\frac{v - 2200}{100}, 0, 1\right)$$
  Flags `friction_bleed = true` whenever $|\text{steer}_{\text{eff}}| > 0.8$ while $P_{\text{supersonic}} > 0.5$.
- **Cross-Axis Torque Leakage:**
  $$\text{Leakage \%} = \frac{|\text{roll}|}{\sqrt{\text{steer}^2 + \text{pitch}^2} + |\text{roll}|} \times 100$$
- **Speedflip Cone Check:** Evaluates $|\operatorname{atan2}(\text{steer}, \text{pitch})| \in [30^\circ, 42^\circ]$ with stick magnitude $\ge \text{dodge\_deadzone}$.

---

## Verified Benchmarks & Test Results

Measured directly inside the isolated `.venv` using Python 3.12:

| Verification Check | Result |
|--------------------|--------|
| Unit & integration test suite (`tests/test_delta_lab.py`) | **16 / 16 PASS** (`OK`) |
| `dt`-invariance across `60 / 120 / 240 / 1000 Hz` ($T = 0.10\text{ s}, \tau = 0.02\text{ s}$) | Spread **`< 1e-10`** |
| 4096-LUT midpoint error (`power`, $p = 1.35$, $d = 0.05$) | **`3.128e-06`** |
| 4096-LUT midpoint error (`newton_poly`, $d = 0.00$ / $d = 0.05$) | **`4.21e-08`** / **`1.41e-05`** |
| Newtonian drag ($F \propto v^2$), drag power ($P \propto v^3$), $v_t$ & work-energy identity | Error **`< 1e-10`** |
| Live 240 Hz headless smoke run (`1.5283 s`, `362` ticks) | **`240.0 Hz`** effective rate |
| Measured step timing (`dt_avg_ms` / `dt_p99_ms`) | **`4.1667 ms`** / **`4.294 ms`** |
| Measured loop jitter ($\sigma_{\Delta t}$) | **`34.46 µs`** |

---

## Windows 11 Zero-Admin Quick Start

Requires Python 3.10+ installed for your user (via **Microsoft Store → Python 3.12** or **python.org** with *"Add python.exe to PATH"* — no Administrator rights required).

### Option 1 — Git Clone + Bootstrapper

```powershell
git clone https://github.com/userfn-git/rl-delta-curve-lab.git C:\Users\Public\rl-delta-curve-lab
cd C:\Users\Public\rl-delta-curve-lab
powershell -NoExit -ExecutionPolicy Bypass -File .\bootstrap_windows.ps1 -OpenBrowser
```

### Option 2 — Single-File Zero-Admin Bundle (No `git` Required)

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$out = "C:\Users\Public\RL-Delta-Curve-Lab-Setup.ps1"
Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/userfn-git/rl-delta-curve-lab/release/v1.0.0/dist/RL-Delta-Curve-Lab-Setup.ps1" -OutFile $out
powershell -NoExit -ExecutionPolicy Bypass -File $out -InstallDir "C:\Users\Public\rl-delta-curve-lab" -OpenBrowser
```

The bootstrapper automatically:
1. Creates an isolated `.venv` inside the project directory.
2. Runs the `unittest` self-check inside `.venv`.
3. Starts the passive `DeltaCurveEngine`, `LaunchLogWatcher`, ANSI TUI monitor, and localhost Web Scope (`http://127.0.0.1:8765`).

---

## CLI Reference (`launch_rl_delta_lab.py`)

| Flag | Default | Description |
|------|---------|-------------|
| `--mode` | `auto` | `auto` (passive XInput if connected, else simulator), `sim`, or `xinput` |
| `--maneuver` | `speedflip` | `speedflip`, `supersonic_drift`, `micro_dribble`, `half_flip`, `full_sweep` |
| `--curve` | `power` | `power`, `s_curve`, `dual_zone`, `cubic_bezier` |
| `--deadzone` | `0.05` | Stick deadzone (`0.0..0.9`) |
| `--dodge-deadzone` | `0.50` | Dodge/Speedflip cone magnitude threshold (`0.1..0.99`) |
| `--deadzone-shape` | `cross` | `cross` (axial) or `circle` (radial) |
| `--exponent` | `1.35` | Curve exponent (`0.25..4.0`) |
| `--sensitivity` | `1.0` | Linear output multiplier before `[-1, 1]` clamp |
| `--hz` | `240` | Target engine tick rate (`10..1000`) |
| `--tau-ms` | `12.0` | `dt`-invariant filter time constant in ms (`0` disables smoothing) |
| `--use-lut` | off | Evaluate axes via 4096-entry linear LUT interpolation |
| `--port` | `8765` | Localhost Web Scope HTTP/SSE port (`0` selects an ephemeral port) |
| `--log-path` | RL default | Custom path to Rocket League `Launch.log` |
| `--root-dir` | project root | Output directory for `exports/` and `logs/` |
| `--no-tui` | off | Disable ANSI terminal dashboard |
| `--no-web` | off | Disable localhost Web Scope server |
| `--open-browser` | off | Open Web Scope URL in the default browser after the server binds |
| `--headless-demo` | off | Run non-interactive simulation and print JSON summary |
| `--duration` | none | Auto-stop cleanly after `N` seconds |
| `--udp-port` | `9090` | Passive localhost UDP telemetry bridge port (`0` disables UDP) |
| `--no-bridge` | off | Disable passive UDP/JSON telemetry bridge |
| `--export-lut-only` | off | Compile and export `.json`/`.hpp`/`.rs`/`.lua` LUT files then exit |

---

## Local Web Scope HTTP / SSE API

Bound strictly to `127.0.0.1:<port>` (never exposed to LAN/WAN):

| Method & Endpoint | Description |
|-------------------|-------------|
| `GET /` | Offline-capable HTML5 Canvas Live Monitor (curve, 2D polar cone, `dt` + `d/dt`, Newton `ωz`/slip) |
| `GET /api/state` | Current config, `engine_enabled`, bridge stats, LUT metadata, rolling `dt` stats, `Launch.log` state |
| `GET /api/stream` | Server-Sent Events (`text/event-stream`) pushing JSON snapshots at ~25 Hz |
| `POST /api/config` | Validate and hot-reload curve/filter/preset parameters (recompiles 4096-LUT) |
| `POST /api/engine` | Toggle passive engine stepping, logging, and telemetry bridge (`{"enabled": true\|false}`) |
| `POST /api/export-lut` | Write `.json`, `.hpp`, `.rs`, and `.lua` LUT files into `exports/` |

```powershell
# Pause / Resume passive engine & telemetry bridge
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/engine" `
  -ContentType "application/json" -Body '{"enabled":false}'

# Hot-reload curve config via PowerShell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/config" `
  -ContentType "application/json" `
  -Body '{"family":"newton_poly","tau_ms":16}'

# Trigger 4096-LUT export
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/export-lut"
```

---

## Passive Telemetry Bridge & Pure Lua Module

- **Outbound Bridge (`rl_curve_lab/telemetry_bridge.py`):** Publishes compact JSON telemetry strictly over localhost UDP (`127.0.0.1:9090`) and atomically updates `logs/newton_bridge_state.json` (`ts`, `event`, `engine`, `curve_family`, `speed_uu`, `dt_ms`, `omega`, `slip_ratio`, `power_w`, `speedflip_in_cone`, `map_name`).
- **Pure Lua Math (`lua/newton_curve_bridge.lua`):** Zero-FFI portable Lua 5.4 / LuaJIT module providing symbolic `divided_differences`, `eval_newton_poly`, `step_newton_euler`, and `sample_lut` (zero `SendInput` or OS hooks).

---

## Multi-Language 4096-LUT Usage

Precompiled outputs are written to [`exports/`](exports/) and can be regenerated anytime with `--export-lut-only`.

### C++ (`exports/curve_lut_4096.hpp`)
```cpp
#include "exports/curve_lut_4096.hpp"

float mapped_steer = rl_curve_lab::sample_lut(raw_steer);
```

### Rust (`exports/curve_lut_4096.rs`)
```rust
mod curve_lut_4096;

let mapped_steer: f32 = curve_lut_4096::sample_lut(raw_steer);
```

### Lua 5.4 (`exports/curve_lut_4096.lua`)
```lua
local lut = require("exports.curve_lut_4096")
local mapped_steer = lut.sample(raw_steer)
```

---

## Repository Layout

```text
rl-delta-curve-lab/
├── launch_rl_delta_lab.py          # Unified CLI entrypoint
├── bootstrap_windows.ps1           # Zero-Admin Windows .venv bootstrapper & launcher
├── build_windows_bundle.py         # Single-file SHA-256 self-extracting bundle builder
├── pyproject.toml                  # Zero-dependency PEP 621 metadata
├── lua/
│   └── newton_curve_bridge.lua     # Pure portable Lua symbolic Newton/Newton-Euler/LUT module
├── rl_curve_lab/
│   ├── __init__.py                 # Package public API
│   ├── curves.py                   # Odd-symmetric curves (incl. newton_poly), 2D deadzones, RL kinematics
│   ├── newton_euler.py             # Purely symbolic 3D Newton-Euler RK2 solver
│   ├── lut_compiler.py             # 4096-LUT compiler & JSON/HPP/Rust/Lua exporters
│   ├── delta_engine.py             # Thread-safe dt-invariant engine & RK2 integration
│   ├── sources.py                  # Read-only XInput reader, simulator, Launch.log watcher
│   ├── telemetry.py                # 512-sample ring buffer & rotating JSONL logger
│   ├── telemetry_bridge.py         # Passive loopback UDP + atomic JSON bridge publisher
│   ├── tui_monitor.py              # Zero-dependency ANSI dashboard + Win32 VT100 helper
│   ├── web_scope.py                # Localhost HTTP/SSE Live Scope server
│   └── supervisor.py               # Lifecycle coordinator, Engine ON/OFF & graceful shutdown
├── exports/                        # Precompiled 4096-LUT (.json, .hpp, .rs, .lua)
├── dist/
│   └── RL-Delta-Curve-Lab-Setup.ps1 # Single-file zero-Admin Windows bundle
├── tests/
│   └── test_delta_lab.py           # 10 unit & integration tests
├── LICENSE                         # MIT License
└── README.md
```

---

## Running Tests & Rebuilding Bundle

```bash
python3 -m venv .venv
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python build_windows_bundle.py
.venv/bin/python launch_rl_delta_lab.py --headless-demo --duration 1.5 --hz 240 --no-tui --no-web
```

---

## Safety & Anti-Cheat Compliance

This tool is built strictly for **offline analysis, calibration research, and passive telemetry monitoring**:

- **No input injection** (`SendInput`, `mouse_event`, `keybd_event`, or virtual gamepads are never used).
- **No process or memory access** (never calls `ReadProcessMemory`, `WriteProcessMemory`, or DLL injection).
- **No game-file modification** (`Launch.log` is tailed strictly read-only via byte offsets).
- **No elevated privileges** (no registry writes, no kernel drivers, no Administrator prompt).
- **No external network calls** (Web Scope binds solely to `127.0.0.1`).

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 `userfn-git`.

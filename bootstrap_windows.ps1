# Zero-Admin Isolated Bootstrapper for RL Delta-Curve Lab v2.2.1 (Windows 10/11)
# DirectX GPU HUD, exponential/RL physics, read-only TAInput.ini sync, auto replay mover/JSON/CSV.
# Pure 7-bit ASCII for maximum Windows PowerShell 5.1 compatibility on any locale.

[CmdletBinding()]
param(
    [ValidateSet("live", "auto", "xinput", "kbm", "sim")]
    [string]$Mode = "live",
    [ValidateSet("speedflip", "supersonic_drift", "micro_dribble", "half_flip", "full_sweep")]
    [string]$Maneuver = "speedflip",
    [ValidateSet("power", "s_curve", "dual_zone", "cubic_bezier", "newton_poly", "exponential", "speed_exp")]
    [string]$Curve = "speed_exp",
    [double]$ExpK = 2.5,
    [double]$SpeedCoupling = 2.5,
    [int]$Hz = 240,
    [double]$TauMs = 0.0,
    [int]$Port = 8765,
    [ValidateSet("dx", "web", "both", "none")]
    [string]$Ui = "dx",
    [ValidateSet("move", "copy", "off")]
    [string]$ReplayAction = "move",
    [string]$TAInputPath = "",
    [string]$ProfileJson = "",
    [string]$DemosDir = "",
    [switch]$HudOverlay,
    [switch]$NoWeb,
    [switch]$NoTui,
    [switch]$SkipTests,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectRoot

Write-Host "=== RL Delta-Curve Lab v2.2.1 - Zero-Admin Isolated Bootstrapper ===" -ForegroundColor Cyan
Write-Host "Project Root: $ProjectRoot" -ForegroundColor DarkGray

# 1. Locate Python 3.10+ without requiring Administrator rights
$PythonCmd = $null
$PythonArgs = @()
if (Get-Command "py" -ErrorAction SilentlyContinue) {
    try {
        $verCheck = (& py -3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $verCheck -match '^\d+\.\d+$' -and [version]$verCheck -ge [version]"3.10") {
            $PythonCmd = "py"
            $PythonArgs = @("-3")
        }
    } catch {}
}
if (-not $PythonCmd -and (Get-Command "python" -ErrorAction SilentlyContinue)) {
    try {
        $verCheck = (& python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $verCheck -match '^\d+\.\d+$' -and [version]$verCheck -ge [version]"3.10") {
            $PythonCmd = "python"
        }
    } catch {}
}

if (-not $PythonCmd) {
    Write-Host "[ERROR] Python 3.10+ was not found on PATH." -ForegroundColor Red
    Write-Host "Install Python WITHOUT Administrator rights via either:" -ForegroundColor Yellow
    Write-Host "  1. Microsoft Store -> Search 'Python 3.12' -> Get" -ForegroundColor Yellow
    Write-Host "  2. https://www.python.org/downloads/windows/ (uncheck 'all users', check 'Add python.exe to PATH')" -ForegroundColor Yellow
    exit 1
}

# 2. Create or health-check isolated virtual environment (.venv) inside the project folder
$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$NeedCreateVenv = -not (Test-Path -LiteralPath $VenvPy)
if (-not $NeedCreateVenv) {
    & $VenvPy -c "import sys, sqlite3; assert sys.version_info >= (3, 10)" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[WARN] Existing .venv failed health check; rebuilding cleanly..." -ForegroundColor Yellow
        Remove-Item -LiteralPath $VenvDir -Recurse -Force -ErrorAction SilentlyContinue
        $NeedCreateVenv = $true
    }
}
if ($NeedCreateVenv) {
    Write-Host "[1/4] Creating isolated virtual environment (.venv)..." -ForegroundColor Green
    & $PythonCmd @PythonArgs -m venv --without-pip $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPy)) {
        Write-Host "      Retrying standard venv creation..." -ForegroundColor Yellow
        & $PythonCmd @PythonArgs -m venv $VenvDir
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPy)) {
        Write-Host "[ERROR] Failed to create isolated .venv at $VenvDir" -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "[1/4] Reusing healthy isolated .venv." -ForegroundColor Green
}

$PrefixCheck = (& $VenvPy -c "import sys; print(sys.prefix)" | Out-String).Trim()
Write-Host "      Isolated sys.prefix: $PrefixCheck" -ForegroundColor DarkGray

# 3. Quick unit-test self-check inside .venv (stderr-safe in Windows PowerShell 5.1)
if (-not $SkipTests) {
    Write-Host "[2/4] Running isolated unit-test verification..." -ForegroundColor Green
    & $VenvPy -m unittest discover -s tests -q
    $testExit = $LASTEXITCODE
    if ($testExit -ne 0) {
        Write-Host "[ERROR] Unit tests failed inside isolated .venv (exit code $testExit)." -ForegroundColor Red
        exit $testExit
    }
} else {
    Write-Host "[2/4] Skipping unit tests (-SkipTests)." -ForegroundColor Yellow
}

# 4. Pre-compile native DirectX GPU HUD (falls back cleanly to Web only if csc.exe missing)
$EffectiveUi = $Ui
if ($NoWeb -and $EffectiveUi -eq "web") {
    $EffectiveUi = "none"
}
if ($EffectiveUi -eq "dx" -or $EffectiveUi -eq "both") {
    $DxScript = Join-Path $ProjectRoot "windows_dx_hud\launch_dx_hud.ps1"
    if (Test-Path -LiteralPath $DxScript) {
        Write-Host "[3/4] Compiling/verifying native DirectX GPU HUD..." -ForegroundColor Green
        & $DxScript -CompileOnly
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[WARN] DirectX HUD build unavailable; falling back to local Web Scope." -ForegroundColor Yellow
            $EffectiveUi = "web"
            $OpenBrowser = $true
        }
    } else {
        $EffectiveUi = "web"
        $OpenBrowser = $true
    }
} else {
    Write-Host "[3/4] DirectX HUD step skipped (-Ui $EffectiveUi)." -ForegroundColor DarkGray
}

# 5. Launch Environment + RL Physics + TAInput Sync + Replay Pipeline + UI
$LaunchArgs = @(
    "launch_rl_delta_lab.py",
    "--mode", $Mode,
    "--maneuver", $Maneuver,
    "--curve", $Curve,
    "--exp-k", "$ExpK",
    "--speed-coupling", "$SpeedCoupling",
    "--hz", "$Hz",
    "--tau-ms", "$TauMs",
    "--port", "$Port",
    "--ui", $EffectiveUi,
    "--replay-action", $ReplayAction
)
if ($TAInputPath) { $LaunchArgs += @("--tainput-path", $TAInputPath) }
if ($ProfileJson) { $LaunchArgs += @("--profile-json", $ProfileJson) }
if ($DemosDir) { $LaunchArgs += @("--demos-dir", $DemosDir) }
if ($HudOverlay) { $LaunchArgs += "--hud-overlay" }
if ($NoWeb -and $EffectiveUi -eq "none") { $LaunchArgs += "--no-web" }
if ($NoTui) { $LaunchArgs += "--no-tui" }
if ($OpenBrowser -and ($EffectiveUi -eq "web" -or $EffectiveUi -eq "both")) { $LaunchArgs += "--open-browser" }

Write-Host "[4/4] Starting RL Delta-Curve Lab v2.2.1 (UI=$EffectiveUi, Mode=$Mode, Curve=$Curve, Replays=$ReplayAction)..." -ForegroundColor Green
Write-Host "      Control plane: http://127.0.0.1:$Port (out-of-process, ZERO DLL injection, ZERO Admin)" -ForegroundColor DarkGray

& $VenvPy @LaunchArgs
exit $LASTEXITCODE

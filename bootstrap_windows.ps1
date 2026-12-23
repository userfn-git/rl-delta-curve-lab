# Zero-Admin Isolated Bootstrapper for RL Delta-Curve Lab (Windows 10/11)
# Passive read-only telemetry, curves, 4096-LUT, and dt monitor. Requires NO Administrator rights.
# Pure 7-bit ASCII for maximum Windows PowerShell 5.1 compatibility on any locale.

[CmdletBinding()]
param(
    [ValidateSet("auto", "sim", "xinput")]
    [string]$Mode = "auto",
    [ValidateSet("speedflip", "supersonic_drift", "micro_dribble", "half_flip", "full_sweep")]
    [string]$Maneuver = "speedflip",
    [ValidateSet("power", "s_curve", "dual_zone", "cubic_bezier", "newton_poly")]
    [string]$Curve = "power",
    [int]$Hz = 240,
    [double]$TauMs = 12.0,
    [int]$Port = 8765,
    [switch]$NoWeb,
    [switch]$NoTui,
    [switch]$SkipTests,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectRoot

Write-Host "=== RL Delta-Curve Lab - Zero-Admin Isolated Bootstrapper ===" -ForegroundColor Cyan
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

# 2. Create isolated virtual environment (.venv) inside the project folder
# Uses --without-pip first (fast, stdlib-only, immune to ensurepip/AV failures in PS 5.1).
$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $VenvPy)) {
    Write-Host "[1/3] Creating isolated virtual environment (.venv)..." -ForegroundColor Green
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
    Write-Host "[1/3] Reusing existing isolated .venv." -ForegroundColor Green
}

$PrefixCheck = (& $VenvPy -c "import sys; print(sys.prefix)" | Out-String).Trim()
Write-Host "      Isolated sys.prefix: $PrefixCheck" -ForegroundColor DarkGray

# 3. Quick unit-test self-check inside .venv (stderr-safe in Windows PowerShell 5.1)
if (-not $SkipTests) {
    Write-Host "[2/3] Running isolated unit-test verification..." -ForegroundColor Green
    & $VenvPy -m unittest discover -s tests -q
    $testExit = $LASTEXITCODE
    if ($testExit -ne 0) {
        Write-Host "[ERROR] Unit tests failed inside isolated .venv (exit code $testExit)." -ForegroundColor Red
        exit $testExit
    }
} else {
    Write-Host "[2/3] Skipping unit tests (-SkipTests)." -ForegroundColor Yellow
}

# 4. Launch Environment + Delta Curve Script + TUI Monitor + Local Web Scope
$LaunchArgs = @(
    "launch_rl_delta_lab.py",
    "--mode", $Mode,
    "--maneuver", $Maneuver,
    "--curve", $Curve,
    "--hz", "$Hz",
    "--tau-ms", "$TauMs",
    "--port", "$Port"
)
if ($NoWeb) { $LaunchArgs += "--no-web" }
if ($NoTui) { $LaunchArgs += "--no-tui" }
if ($OpenBrowser -and -not $NoWeb) { $LaunchArgs += "--open-browser" }

Write-Host "[3/3] Starting RL Delta-Curve Lab..." -ForegroundColor Green
if (-not $NoWeb) {
    Write-Host "      Local Web Scope URL: http://127.0.0.1:$Port" -ForegroundColor Cyan
}
Write-Host "      (100% passive read-only: NO SendInput, NO memory access, NO Admin required)" -ForegroundColor DarkGray

& $VenvPy @LaunchArgs
exit $LASTEXITCODE

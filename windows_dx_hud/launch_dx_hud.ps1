# Compile and launch the native Windows DirectX GPU HUD (zero downloads, zero Admin).
# Uses built-in .NET Framework 4.x csc.exe (works on Windows PowerShell 5.1 & PowerShell 7).
# Pure 7-bit ASCII.

[CmdletBinding()]
param(
    [int]$Port = 8765,
    [switch]$HudOverlay,
    [switch]$CompileOnly
)

$ErrorActionPreference = "Stop"
$HudDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $HudDir
$SourceCs = Join-Path $HudDir "RLDeltaDxHud.cs"
$BuildDir = Join-Path $ProjectRoot ".venv"
if (-not (Test-Path -LiteralPath $BuildDir)) {
    New-Item -ItemType Directory -Path $BuildDir -Force | Out-Null
}
$OutExe = Join-Path $BuildDir "RLDeltaDxHud.exe"
$HashFile = Join-Path $BuildDir "RLDeltaDxHud.sha256"

# Locate built-in .NET Framework 4.x compiler (no SDK install needed)
$CscCandidates = @(
    (Join-Path $env:SystemRoot "Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
    (Join-Path $env:SystemRoot "Microsoft.NET\Framework\v4.0.30319\csc.exe")
)
$CscPath = $null
foreach ($cand in $CscCandidates) {
    if (Test-Path -LiteralPath $cand) {
        $CscPath = $cand
        break
    }
}
if (-not $CscPath) {
    Write-Host "[ERROR] Built-in .NET Framework 4.x csc.exe not found." -ForegroundColor Red
    exit 1
}
$FxDir = Split-Path -Parent $CscPath
$WpfDir = Join-Path $FxDir "WPF"

$SrcHash = (Get-FileHash -LiteralPath $SourceCs -Algorithm SHA256).Hash.ToLowerInvariant()
$CachedHash = ""
if (Test-Path -LiteralPath $HashFile) {
    $CachedHash = (Get-Content -LiteralPath $HashFile -Raw).Trim().ToLowerInvariant()
}

if ((-not (Test-Path -LiteralPath $OutExe)) -or ($SrcHash -ne $CachedHash)) {
    Write-Host "[DX] Compiling native DirectX GPU HUD with csc.exe..." -ForegroundColor Cyan
    $Refs = @(
        "/r:" + (Join-Path $WpfDir "PresentationCore.dll"),
        "/r:" + (Join-Path $WpfDir "PresentationFramework.dll"),
        "/r:" + (Join-Path $WpfDir "WindowsBase.dll"),
        "/r:" + (Join-Path $FxDir "System.Xaml.dll"),
        "/r:" + (Join-Path $FxDir "System.Web.Extensions.dll")
    )
    $CscArgs = @("/nologo", "/optimize+", "/target:winexe", "/out:$OutExe") + $Refs + @($SourceCs)
    & $CscPath @CscArgs
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $OutExe)) {
        Write-Host "[ERROR] DirectX HUD compilation failed (exit $LASTEXITCODE)." -ForegroundColor Red
        exit 1
    }
    Set-Content -LiteralPath $HashFile -Value $SrcHash -NoNewline -Encoding ASCII
    Write-Host "[OK] Built $OutExe" -ForegroundColor Green
}

if ($CompileOnly) {
    exit 0
}

$RunArgs = @("--url", "http://127.0.0.1:$Port")
if ($HudOverlay) {
    $RunArgs += "--hud"
}
& $OutExe @RunArgs
exit $LASTEXITCODE

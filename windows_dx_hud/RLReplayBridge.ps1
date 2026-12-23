# Pure 7-bit ASCII PowerShell Replay Bridge for RL Delta-Curve Lab v2.0.0
# Safe Move-Item (SHA-256 verified), JSON/CSV [PSCustomObject] hydration, and lab API sync.
# Zero game memory access, zero process injection, zero Admin rights required.

function Move-RLReplayFile {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [string]$SourcePath,
        [Parameter(Mandatory = $true)]
        [string]$ArchiveDir
    )

    if (-not (Test-Path -LiteralPath $SourcePath)) {
        throw "Source replay not found: $SourcePath"
    }
    if (-not (Test-Path -LiteralPath $ArchiveDir)) {
        New-Item -ItemType Directory -Path $ArchiveDir -Force | Out-Null
    }

    $Item = Get-Item -LiteralPath $SourcePath
    $Dest = Join-Path $ArchiveDir $Item.Name
    $Idx = 1
    while (Test-Path -LiteralPath $Dest) {
        $Dest = Join-Path $ArchiveDir ("{0}_{1}{2}" -f $Item.BaseName, $Idx, $Item.Extension)
        $Idx++
    }

    $SrcHash = (Get-FileHash -LiteralPath $SourcePath -Algorithm SHA256).Hash.ToLowerInvariant()
    Copy-Item -LiteralPath $SourcePath -Destination $Dest -Force
    $DstHash = (Get-FileHash -LiteralPath $Dest -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($SrcHash -ne $DstHash) {
        Remove-Item -LiteralPath $Dest -Force -ErrorAction SilentlyContinue
        throw "SHA-256 mismatch moving replay: $SrcHash vs $DstHash"
    }

    # Remove original only AFTER destination copy matches SHA-256 identically
    Remove-Item -LiteralPath $SourcePath -Force
    return [PSCustomObject]@{
        Source      = $SourcePath
        Destination = $Dest
        SHA256      = $DstHash
        SizeBytes   = $Item.Length
    }
}

function Import-RLReplayObject {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [string]$ReplayJsonPath,
        [string]$PlayersCsvPath = "",
        [string]$GoalsCsvPath = ""
    )

    if (-not (Test-Path -LiteralPath $ReplayJsonPath)) {
        throw "Replay JSON not found: $ReplayJsonPath"
    }
    $Data = Get-Content -LiteralPath $ReplayJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $Players = @()
    $Goals = @()

    if ($PlayersCsvPath -and (Test-Path -LiteralPath $PlayersCsvPath)) {
        $Players = @(Import-Csv -LiteralPath $PlayersCsvPath)
    } else {
        $AutoPlayers = Join-Path (Split-Path -Parent $ReplayJsonPath) ((Get-Item -LiteralPath $ReplayJsonPath).BaseName + "_players.csv")
        if (Test-Path -LiteralPath $AutoPlayers) {
            $Players = @(Import-Csv -LiteralPath $AutoPlayers)
        }
    }

    if ($GoalsCsvPath -and (Test-Path -LiteralPath $GoalsCsvPath)) {
        $Goals = @(Import-Csv -LiteralPath $GoalsCsvPath)
    } else {
        $AutoGoals = Join-Path (Split-Path -Parent $ReplayJsonPath) ((Get-Item -LiteralPath $ReplayJsonPath).BaseName + "_goals.csv")
        if (Test-Path -LiteralPath $AutoGoals) {
            $Goals = @(Import-Csv -LiteralPath $AutoGoals)
        }
    }

    return [PSCustomObject]@{
        ReplayFile       = $Data.replay_file
        MapName          = $Data.map_name
        PlayerName       = $Data.player_name
        Date             = $Data.date
        MatchType        = $Data.match_type
        Team0Score       = $Data.team0_score
        Team1Score       = $Data.team1_score
        NumFrames        = $Data.num_frames
        RecordFPS        = $Data.record_fps
        DurationS        = $Data.duration_s
        NetStreamDecoded = $Data.netstream_decoded
        SHA256           = $Data.sha256
        Players          = $Players
        Goals            = $Goals
        RawJson          = $Data
    }
}

function Sync-RLReplayToLab {
    [CmdletBinding()]
    param(
        [int]$Port = 8765
    )

    $Url = "http://127.0.0.1:$Port/api/replays/scan"
    return Invoke-RestMethod -Uri $Url -Method Post -ContentType "application/json" -Body "{}"
}

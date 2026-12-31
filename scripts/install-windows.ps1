param(
    [string]$ExistingPath = "",
    [string]$SearchDir = "",
    [string]$Prefix = "",
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$AppName = "VaultPilot"
$PrimaryExe = "VaultPilot.exe"
if (-not $Prefix) {
    $Prefix = Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) $AppName
}

function Resolve-ExistingDir {
    param([string]$Candidate)
    if (-not $Candidate -or -not (Test-Path $Candidate)) { return $null }
    $item = Get-Item $Candidate
    if (-not $item.PSIsContainer) {
        if ($item.Name -ieq $PrimaryExe -and $item.DirectoryName -ne $ScriptDir) {
            return $item.Directory.FullName
        }
        return $null
    }
    $exePath = Join-Path $item.FullName $PrimaryExe
    if ((Test-Path $exePath) -and ($item.FullName -ne $ScriptDir)) {
        return $item.FullName
    }
    return $null
}

function Search-InstallFolder {
    param([string]$RootDir)
    if (-not $RootDir -or -not (Test-Path $RootDir)) { return $null }
    $hit = Get-ChildItem -Path $RootDir -Filter $PrimaryExe -File -Recurse -Depth 4 -ErrorAction SilentlyContinue |
        Where-Object { $_.DirectoryName -ne $ScriptDir } |
        Select-Object -First 1
    if ($hit) { return $hit.Directory.FullName }
    return $null
}

$TargetDir = $null
$UpdateOnly = $false
if ($ExistingPath) {
    $TargetDir = Resolve-ExistingDir -Candidate $ExistingPath
    if (-not $TargetDir) { throw "No existing $AppName install found at: $ExistingPath" }
    $UpdateOnly = $true
} elseif ($SearchDir) {
    $TargetDir = Search-InstallFolder -RootDir $SearchDir
    if (-not $TargetDir) { throw "No existing $PrimaryExe found under folder: $SearchDir" }
    $UpdateOnly = $true
} else {
    $Candidates = @(
        (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) $AppName),
        (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Programs\$AppName"),
        (Join-Path ([Environment]::GetFolderPath("ProgramFiles")) $AppName)
    )
    $CmdHit = Get-Command $PrimaryExe -ErrorAction SilentlyContinue
    if ($CmdHit) { $Candidates = @($CmdHit.Source) + $Candidates }
    foreach ($c in $Candidates) {
        $TargetDir = Resolve-ExistingDir -Candidate $c
        if ($TargetDir) { break }
    }
    if ($TargetDir) {
        $UpdateOnly = $true
        if (-not $Yes) {
            $reply = Read-Host "Existing $AppName detected at $TargetDir. Update in place? [Y/n]"
            if ($reply -and $reply -notmatch "^[Yy]") {
                $custom = Read-Host "Enter existing $PrimaryExe path or folder to search (blank to cancel)"
                if (-not $custom) { Write-Host "Cancelled."; exit 0 }
                $TargetDir = Resolve-ExistingDir -Candidate $custom
                if (-not $TargetDir) { $TargetDir = Search-InstallFolder -RootDir $custom }
                if (-not $TargetDir) { throw "No existing $AppName install found at: $custom" }
            }
        }
    } elseif (-not $Yes) {
        $custom = Read-Host "No $AppName install auto-detected. Enter existing file path or folder to search (blank = install to $Prefix)"
        if ($custom) {
            $TargetDir = Resolve-ExistingDir -Candidate $custom
            if (-not $TargetDir) { $TargetDir = Search-InstallFolder -RootDir $custom }
            if (-not $TargetDir) { throw "No existing $AppName install found at: $custom" }
            $UpdateOnly = $true
        } else {
            $TargetDir = $Prefix
        }
    } else {
        $TargetDir = $Prefix
    }
}

New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$ActionLabel = if ($UpdateOnly) { "Updating existing $AppName in place at $TargetDir" } else { "Installing $AppName to $TargetDir" }
Write-Host $ActionLabel
Get-ChildItem -Path $ScriptDir -Force | Where-Object { $_.Name -notin @("install.ps1", "install-windows.ps1") } | ForEach-Object {
    $dest = Join-Path $TargetDir $_.Name
    Copy-Item -Path $_.FullName -Destination $dest -Recurse -Force
}
Write-Host "Completed in-place $AppName deployment at $TargetDir."

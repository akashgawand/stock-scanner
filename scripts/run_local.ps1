<#
.SYNOPSIS
    Run the Purple Setup Scanner backend and frontend together (Windows PowerShell).

.DESCRIPTION
    Starts two processes and keeps them running until you press Ctrl-C:

      * FastAPI / uvicorn   -> http://localhost:8000   (API + docs at /docs)
      * Next.js dev server  -> http://localhost:3000   (the UI)

    Each process writes its own log file under tmp/logs/ so the two output
    streams do not interleave into unreadable soup. The tail of each log is
    printed if a process dies early. (tmp/ is already listed in .gitignore, so
    the logs never show up in "git status".)

    On Ctrl-C both process trees are killed, including the children that
    uvicorn --reload and next dev spawn.

.PARAMETER ApiPort
    Port for the FastAPI backend. Default 8000.

.PARAMETER WebPort
    Port for the Next.js dev server. Default 3000.

.PARAMETER BackendOnly
    Start only the API.

.PARAMETER FrontendOnly
    Start only the UI.

.EXAMPLE
    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
    .\scripts\run_local.ps1

.EXAMPLE
    .\scripts\run_local.ps1 -ApiPort 8080 -WebPort 3001
#>
[CmdletBinding()]
param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 3000,
    [switch]$BackendOnly,
    [switch]$FrontendOnly
)

$ErrorActionPreference = "Stop"

function Write-Step($message) { Write-Host "==> $message" -ForegroundColor Cyan }
function Write-Ok($message) { Write-Host "    $message" -ForegroundColor Green }
function Write-Warn($message) { Write-Host "!!  $message" -ForegroundColor Yellow }

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ScannerDir = Join-Path $RepoRoot "services\scanner"
$WebDir = Join-Path $RepoRoot "apps\web"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$LogDir = Join-Path $RepoRoot "tmp\logs"

$runBackend = -not $FrontendOnly
$runFrontend = -not $BackendOnly

Write-Host ""
Write-Host "Purple Setup Scanner - local dev" -ForegroundColor Magenta
Write-Host "Repository: $RepoRoot"
Write-Host ""

# --- Preflight -------------------------------------------------------------

if ($runBackend -and -not (Test-Path $VenvPython)) {
    throw "Virtualenv not found at $VenvPython. Run .\scripts\setup_backend.ps1 first."
}
if ($runFrontend -and -not (Test-Path (Join-Path $WebDir "package.json"))) {
    throw "apps\web\package.json not found. The web app has not been created yet."
}
if ($runFrontend -and -not (Test-Path (Join-Path $WebDir "node_modules"))) {
    Write-Warn "apps\web\node_modules is missing. Run .\scripts\setup_frontend.ps1 first."
}

function Test-PortBusy([int]$port) {
    try {
        $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        return ($null -ne $conns)
    }
    catch {
        return $false
    }
}

if ($runBackend -and (Test-PortBusy $ApiPort)) {
    throw "Port $ApiPort is already in use. Stop the other process, or pass -ApiPort <n>."
}
if ($runFrontend -and (Test-PortBusy $WebPort)) {
    throw "Port $WebPort is already in use. Stop the other process, or pass -WebPort <n>."
}

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
$ApiLog = Join-Path $LogDir "backend.log"
$WebLog = Join-Path $LogDir "frontend.log"

# --- Start -----------------------------------------------------------------

$processes = @()

function Start-Child {
    param(
        [string]$Name,
        [string]$File,
        [string[]]$Arguments,
        [string]$WorkingDirectory,
        [string]$LogPath
    )
    if (Test-Path $LogPath) { Remove-Item $LogPath -Force }
    $proc = Start-Process -FilePath $File `
        -ArgumentList $Arguments `
        -WorkingDirectory $WorkingDirectory `
        -RedirectStandardOutput $LogPath `
        -RedirectStandardError "$LogPath.err" `
        -NoNewWindow -PassThru
    return [pscustomobject]@{ Name = $Name; Process = $proc; Log = $LogPath }
}

if ($runBackend) {
    Write-Step "Starting FastAPI backend on port $ApiPort"
    $processes += Start-Child -Name "backend" `
        -File $VenvPython `
        -Arguments @("-m", "uvicorn", "app.main:app", "--reload", "--port", "$ApiPort") `
        -WorkingDirectory $ScannerDir `
        -LogPath $ApiLog
    Write-Ok "log: $ApiLog"
}

if ($runFrontend) {
    Write-Step "Starting Next.js dev server on port $WebPort"
    $npm = "npm.cmd"
    if (-not (Get-Command $npm -ErrorAction SilentlyContinue)) { $npm = "npm" }
    $processes += Start-Child -Name "frontend" `
        -File $npm `
        -Arguments @("run", "dev", "--", "--port", "$WebPort") `
        -WorkingDirectory $WebDir `
        -LogPath $WebLog
    Write-Ok "log: $WebLog"
}

Write-Host ""
if ($runBackend) {
    Write-Host "  API    http://localhost:$ApiPort" -ForegroundColor Green
    Write-Host "  Docs   http://localhost:$ApiPort/docs" -ForegroundColor Green
}
if ($runFrontend) {
    Write-Host "  UI     http://localhost:$WebPort" -ForegroundColor Green
}
Write-Host ""
Write-Host "Press Ctrl-C to stop both." -ForegroundColor Yellow
Write-Host ""

# --- Supervise until Ctrl-C ------------------------------------------------

function Stop-Tree($proc) {
    if ($null -eq $proc -or $proc.HasExited) { return }
    # /T kills the whole tree: uvicorn --reload and next dev both fork children
    # that would otherwise keep the ports bound.
    & taskkill /PID $proc.Id /T /F 2>&1 | Out-Null
}

$trapCtrlC = $false
try {
    [Console]::TreatControlCAsInput = $true
    $trapCtrlC = $true
}
catch {
    # Non-interactive host (CI, redirected stdin): fall back to try/finally only.
    $trapCtrlC = $false
}

try {
    while ($true) {
        foreach ($entry in $processes) {
            if ($entry.Process.HasExited) {
                # ExitCode is not always populated on a Start-Process handle;
                # do not let reading it mask the real message.
                $code = "unknown"
                try { $code = $entry.Process.ExitCode } catch { }
                Write-Warn "$($entry.Name) exited with code $code. Last 30 log lines:"
                foreach ($file in @($entry.Log, "$($entry.Log).err")) {
                    if ((Test-Path $file) -and (Get-Item $file).Length -gt 0) {
                        Write-Host "--- $file ---" -ForegroundColor DarkGray
                        Get-Content $file -Tail 30 | ForEach-Object { Write-Host "    $_" }
                    }
                }
                throw "$($entry.Name) stopped."
            }
        }

        if ($trapCtrlC -and [Console]::KeyAvailable) {
            $key = [Console]::ReadKey($true)
            if (($key.Modifiers -band [ConsoleModifiers]::Control) -and ($key.Key -eq [ConsoleKey]::C)) {
                Write-Host ""
                Write-Step "Ctrl-C received, shutting down"
                break
            }
        }

        Start-Sleep -Milliseconds 300
    }
}
finally {
    if ($trapCtrlC) {
        try { [Console]::TreatControlCAsInput = $false } catch { }
    }
    foreach ($entry in $processes) {
        Stop-Tree $entry.Process
    }
    Write-Host ""
    Write-Ok "Stopped."
    Write-Host ""
}

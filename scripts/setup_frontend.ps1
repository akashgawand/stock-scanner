<#
.SYNOPSIS
    One-shot local setup for the Purple Setup Scanner web frontend (Windows PowerShell).

.DESCRIPTION
    Idempotent: safe to run repeatedly. It will

      1. install the Node dependencies in apps/web ("npm ci" when a lockfile
         exists, otherwise "npm install"),
      2. create apps/web/.env.local if it is missing - from
         apps/web/.env.example when that file exists, otherwise from a minimal
         built-in default. It NEVER overwrites an existing .env.local.

    Requires Node.js 20 or newer on PATH. This project is developed on
    Node v20.20.1 with npm 11.16.0.

.EXAMPLE
    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
    .\scripts\setup_frontend.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

function Write-Step($message) { Write-Host "==> $message" -ForegroundColor Cyan }
function Write-Ok($message) { Write-Host "    $message" -ForegroundColor Green }
function Write-Warn($message) { Write-Host "!!  $message" -ForegroundColor Yellow }

$RepoRoot = Split-Path -Parent $PSScriptRoot
$WebDir = Join-Path $RepoRoot "apps\web"
$PackageJson = Join-Path $WebDir "package.json"
$LockFile = Join-Path $WebDir "package-lock.json"
$EnvExample = Join-Path $WebDir ".env.example"
$EnvLocal = Join-Path $WebDir ".env.local"

Write-Host ""
Write-Host "Purple Setup Scanner - frontend setup" -ForegroundColor Magenta
Write-Host "Repository: $RepoRoot"
Write-Host ""

if (-not (Test-Path $PackageJson)) {
    throw "Cannot find $PackageJson. The web app has not been created yet, or you are outside the repository."
}

# --- Node toolchain --------------------------------------------------------

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js is not on PATH. Install Node 20 LTS from https://nodejs.org and re-run."
}
Write-Step "Node toolchain"
Write-Ok "node $(node --version)"
Write-Ok "npm  $(npm --version)"

# --- 1. Dependencies -------------------------------------------------------

# npm is a .cmd shim on Windows, so it must be invoked through cmd.exe when
# called from a script; "npm.cmd" is the reliable form.
$npm = "npm.cmd"
if (-not (Get-Command $npm -ErrorAction SilentlyContinue)) { $npm = "npm" }

Push-Location $WebDir
try {
    if (Test-Path $LockFile) {
        Write-Step "Installing Node dependencies (npm ci - lockfile found)"
        & $npm ci
        if ($LASTEXITCODE -ne 0) {
            Write-Warn "'npm ci' failed (this happens when the lockfile is out of sync). Retrying with 'npm install'."
            & $npm install
            if ($LASTEXITCODE -ne 0) { throw "npm install failed with exit code $LASTEXITCODE" }
        }
    }
    else {
        Write-Step "Installing Node dependencies (npm install - no lockfile yet)"
        & $npm install
        if ($LASTEXITCODE -ne 0) { throw "npm install failed with exit code $LASTEXITCODE" }
    }
    Write-Ok "Dependencies installed"
}
finally {
    Pop-Location
}

# --- 2. apps/web/.env.local ------------------------------------------------

Write-Step "Checking apps/web/.env.local"
if (Test-Path $EnvLocal) {
    Write-Ok ".env.local already exists - left untouched"
}
elseif (Test-Path $EnvExample) {
    Copy-Item -Path $EnvExample -Destination $EnvLocal
    Write-Ok "Created apps/web/.env.local from apps/web/.env.example"
}
else {
    # The frontend only needs to know where the API lives.
    $default = @"
# Base URL of the FastAPI backend. Must be reachable from the BROWSER,
# not just from the Next.js server, because the UI calls it directly.
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
"@
    Set-Content -Path $EnvLocal -Value $default -Encoding utf8
    Write-Ok "Created apps/web/.env.local with the default API base URL"
    Write-Warn "apps/web/.env.example was not found, so a minimal default was written."
}

Write-Host ""
Write-Host "Frontend setup complete." -ForegroundColor Green
Write-Host "Start the UI with:"
Write-Host "    cd apps\web"
Write-Host "    npm run dev        # http://localhost:3000"
Write-Host ""

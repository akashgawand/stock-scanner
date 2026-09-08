<#
.SYNOPSIS
    One-shot local setup for the Purple Setup Scanner backend (Windows PowerShell).

.DESCRIPTION
    Idempotent: safe to run as many times as you like. It will

      1. create the virtualenv at <repo>/.venv if it is missing (never recreates
         an existing one),
      2. install services/scanner/requirements-dev.txt into it,
      3. copy .env.example to .env if .env does not exist (it NEVER overwrites
         an existing .env),
      4. warn if TOKEN_ENCRYPTION_KEY is still blank and tell you how to fill it,
      5. run "alembic upgrade head" to bring the database schema up to date.

    Step 5 needs a reachable PostgreSQL database. Create it first with:
        psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"

.PARAMETER SkipMigrations
    Do everything except "alembic upgrade head". Useful when PostgreSQL is not
    running yet.

.PARAMETER Python
    The interpreter used to CREATE the virtualenv. Defaults to "py -3.13".
    Ignored when .venv already exists.

.EXAMPLE
    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
    .\scripts\setup_backend.ps1

.EXAMPLE
    .\scripts\setup_backend.ps1 -SkipMigrations
#>
[CmdletBinding()]
param(
    [switch]$SkipMigrations,
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"

# --- Small helpers ---------------------------------------------------------

function Write-Step($message) { Write-Host "==> $message" -ForegroundColor Cyan }
function Write-Ok($message) { Write-Host "    $message" -ForegroundColor Green }
function Write-Warn($message) { Write-Host "!!  $message" -ForegroundColor Yellow }

# PowerShell's $ErrorActionPreference does not turn a failing .exe into a
# terminating error, so external commands are checked explicitly.
function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$File,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [string]$WorkingDirectory = $null
    )
    $previous = $null
    if ($WorkingDirectory) {
        $previous = (Get-Location).Path
        Set-Location $WorkingDirectory
    }
    try {
        & $File @Arguments
        if ($LASTEXITCODE -ne 0) {
            throw "Command failed with exit code ${LASTEXITCODE}: $File $($Arguments -join ' ')"
        }
    }
    finally {
        if ($previous) { Set-Location $previous }
    }
}

# --- Locate the repository -------------------------------------------------

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ScannerDir = Join-Path $RepoRoot "services\scanner"
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$Requirements = Join-Path $ScannerDir "requirements-dev.txt"
$EnvExample = Join-Path $RepoRoot ".env.example"
$EnvFile = Join-Path $RepoRoot ".env"

Write-Host ""
Write-Host "Purple Setup Scanner - backend setup" -ForegroundColor Magenta
Write-Host "Repository: $RepoRoot"
Write-Host ""

if (-not (Test-Path $Requirements)) {
    throw "Cannot find $Requirements. Run this script from inside the repository."
}

# --- 1. Virtualenv ---------------------------------------------------------

if (Test-Path $VenvPython) {
    Write-Step "Virtualenv already present, reusing it"
    Write-Ok $VenvPython
}
else {
    Write-Step "Creating virtualenv at .venv"
    if ($Python) {
        # User supplied something like "C:\Python313\python.exe".
        Invoke-Checked -File $Python -Arguments @("-m", "venv", $VenvDir)
    }
    elseif (Get-Command py -ErrorAction SilentlyContinue) {
        # The Windows Python launcher. 3.13 is what this project is developed on.
        Invoke-Checked -File "py" -Arguments @("-3.13", "-m", "venv", $VenvDir)
    }
    elseif (Get-Command python -ErrorAction SilentlyContinue) {
        Write-Warn "The 'py' launcher was not found; falling back to 'python' on PATH."
        Invoke-Checked -File "python" -Arguments @("-m", "venv", $VenvDir)
    }
    else {
        throw "No Python interpreter found. Install Python 3.12 or newer, then re-run."
    }
    Write-Ok "Created $VenvDir"
}

$version = & $VenvPython "--version"
Write-Ok "Interpreter: $version"

# --- 2. Dependencies -------------------------------------------------------

Write-Step "Installing backend dependencies (requirements-dev.txt)"
Invoke-Checked -File $VenvPython -Arguments @("-m", "pip", "install", "--upgrade", "pip")
Invoke-Checked -File $VenvPython -Arguments @("-m", "pip", "install", "-r", $Requirements)
Write-Ok "Dependencies installed"

# --- 3. .env ---------------------------------------------------------------

Write-Step "Checking .env"
if (Test-Path $EnvFile) {
    Write-Ok ".env already exists - left untouched"
}
elseif (Test-Path $EnvExample) {
    Copy-Item -Path $EnvExample -Destination $EnvFile
    Write-Ok "Created .env from .env.example"
}
else {
    Write-Warn "No .env and no .env.example found. Create .env by hand - see docs/SETUP.md."
}

# --- 4. TOKEN_ENCRYPTION_KEY ----------------------------------------------

$keyMissing = $true
if (Test-Path $EnvFile) {
    # \S+ matters: "TOKEN_ENCRYPTION_KEY=   " is blank, not set.
    $keyLine = Select-String -Path $EnvFile -Pattern '^\s*TOKEN_ENCRYPTION_KEY\s*=\s*\S+' -ErrorAction SilentlyContinue
    if ($keyLine) { $keyMissing = $false }
}

if ($keyMissing) {
    Write-Warn "TOKEN_ENCRYPTION_KEY is blank in .env."
    Write-Warn "Upstox tokens are encrypted at rest, so the backend needs this key."
    Write-Warn "Generate one with:"
    Write-Warn "    .venv\Scripts\python.exe scripts\generate_key.py"
    Write-Warn "then paste it into .env as  TOKEN_ENCRYPTION_KEY=<value>"
}
else {
    Write-Ok "TOKEN_ENCRYPTION_KEY is set"
}

# --- 5. Migrations ---------------------------------------------------------

if ($SkipMigrations) {
    Write-Step "Skipping database migrations (-SkipMigrations)"
}
else {
    Write-Step "Applying database migrations (alembic upgrade head)"
    try {
        Invoke-Checked -File $VenvPython -Arguments @("-m", "alembic", "upgrade", "head") -WorkingDirectory $ScannerDir
        Write-Ok "Database schema is up to date"
    }
    catch {
        Write-Warn "Migrations failed: $($_.Exception.Message)"
        Write-Warn "Common causes:"
        Write-Warn "  * the database does not exist yet ->"
        Write-Warn "      psql -U postgres -h localhost -c ""CREATE DATABASE purple_scanner;"""
        Write-Warn "  * PostgreSQL is not running, or DATABASE_URL in .env is wrong"
        Write-Warn "  * the wrong password in DATABASE_URL (password authentication failed)"
        Write-Warn "See docs/SETUP.md -> Troubleshooting."
        exit 1
    }
}

Write-Host ""
Write-Host "Backend setup complete." -ForegroundColor Green
Write-Host "Start the API with:"
Write-Host "    cd services\scanner"
Write-Host "    ..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000"
Write-Host ""

<#
.SYNOPSIS
    Load the project-root .env into the environment, then start the FastAPI backend and the Streamlit frontend.

.DESCRIPTION
    src/config.py reads settings with os.getenv only, so values in .env (such as GEOCODING_PROVIDER and
    GEOCODING_USER_AGENT) reach the app only when they are in the environment of the process that starts it.
    Variables already set in the current shell are not overridden.

.EXAMPLE
    .\scripts\start.ps1            # API in a new window, Streamlit in this window
    .\scripts\start.ps1 -Only api  # API only (uvicorn --reload)
    .\scripts\start.ps1 -Only app  # Streamlit only
#>
param(
    [ValidateSet("all", "api", "app")]
    [string]$Only = "all"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# Load KEY=VALUE lines from .env (same rules as src/data_pipeline/common.py load_env).
$envFile = Join-Path $root ".env"
if (Test-Path $envFile) {
    foreach ($line in [System.IO.File]::ReadAllLines($envFile, [System.Text.Encoding]::UTF8)) {
        $line = $line.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { continue }
        $key, $value = $line.Split("=", 2)
        $key = $key.Trim()
        $value = $value.Trim().Trim('"', "'")
        if ($null -eq [Environment]::GetEnvironmentVariable($key, "Process")) {
            [Environment]::SetEnvironmentVariable($key, $value, "Process")
        }
    }
    Write-Host "Loaded .env"
} else {
    Write-Host "No .env found; using defaults from src/config.py"
}

$provider = if ($env:GEOCODING_PROVIDER) { $env:GEOCODING_PROVIDER } else { "local" }
Write-Host "GEOCODING_PROVIDER = $provider"
if ($provider -eq "nominatim" -and (-not $env:GEOCODING_USER_AGENT -or $env:GEOCODING_USER_AGENT -match "example\.com")) {
    Write-Warning "GEOCODING_PROVIDER is nominatim but GEOCODING_USER_AGENT has no real contact email. Set it in .env."
}

# Prefer the project virtualenv when it exists.
$venvPython = Join-Path $root ".venv\Scripts\python.exe"
$python = if (Test-Path $venvPython) { $venvPython } else { "python" }

if ($Only -eq "api") {
    & $python -m uvicorn src.api.app:app --reload
    exit $LASTEXITCODE
}
if ($Only -eq "all") {
    # The new window inherits this process's environment, including the .env values.
    Start-Process powershell -WorkingDirectory $root -ArgumentList @(
        "-NoExit", "-Command", "& '$python' -m uvicorn src.api.app:app --reload"
    )
    Write-Host "API starting in a new window: http://127.0.0.1:8000/health"
}
Write-Host "Streamlit: http://localhost:8501"
& $python -m streamlit run app.py
exit $LASTEXITCODE

# One-command launcher for the demo (Windows PowerShell).
#   .\run_demo.ps1            -> start the app (trains the model / seeds demo data on first run)
#   .\run_demo.ps1 -Reseed    -> rebuild demo data relative to today's date
#   .\run_demo.ps1 -Test      -> run the test-suite
param([switch]$Reseed, [switch]$Test, [int]$Port = 8501)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Prefer a venv outside OneDrive (avoids syncing thousands of files); fall back to .\.venv
$venv = Join-Path $env:USERPROFILE "venvs\readmit"
if (-not (Test-Path "$venv\Scripts\python.exe")) { $venv = Join-Path $PSScriptRoot ".venv" }
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment at $venv ..."
    python -m venv $venv
    & "$venv\Scripts\python.exe" -m pip install --upgrade pip
    & "$venv\Scripts\python.exe" -m pip install -r requirements.txt
}
$py = "$venv\Scripts\python.exe"

if ($Test)   { & $py -m pytest tests -q; exit $LASTEXITCODE }
if ($Reseed) { & $py -m readmit.seed_demo; exit $LASTEXITCODE }

& $py -m streamlit run app/streamlit_app.py --server.port $Port

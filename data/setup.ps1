# Run in your own PowerShell terminal, where GitHub/PyPI work.
# No repository initialization, pushes, merges, model weights or local model service.
$ErrorActionPreference = 'Stop'
$workspacePath = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $workspacePath
& py -3.11 -c "import sys; assert sys.version_info[:2] == (3,11)"
if ($LASTEXITCODE -ne 0) {
    throw 'Python 3.11 is required. Install it first, then rerun this script.'
}
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    & py -3.11 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
}
& .\.venv\Scripts\python.exe -c "import sys; assert sys.version_info[:2] == (3,11), 'Existing .venv is not Python 3.11'"
if ($LASTEXITCODE -ne 0) { throw 'Existing .venv must be reviewed; it was not overwritten.' }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Pinned requirements failed; shared requirements were not changed.' }
& .\.venv\Scripts\python.exe -m data.prepare_dataset --download
if ($LASTEXITCODE -ne 0) { throw 'Dataset remains incomplete; check data/dataset_status.json.' }
& .\.venv\Scripts\python.exe scripts/seed.py --check-only
if ($LASTEXITCODE -ne 0) { throw 'Dataset preflight failed; storage was not reset.' }
New-Item -ItemType Directory -Path '.setup' -Force | Out-Null
& .\.venv\Scripts\python.exe -m pytest tests/test_ingest.py -q -ra --basetemp=.setup/pytest --junitxml=data/docs/pytest-results.xml
if ($LASTEXITCODE -ne 0) { throw 'Intake tests failed.' }
& .\.venv\Scripts\python.exe -m data.record_verification
if ($LASTEXITCODE -ne 0) { throw 'Acceptance remains incomplete; check data/docs/verification.json.' }
& .\.venv\Scripts\python.exe -m data.update_flowchart
Write-Output 'Setup and verification finished. Run scripts/seed.py to rebuild generated storage when ready.'

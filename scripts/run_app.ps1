Write-Host "Starting SimPy NetSim 3D Server at http://127.0.0.1:8000 ..." -ForegroundColor Cyan
& "$PSScriptRoot\..\.venv\Scripts\python.exe" -m uvicorn src.server.app:app --host 127.0.0.1 --port 8000

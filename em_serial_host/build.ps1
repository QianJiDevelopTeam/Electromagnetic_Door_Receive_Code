param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$buildRoot = Join-Path $env:TEMP "em_serial_monitor_build"

Push-Location $root
try {
    & $Python -m pip install -r (Join-Path $root "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "pyserial installation failed" }

    & $Python -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller installation failed" }

    & $Python -m PyInstaller `
        --noconfirm `
        --clean `
        --onefile `
        --windowed `
        --name EM_Serial_Monitor `
        --distpath (Join-Path $root "dist") `
        --workpath (Join-Path $buildRoot "work") `
        --specpath (Join-Path $buildRoot "spec") `
        --paths $root `
        --hidden-import serial.tools.list_ports `
        (Join-Path $root "em_serial_monitor.py")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

    Write-Host ""
    Write-Host "Built: $(Join-Path $root 'dist\EM_Serial_Monitor.exe')"
}
finally {
    Pop-Location
}

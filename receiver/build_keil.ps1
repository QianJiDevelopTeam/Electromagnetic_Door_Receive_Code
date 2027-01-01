$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $uv = $env:UV251
    if (!$uv) {
        $key = 'HKLM:\SOFTWARE\WOW6432Node\Keil\Products\C251'
        $dir = (Get-ItemProperty $key).Path
        $uv = Join-Path (Split-Path $dir.TrimEnd('\')) 'UV4\UV4.exe'
    }
    if (!(Test-Path $uv)) { throw 'Set UV251 to the C251 installation UV4.exe path.' }
    $proc = Start-Process $uv -ArgumentList '-r Receiver.uvproj -o build.log -j0' -Wait -PassThru
    if ($proc.ExitCode -ne 0) { throw 'Keil reported warnings or errors. See build.log.' }
    python check_hex.py
    if ($LASTEXITCODE -ne 0) { throw 'HEX validation failed.' }
} finally { Pop-Location }

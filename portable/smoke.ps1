# CI checks the actual ZIP and native launcher with synthetic data only.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$dist = Join-Path (Split-Path $PSScriptRoot -Parent) 'dist'
$zip = Join-Path $dist 'dashboard-windows-x64-portable.zip'
$expected = ((Get-Content "$zip.sha256" -Raw).Trim() -split '\s+')[0]
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw 'Checksum mismatch' }
$test = Join-Path $env:RUNNER_TEMP 'Dashboard portable 테스트'
Expand-Archive -LiteralPath $zip -DestinationPath $test
$root = Join-Path $test 'Dashboard-portable'
# The local catalog and Code Gen picker must be present in the extracted package.
foreach ($entry in @('app/ai_chat/local_catalog.py', 'app/codegen/metadata_picker.py', 'app/codegen/extra_vo.py', 'app/script_runner.py', 'app/script_receipts.py')) {
    if (-not (Test-Path -LiteralPath (Join-Path (Join-Path $root 'runtime') $entry) -PathType Leaf)) {
        throw "Missing packaged Code Gen dependency: $entry"
    }
}
# Shell extraction exercises the embedded icon resource, independent of WebView2.
Add-Type -AssemblyName System.Drawing
$embedded = [System.Drawing.Icon]::ExtractAssociatedIcon((Join-Path $root 'Dashboard.exe'))
if (-not $embedded) { throw 'No executable icon' }
try {
    $bitmap = $embedded.ToBitmap()
    try {
        $red = $bitmap.GetPixel([int]($bitmap.Width * 0.5), [int]($bitmap.Height * 0.17))
        if ($red.R -lt 140 -or $red.R -lt ($red.G * 2)) { throw 'The EXE does not expose the Red Dash icon' }
    } finally { $bitmap.Dispose() }
} finally { $embedded.Dispose() }
$python = Join-Path $root 'runtime\python.exe'
$fixture = Join-Path $root 'fixture data'
$appPort = 18761
@("data_dir = 'fixture data'", "port = $appPort") | Set-Content -LiteralPath (Join-Path $root 'config.toml')
Push-Location (Join-Path $root 'runtime')
try {
    & $python -c "import launch; assert launch.webview_installed(), 'CI needs WebView2'"
    & $python -m app.testing.worker --help
    & $python -c "from app.script_runner import list_scripts; assert list_scripts()"
    $probeWorkspace = Join-Path $env:RUNNER_TEMP 'Script smoke workspace'
    $probeFolder = Join-Path $probeWorkspace 'app\script'
    New-Item -ItemType Directory -Force -Path $probeFolder | Out-Null
    $probeName = 'test safe batch.bat'
    @('@echo off', 'echo SCRIPT_SMOKE_OK') | Set-Content -LiteralPath (Join-Path $probeFolder $probeName) -Encoding ascii
    $prevWorkspace = $env:KJA_PORTABLE_WORKSPACE
    try {
        $env:KJA_PORTABLE_WORKSPACE = $probeWorkspace
        & $python -c "from app.script_runner import run_script; r=run_script('local:test safe batch.bat'); assert r.exit_code == 0 and 'SCRIPT_SMOKE_OK' in r.output, r"
    } finally { $env:KJA_PORTABLE_WORKSPACE = $prevWorkspace }
}
finally { Pop-Location }
$launcher = Start-Process -FilePath (Join-Path $root 'Dashboard.exe') -PassThru
$workerPid = $null
try {
    $until = (Get-Date).AddSeconds(75)
    $verified = $false
    do {
        Start-Sleep -Milliseconds 500
        if ($launcher.HasExited) { throw 'Dashboard.exe exited before startup' }
        $server = Get-CimInstance Win32_Process -Filter "ParentProcessId = $($launcher.Id)" | Where-Object Name -eq 'pythonw.exe' | Select-Object -First 1
        if (-not $server) { continue }
        $workerPid = $server.ProcessId
        $ports = @(Get-NetTCPConnection -OwningProcess $workerPid -State Listen -ErrorAction SilentlyContinue)
        if (-not $ports) { continue }
        if ($appPort -notin $ports.LocalPort) { throw 'Configured port was not used' }
        if ($ports.LocalAddress | Where-Object { $_ -ne '127.0.0.1' }) { throw 'Non-loopback Dashboard listener' }
        try { $page = Invoke-WebRequest "http://127.0.0.1:$($ports[0].LocalPort)/" -TimeoutSec 5 }
        catch { continue }
        $view = Get-CimInstance Win32_Process -Filter "ParentProcessId = $workerPid" |
            Where-Object Name -eq 'pythonw.exe' | ForEach-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue } |
            Where-Object { $_.MainWindowTitle -eq 'KJA Dashboard' } | Select-Object -First 1
        $verified = $view -and $page.StatusCode -eq 200 -and $page.Content.Contains('KJA Dashboard') -and
            (Test-Path (Join-Path $fixture 'dashboard.db'))
    } while (-not $verified -and (Get-Date) -lt $until)
    if (-not $verified) { throw 'Native window, localhost page or configured SQLite path was not observed' }
    $brand = Invoke-WebRequest "http://127.0.0.1:$appPort/assets/red-dash.svg" -TimeoutSec 5
    if ($brand.StatusCode -ne 200 -or [string]$page.Content -notmatch 'red-dash.svg') {
        throw 'The KJA_BOARD header icon is missing from the portable app'
    }
    if (-not $view.CloseMainWindow()) { throw 'Could not close Dashboard window' }
    if (-not $launcher.WaitForExit(15000)) { throw 'Local server did not exit after closing the window' }
    if ($launcher.ExitCode -ne 0) { throw "Launcher exit code $($launcher.ExitCode)" }
}
finally {
    $log = Join-Path $fixture 'dashboard-portable.log'
    if (Test-Path $log) { Get-Content $log }
    if (-not $launcher.HasExited) {
        & taskkill.exe /PID $launcher.Id /T /F
    }
}

# Verify the same native launch settings in WebView2 without opening a debugger port.
$env:DASHBOARD_DB_PATH = Join-Path $fixture 'dashboard.db'
$probe = Join-Path $PSScriptRoot 'smoke_selection.py'
$nativeProbe = Start-Process -FilePath $python -ArgumentList @( ('"{0}"' -f $probe), '18762') -NoNewWindow -PassThru
if (-not $nativeProbe.WaitForExit(45000)) {
    & taskkill.exe /PID $nativeProbe.Id /T /F
    throw 'Native selection probe timed out'
}
if ($nativeProbe.ExitCode -ne 0) { throw "Native selection probe failed: $($nativeProbe.ExitCode)" }

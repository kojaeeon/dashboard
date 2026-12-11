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
$python = Join-Path $root 'runtime\python.exe'
$fixture = Join-Path $root 'fixture data'
"data_dir = 'fixture data'" | Set-Content -LiteralPath (Join-Path $root 'config.toml')
Push-Location (Join-Path $root 'runtime')
try {
    & $python -c "import launch; assert launch.webview_installed(), 'CI needs WebView2'"
    & $python -m app.testing.worker --help
    & $python -c "from app.pyscript_runner import list_scripts; assert list_scripts()"
    & $python -c "import sys; from app.common.database import Database; from app.ai_chat.history import History; History(Database(sys.argv[1])).append(None, 'Selection smoke', 'Before: copy only this part. After.', 'test/local')" (Join-Path $fixture 'dashboard.db')
}
finally { Pop-Location }
# Inspect the actual WebView2 in this disposable CI run only.
$listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
$listener.Start()
$cdpPort = $listener.LocalEndpoint.Port
$listener.Stop()
$previousBrowserArgs = $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS
try {
    $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = "--remote-debugging-address=127.0.0.1 --remote-debugging-port=$cdpPort"
    $launcher = Start-Process -FilePath (Join-Path $root 'Dashboard.exe') -PassThru
}
finally { $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $previousBrowserArgs }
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
    & $python (Join-Path $PSScriptRoot 'smoke_selection.py') $cdpPort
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

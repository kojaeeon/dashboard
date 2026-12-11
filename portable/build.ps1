# Run on Windows x64 from a Visual Studio Developer environment.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$repo = Split-Path $PSScriptRoot -Parent
Set-Location $repo
$dist = Join-Path $repo 'dist'
$package = Join-Path $dist 'Dashboard-portable'
$runtime = Join-Path $package 'runtime'
if (Test-Path $package) { throw 'Remove the previous build output before rebuilding (do not build in a user installation).' }
New-Item -ItemType Directory -Path $runtime | Out-Null

$version = (python -c 'import sys; print(".".join(map(str,sys.version_info[:3])))').Trim()
$majorMinor = ($version.Split('.')[0..1] -join '')
$zip = Join-Path $dist 'python-embed.zip'
Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$version/python-$version-embed-amd64.zip" -OutFile $zip
Expand-Archive -LiteralPath $zip -DestinationPath $runtime
@("python$majorMinor.zip", '.', 'site-packages', 'import site') |
    Set-Content -Encoding ascii (Join-Path $runtime "python$majorMinor._pth")
python -m pip install --disable-pip-version-check --only-binary nicegui,pythonnet,clr_loader,playwright --target "$runtime\site-packages" 'nicegui[native]==3.19.0' .
# Include only tracked app/resources, not user-created scripts or secrets.
$sourceArchive = Join-Path $dist 'tracked-source.zip'
git archive --format=zip "--output=$sourceArchive" HEAD app examples docs
Expand-Archive -LiteralPath $sourceArchive -DestinationPath $runtime
Copy-Item portable/launch.py $runtime
Copy-Item portable/config.toml,portable/README.md $package
$iconResource = Join-Path $dist 'launcher.res'
Push-Location 'portable'
try { rc.exe /nologo /fo "$iconResource" launcher.rc }
finally { Pop-Location }
cl.exe /nologo /O2 /std:c17 /W3 /DUNICODE /D_UNICODE portable/launcher.c /Fo:"$dist\launcher.obj" "$iconResource" /link /SUBSYSTEM:WINDOWS /OUT:"$package\Dashboard.exe" user32.lib

# Confirm import isolation, packaged resources and executable architecture before zipping.
& "$runtime\python.exe" -X utf8 -c "import app.runtime, nicegui, webview, playwright, sqlite3; assert app.runtime.SOURCE_ROOT.name == 'runtime'; assert (app.runtime.SOURCE_ROOT / 'app/docs/templates/default.md').is_file()"
$bytes = [IO.File]::ReadAllBytes("$package\Dashboard.exe")
$pe = [BitConverter]::ToInt32($bytes, 60)
if ([BitConverter]::ToUInt16($bytes, $pe + 4) -ne 0x8664) { throw 'The launcher is not Windows x64.' }
$archive = Join-Path $dist 'dashboard-windows-x64-portable.zip'
Compress-Archive -LiteralPath $package -DestinationPath $archive -CompressionLevel Optimal
$hash = (Get-FileHash $archive -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -Encoding ascii -Path "$archive.sha256" -Value "$hash  dashboard-windows-x64-portable.zip"

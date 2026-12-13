# Builds LogWeave for Windows, smoke-tests it and zips it. The one build command.
#
#   .\packaging\build.ps1                     build, smoke-test, zip
#   .\packaging\build.ps1 -SkipTests          build and zip only
#   .\packaging\build.ps1 -Clean              also discard PyInstaller's cache first
#   .\packaging\build.ps1 --sign --sign-sha1 <thumbprint>
#                                             anything else goes to build_exe.py as-is
#
# Output (dist\ is gitignored; releases go to GitHub Releases):
#   dist\LogWeave\LogWeave.exe
#   dist\LogWeave-<version>-win64.zip  and  .zip.sha256
#
# The work is done by packaging\build_exe.py, which already builds in %TEMP%, moves the
# result into dist\ patiently (the repo is in OneDrive), prunes Qt, stages the licence
# texts and can sign. This wrapper gives it the same front door as every other project
# and adds the smoke test and checksum.

#Requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$Clean,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$BuilderArgs = @()
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$python = Join-Path $repo '.venv\Scripts\python.exe'
$distDir = Join-Path $repo 'dist'
$appDir = Join-Path $distDir 'LogWeave'
$exe = Join-Path $appDir 'LogWeave.exe'

function Write-Step($message) { Write-Host "`n=== $message ===" -ForegroundColor Cyan }
function Write-Pass($message) { Write-Host "  PASS  $message" -ForegroundColor Green }
function Write-Fail($message) { Write-Host "  FAIL  $message" -ForegroundColor Red }

if (-not (Test-Path $python)) {
    throw "No .venv. Run:  py -m venv .venv; .\.venv\Scripts\pip.exe install -e `".[gui,dev,build]`""
}

$versionFile = Join-Path $repo 'src\logweave\__init__.py'
$versionMatch = Select-String -Path $versionFile -Pattern '__version__\s*=\s*"([^"]+)"'
if (-not $versionMatch) { throw "Couldn't read __version__ from $versionFile" }
$version = $versionMatch.Matches[0].Groups[1].Value
$zipPath = Join-Path $distDir "LogWeave-$version-win64.zip"
$hashPath = "$zipPath.sha256"

Write-Step "Building LogWeave $version"
foreach ($stale in @($zipPath, $hashPath)) {
    if (Test-Path $stale) { Remove-Item -Force $stale }
}

$buildArgs = @((Join-Path $PSScriptRoot 'build_exe.py'))
if ($Clean) { $buildArgs += '--clean' }
$buildArgs += $BuilderArgs
# build_exe.py and PyInstaller log to stderr; under 'Stop', Windows PowerShell 5.1 turns
# that into a terminating error whenever stderr is redirected. Judge by the exit code.
$ErrorActionPreference = 'Continue'
& $python @buildArgs
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0) { throw "build_exe.py failed (exit $LASTEXITCODE)" }
if (-not (Test-Path $exe)) { throw "Build finished but $exe is missing" }

# The end-user read-me ships beside the exe.
Copy-Item (Join-Path $PSScriptRoot 'README.txt') (Join-Path $appDir 'README.txt')

$failures = @()
if ($SkipTests) {
    Write-Step 'Smoke test skipped (-SkipTests)'
} else {
    # Windowed exe: run it with Start-Process -Wait and redirect its output to files,
    # the only way to see what it printed.
    Write-Step 'Smoke test: --selfcheck'
    $work = Join-Path ([System.IO.Path]::GetTempPath()) "logweave-smoke-$PID"
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        $outFile = Join-Path $work 'selfcheck.out'
        $errFile = Join-Path $work 'selfcheck.err'
        $proc = Start-Process -FilePath $exe -ArgumentList '--selfcheck' `
            -RedirectStandardOutput $outFile -RedirectStandardError $errFile `
            -PassThru -Wait -WindowStyle Hidden
        $output = Get-Content $outFile -Raw -ErrorAction SilentlyContinue
        if ($proc.ExitCode -eq 0 -and $output -match 'self-check OK') {
            Write-Pass 'the packaged app opens a log through the worker path; icon and licences bundled'
        } else {
            Write-Fail "exit $($proc.ExitCode)"
            Get-Content $errFile -ErrorAction SilentlyContinue | Select-Object -Last 15
            $failures += 'selfcheck'
        }
    } finally {
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    }
}

# Zipped even when the smoke test failed, so the bundle is there to investigate.
Write-Step 'Packaging'
Compress-Archive -Path $appDir -DestinationPath $zipPath -CompressionLevel Optimal
# "<hash> *<file>" is sha256sum format; ASCII, LF, no BOM, so either tool can check it.
$hash = (Get-FileHash $zipPath -Algorithm SHA256).Hash.ToLower()
[System.IO.File]::WriteAllText($hashPath, "$hash *$(Split-Path -Leaf $zipPath)`n", [System.Text.Encoding]::ASCII)

Write-Step 'Done'
$zipMb = [math]::Round((Get-Item $zipPath).Length / 1MB, 1)
Write-Host "  folder  $appDir"
Write-Host "  zip     $zipPath  ($zipMb MB)"
Write-Host "  sha256  $hash"

if ($failures.Count -gt 0) {
    Write-Host "`nBuilt, but the smoke test failed: $($failures -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "`nBuild OK." -ForegroundColor Green

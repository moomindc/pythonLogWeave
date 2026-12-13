@echo off
setlocal EnableDelayedExpansion
rem ===========================================================================
rem How long does LogWeave take to open these logs?  Nobody has to watch.
rem
rem All the measuring is in bench_open.ps1 -- read its header for how "opened"
rem is decided. In short: the clock stops when the process tree stops working
rem (CPU and working set both quiet for a while), timed from outside the
rem program, so the identical code measures Sublime and LogWeave.
rem
rem   bench_open_logweave.bat                 the 10 x 102MB set below
rem   bench_open_logweave.bat "C:\a\big.log"  those files instead
rem
rem Regenerate the corpus (2.1GB, keep it off OneDrive and off the HDD):
rem   python tools\gen_corpus.py --out C:\temp\logweave-perf --only perf ^
rem       --perf 1gb --perf-multi --perf-files 10
rem ===========================================================================

set "APP=%~dp0..\dist\LogWeave\LogWeave.exe"

rem Nothing to sandbox here: the command line wins over "reopen the last
rem profile" (FR-54, ui/app.py), so each run opens exactly these files.
set "APPFLAGS="

set "LABEL=logweave"
set "REPS=3"
set "TIMEOUT=900"
set "PERF=C:\temp\logweave-perf\perf-1gb"
if not exist "%~dp0..\bench-results" mkdir "%~dp0..\bench-results"
set "RESULTS=%~dp0..\bench-results\bench-open-results.csv"
set "TRACE=%~dp0..\bench-results\bench-open-trace-%LABEL%.csv"

if not exist "%APP%" (
    echo Not found: %APP%
    echo Build it first:  python packaging\build_exe.py
    exit /b 1
)

set "LOGS="
if not "%~1"=="" (
    set "LOGS=%*"
) else (
    for %%F in ("%PERF%\multi\part*.log") do set "LOGS=!LOGS! "%%~fF""
)
if not defined LOGS (
    echo No logs found in "%PERF%\multi".
    echo Generate the corpus -- see the header of this file -- or name files
    echo on the command line.
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0bench_open.ps1" ^
    -Exe "%APP%" -Label "%LABEL%" -Flags "%APPFLAGS%" -Reps %REPS% ^
    -TimeoutSeconds %TIMEOUT% -Results "%RESULTS%" -Trace "%TRACE%" %LOGS%
exit /b %ERRORLEVEL%

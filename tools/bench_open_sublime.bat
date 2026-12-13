@echo off
setlocal EnableDelayedExpansion
rem ===========================================================================
rem How long does Sublime Text take to open these logs?  Nobody has to watch,
rem and nobody has to click anything.
rem
rem All the measuring is in bench_open.ps1 -- read its header for how "opened"
rem is decided. In short: the clock stops when the process tree stops working
rem (CPU and working set both quiet for a while), timed from outside the
rem program, so the identical code measures Sublime and LogWeave.
rem
rem   bench_open_sublime.bat                 the 10 x 102MB set below
rem   bench_open_sublime.bat "C:\a\big.log"  those files instead
rem
rem Regenerate the corpus (2.1GB, keep it off OneDrive and off the HDD):
rem   python tools\gen_corpus.py --out C:\temp\logweave-perf --only perf ^
rem       --perf 1gb --perf-multi --perf-files 10
rem ===========================================================================

set "SUBL_SRC=C:\Program Files\Sublime Text"
set "SUBL=C:\temp\sublime-bench"
set "APP=%SUBL%\sublime_text.exe"
set "APPFLAGS="

rem Why a copy rather than the installed Sublime, and rather than --safe-mode:
rem
rem   --safe-mode would give a pristine profile, but it opens a message box
rem   that has to be OK'd, which is precisely what an unattended run cannot
rem   do. (bench_open.ps1 now closes stray dialogs anyway, but a benchmark
rem   should not be racing a dialog in the first place.)
rem
rem   The installed Sublime restores its session, so run 2 would reopen what
rem   run 1 had open and be charged for the same gigabyte twice, and whatever
rem   plugins are installed would join in.
rem
rem A copy with an empty Data\ directory beside the exe puts Sublime in
rem portable mode: same binary, its own settings, cache and session, stock
rem packages, and your real profile in %%APPDATA%% never touched. Delete
rem %SUBL% whenever you want a clean slate; it is rebuilt on the next run.
rem
rem To measure YOUR Sublime with its plugins and settings instead, point APP
rem at "%SUBL_SRC%\sublime_text.exe", close Sublime first, and set REPS=1 --
rem its session restore makes repeats meaningless.

set "LABEL=sublime"
set "REPS=3"
set "TIMEOUT=900"
set "PERF=C:\temp\logweave-perf\perf-1gb"
if not exist "%~dp0..\bench-results" mkdir "%~dp0..\bench-results"
set "RESULTS=%~dp0..\bench-results\bench-open-results.csv"
set "TRACE=%~dp0..\bench-results\bench-open-trace-%LABEL%.csv"

if not exist "%SUBL_SRC%\sublime_text.exe" (
    echo Not found: %SUBL_SRC%\sublime_text.exe
    echo Edit SUBL_SRC at the top of this file.
    exit /b 1
)

if not exist "%APP%" (
    echo Building a throwaway portable Sublime in %SUBL% ...
    robocopy "%SUBL_SRC%" "%SUBL%" /E /NFL /NDL /NJH /NJS /nc /ns /np >nul
    if errorlevel 8 (
        echo robocopy failed.
        exit /b 1
    )
    if not exist "%SUBL%\Data" mkdir "%SUBL%\Data"
)

rem Sublime writes ~260 syntax-cache files into Data\ on its first launch.
rem One throwaway launch on a tiny file pays that once, so run 1 measures
rem opening a log rather than building a cache. Killed by PID, so an instance
rem of yours that happens to be running is not touched.
if not exist "%SUBL%\Data\Cache" (
    echo First run: letting it build its syntax cache once ...
    echo warmup>"%TEMP%\logweave-bench-warmup.txt"
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
        "$w = Start-Process '%APP%' -ArgumentList '%TEMP%\logweave-bench-warmup.txt' -PassThru; Start-Sleep -Seconds 15; Stop-Process -Id $w.Id -Force" >nul 2>&1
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

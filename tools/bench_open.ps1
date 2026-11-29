<#
    Time how long an app takes to open log files, with nobody holding a stopwatch.

    Both numbers this reports are measured from outside the program, so the same
    code measures Sublime Text and LogWeave and neither gets instrumented:

      window    launch -> the process tree owns a visible, titled window.
      settled   launch -> the process stopped working on the files.

    `settled` is the honest answer to "how long did it take to open these".
    `window` is not: LogWeave shows its frame in one tick and opens the files
    from the event loop afterwards (ui/app.py, NFR-1), so its window time is
    near zero however big the logs are, and Sublime paints a window with an
    empty view too.

    How "stopped working" is decided
    --------------------------------
    Every 100ms the process tree's CPU time and working set are sampled. The
    open is finished at the start of the first run of samples, lasting
    -IdleForSeconds, in which the tree burns less than -QuietCores of a core
    AND its working set moves less than -QuietWsMB. Memory is in there with
    CPU because a load can be I/O-bound -- a second of disk wait is quiet on
    the CPU but still growing the working set, and CPU alone would call it
    done. The clock is reported at the START of the quiet run, so the
    -IdleForSeconds of waiting is not charged to the app.

    A tree, not a process, because Sublime starts plugin_host beside itself.
    Children are re-enumerated once a second.

    Modal dialogs (window class #32770) belonging to the tree are closed as
    soon as they are seen, and counted in the run's note. Nothing unattended
    can click OK, so a dialog would otherwise sit there for the whole run.
    They are also kept out of the window detection, so the window clock can
    only be stopped by a real window.

    This is a settling detector, not an oracle: an app that idles mid-load for
    longer than -IdleForSeconds, or that keeps a busy animation running after
    the text is readable, would fool it. Run with -Trace to get every sample
    as a CSV and see the shape of what was measured.

    Usually called by bench_open_sublime.bat / bench_open_logweave.bat.

      powershell -NoProfile -File bench_open.ps1 `
          -Exe "C:\Program Files\Sublime Text\sublime_text.exe" `
          -Label sublime -Flags "-n --safe-mode" `
          C:\temp\logweave-perf\perf-1gb\single.log
#>
# PositionalBinding=$false so the trailing log paths cannot bind by position
# to -IdleForSeconds and friends; they fall through to $Files instead.
[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(Mandatory = $true)][string] $Exe,
    [Parameter(Mandatory = $true)][string] $Label,
    [string]   $Flags = '',
    [int]      $Reps = 3,
    [double]   $IdleForSeconds = 1.5,
    [double]   $QuietCores = 0.05,
    [double]   $QuietWsMB = 2.0,
    [double]   $BusyCores = 0.25,
    [double]   $TimeoutSeconds = 900,
    [int]      $IntervalMs = 100,
    [double]   $CooldownSeconds = 3,
    [string]   $Results,
    [string]   $Trace,
    [switch]   $KeepOpen,
    [switch]   $NoChildren,
    # The logs, as the trailing arguments. Not a named [string[]] parameter:
    # `powershell -File` binds only the first token of a space-separated list
    # to an array and spills the rest onto the next parameter, so a second log
    # path arrived as -IdleForSeconds. Remaining-arguments binding keeps every
    # quoted token, spaces and all.
    [Parameter(ValueFromRemainingArguments = $true)][string[]] $Files = @()
)

$ErrorActionPreference = 'Stop'

# Sublime keeps a second, visible top-level window titled just "Sublime Text"
# beside the editor window, and .NET's MainWindowHandle picks whichever comes
# first -- which is usually that one, so MainWindowTitle never shows the file.
# Enumerating the tree's visible titled windows fixes the title (the longest
# one is the editor's, and it names the file, which is the proof in the log
# that the right thing was opened) and makes "has a window" tree-wide.
if (-not ('BenchWin' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class BenchWin {
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr p);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
    const uint WM_CLOSE = 0x0010;
    const string DIALOG = "#32770";
    delegate bool EnumProc(IntPtr h, IntPtr p);

    static string ClassOf(IntPtr h) {
        var sb = new StringBuilder(256);
        GetClassNameW(h, sb, 256);
        return sb.ToString();
    }

    // Any modal message box belonging to the app, closed the moment it
    // appears. Sublime's --safe-mode banner is one of these: it needs an OK
    // click, which is exactly what an unattended benchmark cannot give, and
    // it also lands in front of the editor window. Returns how many it shut.
    public static int DismissDialogs(int[] pids) {
        var want = new HashSet<uint>();
        foreach (int id in pids) want.Add((uint) id);
        int shut = 0;
        EnumWindows((h, p) => {
            uint owner;
            GetWindowThreadProcessId(h, out owner);
            if (!want.Contains(owner)) return true;
            if (!IsWindowVisible(h)) return true;
            if (ClassOf(h) != DIALOG) return true;
            PostMessage(h, WM_CLOSE, IntPtr.Zero, IntPtr.Zero);
            shut++;
            return true;
        }, IntPtr.Zero);
        return shut;
    }
    public static List<string> VisibleTitles(int[] pids) {
        var want = new HashSet<uint>();
        foreach (int id in pids) want.Add((uint) id);
        var found = new List<string>();
        EnumWindows((h, p) => {
            uint owner;
            GetWindowThreadProcessId(h, out owner);
            if (!want.Contains(owner)) return true;
            if (!IsWindowVisible(h)) return true;
            // A dialog is not the app's window: counting it would start the
            // window clock on a message box and put its caption in the report.
            if (ClassOf(h) == DIALOG) return true;
            var sb = new StringBuilder(512);
            if (GetWindowTextW(h, sb, 512) > 0) found.Add(sb.ToString());
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
'@
}

function Get-TreeIds([int] $RootId) {
    $ids = New-Object System.Collections.Generic.List[int]
    $ids.Add($RootId)
    # -NoChildren is the lever for when a child process keeps working long
    # after the text is readable -- Sublime's plugin_host indexing, say. The
    # trace CSV is where you see that: a long, low-CPU tail before settling.
    if ($NoChildren) { return $ids }
    try {
        foreach ($k in Get-CimInstance Win32_Process -Filter "ParentProcessId=$RootId") {
            $ids.Add([int] $k.ProcessId)
        }
    } catch { }
    return $ids
}

function Stop-Tree([int] $RootId) {
    $ids = Get-TreeIds $RootId
    foreach ($id in $ids) {
        try {
            $p = Get-Process -Id $id
            if ($p.MainWindowHandle -ne [IntPtr]::Zero) { $null = $p.CloseMainWindow() }
        } catch { }
    }
    Start-Sleep -Milliseconds 700
    foreach ($id in $ids) {
        try { Stop-Process -Id $id -Force } catch { }
    }
}

function Measure-Open {
    param([int] $Rep)

    $samples = New-Object System.Collections.Generic.List[object]
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $quoted = @($Files | ForEach-Object { '"' + $_ + '"' })
    $argStr = ($quoted -join ' ')
    if ($Flags -ne '') { $argStr = $Flags + ' ' + $argStr }
    $proc = Start-Process -FilePath $Exe -ArgumentList $argStr -PassThru

    $rootId    = $proc.Id
    $ids       = Get-TreeIds $rootId
    $lastKids  = 0.0
    $prevCpu   = 0.0
    $prevWs    = 0.0
    $prevT     = 0.0
    $tWindow   = $null
    $quietFrom = $null
    $busySeen  = $false
    $peakWs    = 0.0
    $title     = ''
    $note      = ''
    $dialogs   = 0

    while ($true) {
        Start-Sleep -Milliseconds $IntervalMs
        $t = $sw.Elapsed.TotalSeconds

        try { $main = Get-Process -Id $rootId } catch { $main = $null }
        if ($main -eq $null) {
            # Sublime hands the files to an instance already running and the
            # process we launched exits at once: nothing left to measure.
            return @{ ok = $false; rep = $Rep; procId = $rootId
                      why = "the launched process exited after $([math]::Round($t,2))s without settling -- if that app was already running, it handed the files over; close it and retry" }
        }

        if ($t - $lastKids -ge 1.0) { $ids = Get-TreeIds $rootId; $lastKids = $t }

        $cpu = 0.0
        $ws  = 0.0
        foreach ($id in $ids) {
            try {
                $p = Get-Process -Id $id
                $cpu += $p.TotalProcessorTime.TotalSeconds
                $ws  += $p.WorkingSet64
            } catch { }
        }
        $wsMB = $ws / 1MB
        if ($wsMB -gt $peakWs) { $peakWs = $wsMB }

        $dt = $t - $prevT
        if ($dt -le 0) { $dt = $IntervalMs / 1000.0 }
        $cores = ($cpu - $prevCpu) / $dt
        $dWs   = [math]::Abs($wsMB - $prevWs)

        $shut = [BenchWin]::DismissDialogs([int[]] $ids)
        if ($shut -gt 0) {
            $dialogs += $shut
            $note = "dismissed $dialogs dialog(s)"
        }

        $titles = [BenchWin]::VisibleTitles([int[]] $ids)
        $hasWindow = ($titles.Count -gt 0)
        if ($hasWindow) {
            foreach ($one in $titles) {
                if ($one.Length -gt $title.Length) { $title = $one }
            }
            if ($tWindow -eq $null) { $tWindow = $t }
        }

        if ($Trace) {
            $samples.Add([pscustomobject] @{
                rep = $Rep; t = [math]::Round($t, 3); cores = [math]::Round($cores, 3)
                ws_mb = [math]::Round($wsMB, 1); window = [int] $hasWindow
            })
        }

        if ($cores -ge $BusyCores) { $busySeen = $true }

        $isQuiet = ($hasWindow -and $cores -lt $QuietCores -and $dWs -lt $QuietWsMB)
        if ($isQuiet) {
            # The work ended somewhere in the gap, so credit the app with the
            # earlier edge of it rather than the sample that noticed.
            if ($quietFrom -eq $null) { $quietFrom = $prevT }
        } else {
            $quietFrom = $null
        }

        $prevCpu = $cpu
        $prevWs  = $wsMB
        $prevT   = $t

        # An open small enough never to look busy still has to settle, so after
        # 5s stop insisting on a busy sample -- but say so in the result.
        if (-not $busySeen -and $t -gt 5.0 -and $quietFrom -ne $null) {
            $busySeen = $true
            if ($note -eq '') { $note = 'never looked busy' }
            else { $note = $note + '; never looked busy' }
        }

        if ($busySeen -and $quietFrom -ne $null -and ($t - $quietFrom) -ge $IdleForSeconds) {
            return @{ ok = $true; rep = $Rep; procId = $rootId
                      window = $tWindow; settled = $quietFrom
                      peakWs = $peakWs; cpu = $cpu; title = $title; note = $note
                      samples = $samples }
        }

        if ($t -gt $TimeoutSeconds) {
            return @{ ok = $false; rep = $Rep; procId = $rootId; samples = $samples
                      why = "no quiet $IdleForSeconds s in $TimeoutSeconds s (last sample: $([math]::Round($cores,2)) cores, $([math]::Round($wsMB,0)) MB, window=$hasWindow)" }
        }
    }
}

# ---------------------------------------------------------------------------

if (-not (Test-Path -LiteralPath $Exe)) { Write-Error "not found: $Exe"; exit 1 }

if ($Files.Count -eq 0) { Write-Error 'no log files given'; exit 1 }

$missing = @($Files | Where-Object { -not (Test-Path -LiteralPath $_) })
if ($missing.Count -gt 0) {
    Write-Error ("no such log file(s):`n  " + ($missing -join "`n  "))
    exit 1
}

$bytes = 0
foreach ($f in $Files) { $bytes += (Get-Item -LiteralPath $f).Length }

Write-Host ''
Write-Host ("{0}: {1}" -f $Label, $Exe)
if ($Flags -ne '') { Write-Host ("  flags      {0}" -f $Flags) }
Write-Host ("  opening    {0} file(s), {1:N0} MB total" -f $Files.Count, ($bytes / 1MB))
if ($Files.Count -le 4) { foreach ($f in $Files) { Write-Host ("               {0}" -f $f) } }
else { Write-Host ("               {0} ... {1}" -f $Files[0], $Files[-1]) }
Write-Host ("  settled    < {0} cores and < {1} MB of working-set movement for {2}s" -f `
            $QuietCores, $QuietWsMB, $IdleForSeconds)
Write-Host ''

$runs  = New-Object System.Collections.Generic.List[object]
# NOT $trace: PowerShell variable names are case-insensitive, so that name
# overwrites the -Trace parameter, which silently switched sample collection
# off inside Measure-Open and left the trace file unwritten.
$allSamples = New-Object System.Collections.Generic.List[object]

for ($rep = 1; $rep -le $Reps; $rep++) {
    $r = Measure-Open -Rep $rep
    if (-not $KeepOpen) { Stop-Tree $r.procId }
    if ($r.samples) { foreach ($s in $r.samples) { $allSamples.Add($s) } }

    if ($r.ok) {
        $runs.Add($r)
        $w = ''
        if ($r.window -ne $null) { $w = ("{0,6:N2}" -f $r.window) } else { $w = '     -' }
        Write-Host ("  run {0}   window {1} s   settled {2,7:N2} s   peak {3,6:N0} MB   cpu {4,6:N1} s {5}" -f `
                    $rep, $w, $r.settled, $r.peakWs, $r.cpu, $r.note)
    } else {
        Write-Host ("  run {0}   FAILED: {1}" -f $rep, $r.why)
    }
    if ($rep -lt $Reps) { Start-Sleep -Seconds $CooldownSeconds }
}

if ($runs.Count -eq 0) { Write-Host ''; Write-Error 'nothing measured'; exit 1 }

$sorted = @($runs | ForEach-Object { $_.settled } | Sort-Object)
$median = $sorted[[int] [math]::Floor($sorted.Count / 2)]
Write-Host ''
Write-Host ("  {0}: median settled {1:N2} s over {2} run(s), best {3:N2} s" -f `
            $Label, $median, $sorted.Count, $sorted[0])
if ($runs[0].title) { Write-Host ("  window title at the end: {0}" -f $runs[0].title) }

if ($Results) {
    if (-not (Test-Path -LiteralPath $Results)) {
        'when,app,rep,files,total_mb,window_s,settled_s,peak_ws_mb,cpu_s,note' |
            Out-File -LiteralPath $Results -Encoding utf8
    }
    foreach ($r in $runs) {
        $w = ''
        if ($r.window -ne $null) { $w = ([math]::Round($r.window, 2)) }
        ('{0},{1},{2},{3},{4},{5},{6},{7},{8},{9}' -f `
            (Get-Date -Format s), $Label, $r.rep, $Files.Count,
            [math]::Round($bytes / 1MB, 0), $w, [math]::Round($r.settled, 2),
            [math]::Round($r.peakWs, 0), [math]::Round($r.cpu, 1), $r.note) |
            Add-Content -LiteralPath $Results -Encoding utf8
    }
    Write-Host ("  appended to {0}" -f $Results)
}

if ($Trace) {
    $allSamples | Export-Csv -LiteralPath $Trace -NoTypeInformation -Encoding utf8
    Write-Host ("  {0} samples written to {1}" -f $allSamples.Count, $Trace)
}
Write-Host ''
exit 0

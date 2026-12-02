# Benchmark the Windows build of ORCA with the same input used by bench_orca.py,
# so Windows-native and WSL results are directly comparable.
#
# Run from the project root in PowerShell:
#     .\scripts\bench_orca_windows.ps1
#     .\scripts\bench_orca_windows.ps1 -Ranks 1,2,4 -Repeat 2
#
# Requirements: Windows ORCA build, and MS-MPI for -Ranks greater than 1.
# Before running: plug the laptop in, set the power mode to "Best performance",
# close other heavy applications, and shut WSL down (`wsl --shutdown`) so it is
# not holding memory or CPU.

param(
    [string]$Inp = "inputs\M010.inp",
    [int[]]$Ranks = @(1, 4),
    [string]$Orca = "E:\ORCA_6.1.1\orca.exe",
    [int]$MaxCore = 1500,
    [int]$Repeat = 1,
    [int]$TimeoutSeconds = 3600,
    [string]$OutCsv = "results\benchmark_windows.csv"
)

$ErrorActionPreference = "Stop"
$root = (Get-Location).Path
$inpPath = Join-Path $root $Inp
if (-not (Test-Path $inpPath)) { throw "input not found: $inpPath" }
if (-not (Test-Path $Orca)) { throw "ORCA not found: $Orca" }

$mid = [System.IO.Path]::GetFileNameWithoutExtension($inpPath)
$baseInp = Get-Content $inpPath -Raw

Write-Host "ORCA     : $Orca"
Write-Host "molecule : $mid"
Write-Host "matrix   : ranks $($Ranks -join ',') x $Repeat run(s)"

if ($Ranks | Where-Object { $_ -gt 1 }) {
    if (-not (Get-Command mpirun.exe -ErrorAction SilentlyContinue)) {
        Write-Warning "mpirun.exe not found: more than one rank will fail. Install MS-MPI."
    }
}

$rows = @()

foreach ($rank in $Ranks) {
    foreach ($run in 1..$Repeat) {
        $workdir = Join-Path $root ("runs_win\{0}_np{1}_r{2}" -f $mid, $rank, $run)
        New-Item -ItemType Directory -Force -Path $workdir | Out-Null

        $text = [regex]::Replace($baseInp, '(?mi)^(\s*nprocs\s+)\d+', "`${1}$rank")
        $text = [regex]::Replace($text, '(?mi)^(%maxcore\s+)\d+', "`${1}$MaxCore")
        $inpFile = Join-Path $workdir "$mid.inp"
        Set-Content -Path $inpFile -Value $text -Encoding ASCII

        Write-Host ("running {0} np={1} (run {2}/{3}) ..." -f $mid, $rank, $run, $Repeat) -NoNewline

        $outFile = Join-Path $workdir "$mid.out"
        $logFile = Join-Path $root ("runs_win\bench_win_{0}_np{1}_r{2}.log" -f $mid, $rank, $run)

        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        $proc = Start-Process -FilePath $Orca -ArgumentList "$mid.inp" -WorkingDirectory $workdir `
            -RedirectStandardOutput $logFile -NoNewWindow -PassThru
        $finished = $proc.WaitForExit($TimeoutSeconds * 1000)
        if (-not $finished) { try { $proc.Kill() } catch {} }
        $sw.Stop()
        $seconds = [math]::Round($sw.Elapsed.TotalSeconds, 2)

        $output = ""
        if (Test-Path $outFile) { $output = Get-Content $outFile -Raw } elseif (Test-Path $logFile) { $output = Get-Content $logFile -Raw }
        $status = if ($output -match "(?i)terminated normally") { "ok" } else { "failed" }

        $orcaSeconds = ""
        if ($output -match "(?i)TOTAL RUN TIME:\s*(\d+) days (\d+) hours (\d+) minutes (\d+) seconds (\d+) msec") {
            $orcaSeconds = [int]$matches[1] * 86400 + [int]$matches[2] * 3600 + [int]$matches[3] * 60 + [int]$matches[4] + [int]$matches[5] / 1000
        }

        Write-Host ("  {0}  wall={1}s  orca={2}s" -f $status, $seconds, $orcaSeconds)

        $rows += [pscustomobject]@{
            molecule_id  = $mid
            ranks        = $rank
            location     = "windows"
            run          = $run
            wall_seconds = $seconds
            orca_seconds = $orcaSeconds
            status       = $status
            workdir      = $workdir
        }
    }
}

New-Item -ItemType Directory -Force -Path (Split-Path $OutCsv -Parent) | Out-Null
$rows | Export-Csv -Path $OutCsv -NoTypeInformation -Encoding UTF8

Write-Host ""
$rows | Group-Object ranks | ForEach-Object {
    $times = $_.Group | ForEach-Object { $_.wall_seconds }
    $median = ($times | Sort-Object)[[int]([math]::Floor($times.Count / 2))]
    "{0,2} rank(s): median {1,7:N2} s" -f [int]$_.Name, $median
}
Write-Host ""
Write-Host "written -> $OutCsv"

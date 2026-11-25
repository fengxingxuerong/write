# 墨匠长跑守护：Windows 防休眠，流水线退出后按断点续传重启。
param(
    [Parameter(Mandatory = $true)][string]$OutputFile,
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [int]$TotalWords = 15000,
    [int]$MaxChapters = 5,
    [string]$Genre = "玄幻",
    [int]$IntervalSeconds = 60,
    [int]$RestartDelaySeconds = 60,
    [int]$MaxRestarts = 40,
    [string]$Python
)

$ErrorActionPreference = 'Stop'
$pythonLauncherArgs = @()
if (-not $Python) {
    $Python = "py"
    $pythonLauncherArgs = @("-3.12")
}
$OutputFile = [System.IO.Path]::GetFullPath($OutputFile)
$watchdogArgs = @(
    (Join-Path $PSScriptRoot "pipeline_watchdog.py"),
    "--output", $OutputFile,
    "--total-words", "$TotalWords",
    "--max-chapters", "$MaxChapters",
    "--genre", $Genre,
    "--poll-seconds", "$IntervalSeconds",
    "--restart-delay-seconds", "$RestartDelaySeconds",
    "--max-restarts", "$MaxRestarts"
)

& $Python @pythonLauncherArgs @watchdogArgs
exit $LASTEXITCODE

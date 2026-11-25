# InkSmith pipeline watchdog: keep Windows awake and resume until the book is exported.
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [int]$TotalWords = 100000,
    [int]$MaxChapters = 40,
    [string]$OutDir,
    [string]$OutputFile,
    [int]$PollSeconds = 30,
    [int]$RestartDelaySeconds = 60,
    [int]$MaxRestarts = 8,
    [string]$Python
)

$ErrorActionPreference = 'Stop'
$pythonLauncherArgs = @()
if (-not $Python) {
    $Python = "py"
    $pythonLauncherArgs = @("-3.12")
}
if (-not $OutDir) { $OutDir = Join-Path $Root "data\generated" }
if (-not $OutputFile) { $OutputFile = Join-Path $OutDir "novel_10w_pipeline.jsonl" }

$watchdogArgs = @(
    (Join-Path $PSScriptRoot "pipeline_watchdog.py"),
    "--output", $OutputFile,
    "--total-words", "$TotalWords",
    "--max-chapters", "$MaxChapters",
    "--genre", "玄幻",
    "--poll-seconds", "$PollSeconds",
    "--restart-delay-seconds", "$RestartDelaySeconds",
    "--max-restarts", "$MaxRestarts"
)

& $Python @pythonLauncherArgs @watchdogArgs
exit $LASTEXITCODE

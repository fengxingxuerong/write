param(
    [switch]$SkipBuild,
    [switch]$SkipTest,
    [switch]$SkipAnalyze,
    [switch]$SkipPython,
    [switch]$SkipWeb
)

$ErrorActionPreference = 'Continue'
$proj = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$logDir = Join-Path $proj 'verify-logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$script:allOk = $true
$script:results = New-Object System.Collections.Generic.List[string]
$script:buildOk = $false
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$env:PUB_HOSTED_URL = 'https://pub.dev'
$env:FLUTTER_STORAGE_BASE_URL = 'https://storage.googleapis.com'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

foreach ($name in [Environment]::GetEnvironmentVariables().Keys) {
    if ($name.StartsWith('NOVEL_KEY_') -or $name -eq 'DEEPSEEK_API_KEY') {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
}

function Write-Step($message) {
    Write-Host ''
    Write-Host ('=' * 64) -ForegroundColor Cyan
    Write-Host "  $message" -ForegroundColor Cyan
    Write-Host ('=' * 64) -ForegroundColor Cyan
}

function Write-Result($name, $ok, $detail = '') {
    $status = if ($ok) { 'PASS' } else { 'FAIL' }
    $color = if ($ok) { 'Green' } else { 'Red' }
    $line = "[$status] $name"
    if ($detail) { $line += " ($detail)" }
    Write-Host "  $line" -ForegroundColor $color
    $script:results.Add($line)
    if (-not $ok) { $script:allOk = $false }
}

function Invoke-Check($name, $file, $arguments, $logName) {
    $log = Join-Path $logDir "$logName-$stamp.log"
    Write-Step $name
    $output = & $file @arguments 2>&1
    $code = $LASTEXITCODE
    $output | Out-File -FilePath $log -Encoding utf8
    $output | ForEach-Object { Write-Host $_ }
    Write-Result $name ($code -eq 0) "exit=$code; log=$log"
    $script:lastCheckOk = ($code -eq 0)
}

function Resolve-Flutter {
    $command = Get-Command 'flutter.bat' -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    foreach ($candidate in @(
        'D:\flutter-sdk\bin\flutter.bat',
        'D:\flutter\bin\flutter.bat',
        'C:\flutter\bin\flutter.bat',
        (Join-Path $env:LOCALAPPDATA 'flutter\bin\flutter.bat')
    )) {
        if (Test-Path $candidate) { return $candidate }
    }
    throw '未找到 Flutter SDK；请安装 Flutter 3.44+ 或将其 bin 目录加入 PATH。'
}

function Resolve-Python {
    $launcher = Get-Command 'py' -ErrorAction SilentlyContinue
    if ($launcher) {
        & $launcher.Source -3.12 --version *> $null
        if ($LASTEXITCODE -eq 0) { return @($launcher.Source, '-3.12') }
    }
    $command = Get-Command 'python' -ErrorAction SilentlyContinue
    if ($command) { return @($command.Source) }
    throw '未找到 Python；请安装 Python 3.10+。'
}

function Resolve-Ruff($pythonPrefix) {
    & $pythonPrefix[0] @($pythonPrefix | Select-Object -Skip 1) -m ruff --version *> $null
    if ($LASTEXITCODE -eq 0) {
        return @($pythonPrefix[0]) + @($pythonPrefix | Select-Object -Skip 1) + @('-m', 'ruff')
    }
    $uvx = Get-Command 'uvx' -ErrorAction SilentlyContinue
    if ($uvx) {
        $env:UV_CACHE_DIR = Join-Path $logDir 'uv-cache'
        return @($uvx.Source, '--from', 'ruff==0.16.2', 'ruff')
    }
    throw '未找到 Ruff；请安装 ruff==0.16.2 或 uvx。'
}

function Resolve-Chrome {
    if ($env:CHROME_PATH) {
        if (-not (Test-Path $env:CHROME_PATH)) { throw "CHROME_PATH 指向不存在的文件：$env:CHROME_PATH" }
        return $env:CHROME_PATH
    }
    foreach ($candidate in @(
        'C:\Program Files\Google\Chrome\Application\chrome.exe',
        'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe'
    )) {
        if (Test-Path $candidate) { return $candidate }
    }
    throw '未找到 Chrome；请安装 Chrome 或设置 CHROME_PATH。'
}

$needsPython = -not ($SkipPython -and $SkipTest -and $SkipBuild)
$pythonPrefix = @()
if ($needsPython) { $pythonPrefix = Resolve-Python }
Push-Location $proj
try {
$needsFlutter = -not ($SkipAnalyze -and $SkipTest -and $SkipBuild)
$flutter = if ($needsFlutter) { Resolve-Flutter } else { '' }
$dart = ''
if ($flutter) {
    $flutterRoot = Split-Path -Parent (Split-Path -Parent $flutter)
    $dart = Join-Path $flutterRoot 'bin\cache\dart-sdk\bin\dart.exe'
    if (-not (Test-Path $dart)) { throw "Flutter SDK 缺少 Dart：$dart" }
}

if ($needsFlutter) {
    Invoke-Check 'Flutter dependency lockfile' $flutter @('pub', 'get', '--enforce-lockfile') 'flutter-pub-get'
}

if (-not $SkipPython) {
    Invoke-Check 'Python compileall' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('-m', 'compileall', '-q', 'scripts')) 'python-compileall'
    $ruff = Resolve-Ruff $pythonPrefix
    Invoke-Check 'Ruff runtime checks' $ruff[0] (@($ruff | Select-Object -Skip 1) + @('check', '--select=F', '--output-format=concise', 'scripts')) 'python-ruff'
    Invoke-Check 'Quality rules single source' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/rules_codegen.py', '--check')) 'python-rules'
    Invoke-Check 'Python unit tests' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('-m', 'unittest', 'discover', '-s', 'scripts', '-p', 'test_*.py', '-v')) 'python-unittest'
    foreach ($entry in @('generate_novel', 'novel_pipeline', 'fanqie_review', 'qa_semantic_check', 'md_projection')) {
        Invoke-Check "Python entry import: $entry" $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('-m', "scripts.$entry", '--help')) "python-entry-$entry"
    }
    Invoke-Check 'Python entry import: pipeline_watchdog' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/pipeline_watchdog.py', '--help')) 'python-entry-pipeline-watchdog'
    Invoke-Check 'Python entry import: provider_probe' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('tool/provider_probe.py', '--help')) 'python-entry-provider-probe'
    Invoke-Check 'Python entry import: build_windows' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/build_windows.py', '--help')) 'python-entry-build-windows'
    Invoke-Check 'Python entry import: smoke_windows_release' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/smoke_windows_release.py', '--help')) 'python-entry-smoke-windows-release'
}

if (-not $SkipAnalyze) {
    Invoke-Check 'Dart analyze (fatal infos)' $dart @('analyze', '--fatal-infos') 'dart-analyze'
}

if (-not $SkipTest) {
    Invoke-Check 'Flutter full test suite with coverage' $flutter @('test', '--coverage') 'flutter-test'
    $testsOk = $script:lastCheckOk
    Invoke-Check 'Dual-end parity' $flutter @('test', 'tool/verify_payoff_scene_parity_test.dart', 'tool/verify_payoff_drought_parity_test.dart') 'dual-end-parity'
    if ($testsOk) {
        Invoke-Check 'Coverage threshold and required files' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/verify_coverage.py', '--lcov', 'coverage/lcov.info', '--minimum', '80')) 'coverage-gate'
    } else {
        Write-Result 'Coverage threshold and required files' $false 'blocked by failed Flutter tests; stale LCOV not accepted'
    }
}

if (-not $SkipWeb) {
    $node = Get-Command 'node' -ErrorAction SilentlyContinue
    if (-not $node) { throw '未找到 Node.js；请安装 Node.js 22+。' }
    $chrome = Resolve-Chrome
    $oldChrome = $env:CHROME_PATH
    $env:CHROME_PATH = $chrome
    try {
        foreach ($suite in @('verify_web.cjs', 'verify_ai_failure.cjs', 'verify_web_ai.cjs', 'verify_relations.cjs')) {
            Invoke-Check "Browser regression: $suite" $node.Source @("scripts/$suite") ("web-" + [System.IO.Path]::GetFileNameWithoutExtension($suite))
        }
    } finally {
        $env:CHROME_PATH = $oldChrome
    }
}

if (-not $SkipBuild) {
    Invoke-Check 'Windows Release build' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/build_windows.py', '--flutter', $flutter)) 'windows-release-build'
    $script:buildOk = $script:lastCheckOk
    if ($script:buildOk) {
        Invoke-Check 'Windows Release startup and delivery smoke' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/smoke_windows_release.py', '--seconds', '6')) 'windows-startup-smoke'
        $startupOk = $script:lastCheckOk
        if ($startupOk) {
            Invoke-Check 'Portable Windows package' $pythonPrefix[0] (@($pythonPrefix | Select-Object -Skip 1) + @('scripts/package_windows.py', '--release', 'build/windows/x64/runner/Release', '--dist', 'dist', '--license', 'LICENSE')) 'windows-portable-package'
        } else {
            Write-Result 'Portable Windows package' $false 'blocked by failed Release startup smoke'
        }
    } else {
        Write-Result 'Windows Release startup smoke' $false 'blocked by failed Release build'
        Write-Result 'Portable Windows package' $false 'blocked by failed Release build'
    }
}
} finally {
    Pop-Location
}

$summary = Join-Path $logDir "summary-$stamp.txt"
$script:results | Out-File -FilePath $summary -Encoding utf8
Write-Step 'Verification summary'
$script:results | ForEach-Object { Write-Host "  $_" }
Write-Host "  Summary: $summary"
if ($script:allOk) {
    Write-Host '  All executed checks passed.' -ForegroundColor Green
    exit 0
}
Write-Host '  One or more checks failed.' -ForegroundColor Red
exit 1

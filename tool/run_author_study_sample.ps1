param(
    [string]$StudyId = "pilot30",
    [string]$RunId = "smoke01",
    [ValidateRange(1, 20)][int]$Repeat = 1,
    [ValidateSet("all", "intern-flash", "bailu")][string]$Profile = "all",
    [string]$PromptsFile = (Join-Path $PSScriptRoot "author_study_prompts.jsonl"),
    [string]$Python = "py",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$keyNames = @(
    "INKSMITH_INTERN_KEY_1",
    "INKSMITH_INTERN_KEY_2",
    "INKSMITH_BAILU_KEY_1",
    "INKSMITH_BAILU_KEY_2"
)
$temporaryNames = @()

try {
    if (-not (Test-Path -LiteralPath $PromptsFile)) {
        throw "Prompts file not found: $PromptsFile"
    }

    if (-not $DryRun) {
        foreach ($name in $keyNames) {
            if ([string]::IsNullOrEmpty([Environment]::GetEnvironmentVariable($name, "Process"))) {
                $secure = Read-Host "Enter $name" -AsSecureString
                $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
                try {
                    $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
                    [Environment]::SetEnvironmentVariable($name, $value, "Process")
                    $temporaryNames += $name
                }
                finally {
                    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
                }
            }
        }
    }

    $arguments = @(
        "-3.12",
        (Join-Path $PSScriptRoot "author_study_sample.py"),
        "--study-id", $StudyId,
        "--profile", $Profile,
        "--prompts-file", $PromptsFile,
        "--repeat", $Repeat.ToString(),
        "--run-id", $RunId
    )
    if (-not $DryRun) {
        $arguments += "--yes"
    }

    & $Python @arguments
    $exitCode = $LASTEXITCODE
}
finally {
    foreach ($name in $temporaryNames) {
        [Environment]::SetEnvironmentVariable($name, $null, "Process")
    }
}

exit $exitCode

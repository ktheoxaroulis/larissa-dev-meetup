# Shared by up.ps1 / down.ps1: run one of the bash scripts with Git Bash, with the
# "workshop" venv (python3 + pip + boto3) and GnuWin32 zip first on PATH.
param([Parameter(Mandatory = $true)][string]$Script)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent

$gitBash = Join-Path $env:ProgramFiles 'Git\bin\bash.exe'
if (-not (Test-Path $gitBash)) { Write-Host 'Git Bash not found: install Git for Windows.'; exit 1 }

$venv = Join-Path $root 'workshop\Scripts'
if (-not (Test-Path (Join-Path $venv 'python3.exe'))) {
    Write-Host "No 'workshop' venv with python3.exe. In this folder run:"
    Write-Host '  uv venv --python 3.13 --seed workshop'
    Write-Host '  uv pip install --python workshop\Scripts\python.exe -r functions\requirements.txt'
    Write-Host '  Copy-Item workshop\Scripts\python.exe workshop\Scripts\python3.exe'
    exit 1
}
$zipDir = Join-Path ${env:ProgramFiles(x86)} 'GnuWin32\bin'

# Fresh PATH from the registry, so tools installed after this window opened are found.
$env:Path = "$venv;$zipDir;" + [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
            [Environment]::GetEnvironmentVariable('Path', 'User')

# Git Bash rewrites arguments that start with "/" into Windows paths before they
# reach aws.exe ("/ai-barista/table-image-arn" -> "C:/Program Files/Git/ai-barista/...").
# The scripts pass AWS names like that and never rely on the rewrite, so turn it off.
$env:MSYS_NO_PATHCONV = '1'
$env:MSYS2_ARG_CONV_EXCL = '*'

& $gitBash (Join-Path $root $Script).Replace('\', '/') @args
exit $LASTEXITCODE

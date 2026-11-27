# AI Barista from Windows PowerShell: runs ./down.sh through Git Bash.
#
#   .\down.ps1          asks first
#   .\down.ps1 --yes    no questions
& (Join-Path $PSScriptRoot 'scripts\run-bash.ps1') 'down.sh' @args
exit $LASTEXITCODE

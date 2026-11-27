# AI Barista from Windows PowerShell: runs ./up.sh through Git Bash.
# (Plain "bash" in PowerShell is WSL, so we call Git Bash explicitly.)
#
#   .\up.ps1                same options as ./up.sh
#   .\up.ps1 --rebuild
#   .\up.ps1 --new-secret
#
# Needs: Git for Windows, AWS CLI, Terraform, jq, GnuWin32 Zip (winget), and the
# "workshop" venv in this folder (uv venv --python 3.13 --seed workshop).
& (Join-Path $PSScriptRoot 'scripts\run-bash.ps1') 'up.sh' @args
exit $LASTEXITCODE

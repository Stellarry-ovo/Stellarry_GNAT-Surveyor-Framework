param([switch]$SkipInstall)
& (Join-Path $PSScriptRoot 'build_tauri_protected.ps1') -SkipInstall:$SkipInstall
exit $LASTEXITCODE

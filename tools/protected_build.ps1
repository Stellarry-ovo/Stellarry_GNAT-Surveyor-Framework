param([switch]$SkipInstall)
$script = Join-Path $PSScriptRoot "build_tauri_protected.ps1"
if ($SkipInstall) {
    & $script -SkipInstall
} else {
    & $script
}
exit $LASTEXITCODE

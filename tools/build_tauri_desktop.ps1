param([switch]$DebugBuild)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$cargo = Join-Path $env:USERPROFILE '.cargo\bin\cargo.exe'
$projectBuildRoot = Join-Path $root '.build'
$temporaryRoot = Join-Path $projectBuildRoot 'tmp'
$env:TEMP = $temporaryRoot
$env:TMP = $temporaryRoot
$env:CARGO_HOME = Join-Path $projectBuildRoot 'cargo-home'
$env:CARGO_TARGET_DIR = Join-Path $projectBuildRoot 'cargo-target'
$installedRustupHome = Join-Path $env:USERPROFILE '.rustup'
$env:RUSTUP_HOME = if (Test-Path -LiteralPath (Join-Path $installedRustupHome 'toolchains')) {
    $installedRustupHome
} else {
    Join-Path $projectBuildRoot 'rustup'
}
New-Item -ItemType Directory -Force -Path $temporaryRoot,$env:CARGO_HOME,
    $env:CARGO_TARGET_DIR | Out-Null
if ($env:RUSTUP_HOME -eq (Join-Path $projectBuildRoot 'rustup')) {
    New-Item -ItemType Directory -Force -Path $env:RUSTUP_HOME | Out-Null
}
if (-not (Test-Path -LiteralPath $cargo)) { throw "Cargo 未找到：$cargo" }
$arguments = @('build', '--locked', '--manifest-path', (Join-Path $root 'desktop\Cargo.toml'))
if (-not $DebugBuild) { $arguments += '--release' }
& $cargo @arguments
if ($LASTEXITCODE -ne 0) { throw 'Tauri 桌面程序构建失败' }
$profile = if ($DebugBuild) { 'debug' } else { 'release' }
$target = $env:CARGO_TARGET_DIR
Copy-Item -LiteralPath (Join-Path $target "$profile\Stellarry_GNAT.exe") -Destination (Join-Path $root 'Stellarry_GNAT.exe') -Force
& (Join-Path $PSScriptRoot 'collect_desktop_licenses.ps1') -ProjectRoot $root

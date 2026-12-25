param([switch]$SkipInstall, [string]$OutputDirectory = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$projectBuildRoot = Join-Path $root '.build'
$output = if ($OutputDirectory) { [System.IO.Path]::GetFullPath($OutputDirectory) } else { Join-Path $root 'release' }
$rootPrefix = [System.IO.Path]::GetFullPath($root).TrimEnd('\') + '\'
if (-not $output.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw '构建输出目录必须位于项目文件夹内'
}
$buildRoot = Join-Path $projectBuildRoot 'protected'
$temporaryRoot = Join-Path $projectBuildRoot 'tmp'
$env:TEMP = $temporaryRoot
$env:TMP = $temporaryRoot
$env:PIP_CACHE_DIR = Join-Path $projectBuildRoot 'pip-cache'
$env:NUITKA_CACHE_DIR = Join-Path $projectBuildRoot 'nuitka-cache'
$env:CARGO_HOME = Join-Path $projectBuildRoot 'cargo-home'
$env:CARGO_TARGET_DIR = Join-Path $projectBuildRoot 'cargo-target'
$installedRustupHome = Join-Path $env:USERPROFILE '.rustup'
$env:RUSTUP_HOME = if (Test-Path -LiteralPath (Join-Path $installedRustupHome 'toolchains')) {
    $installedRustupHome
} else {
    Join-Path $projectBuildRoot 'rustup'
}
New-Item -ItemType Directory -Force -Path $projectBuildRoot,$temporaryRoot,$env:PIP_CACHE_DIR,
    $env:NUITKA_CACHE_DIR,$env:CARGO_HOME,$env:CARGO_TARGET_DIR | Out-Null
if ($env:RUSTUP_HOME -eq (Join-Path $projectBuildRoot 'rustup')) {
    New-Item -ItemType Directory -Force -Path $env:RUSTUP_HOME | Out-Null
}
$environment = Join-Path $buildRoot 'environment'
$runRoot = Join-Path $buildRoot ('runs\' + [Guid]::NewGuid().ToString('N'))
$stage = Join-Path $runRoot 'tauri-stage'
$smoke = Join-Path $runRoot 'smoke'
$compiled = Join-Path $runRoot 'tauri-compiled'
$python = Join-Path $environment 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath (Join-Path $root 'Stellarry_GNAT.exe'))) {
    & (Join-Path $PSScriptRoot 'build_tauri_desktop.ps1')
}
& py -3.12 (Join-Path $PSScriptRoot 'verify_public_tree.py')
if ($LASTEXITCODE -ne 0) { throw 'Public tree verification failed' }
if (-not (Test-Path -LiteralPath $python)) { py -3.12 -m venv $environment }
& $python -c 'import nuitka, ordered_set, zstandard, cryptography, python_minifier, lz4.block, capstone, pefile'
if ($LASTEXITCODE -ne 0) {
    if ($SkipInstall) { throw 'Protected build dependencies are incomplete' }
    & $python -m pip install nuitka ordered-set zstandard cryptography python-minifier lz4 capstone pefile
    if ($LASTEXITCODE -ne 0) { throw 'Protected build dependencies are incomplete' }
}
New-Item -ItemType Directory -Force -Path $compiled,$output | Out-Null
& $python (Join-Path $PSScriptRoot 'advanced_protection.py') $root $stage
if ($LASTEXITCODE -ne 0) { throw 'Protected resource preparation failed' }
Copy-Item -LiteralPath $stage -Destination $smoke -Recurse
Push-Location $smoke
try {
    & $python -c 'from Stellarry_GNAT._runtime.protection_runtime import prepare_payload; prepare_payload(); from Stellarry_GNAT.web.tauri_service import serve_desktop_service; from Stellarry_GNAT.web.server_core import State'
    if ($LASTEXITCODE -ne 0) { throw 'Protected service import check failed' }
} finally { Pop-Location }
# MSVC link.exe reads response files using the active Windows code page.
# Nuitka's bundled SCons defaults those files to UTF-8, which breaks links
# whenever the project path contains Chinese characters.
$sconsLibraries = Join-Path $environment 'Lib\site-packages\nuitka\build\inline_copy\lib'
foreach ($sconsLibrary in Get-ChildItem -LiteralPath $sconsLibraries -Directory -Filter 'scons-*') {
    $platformInit = Join-Path $sconsLibrary.FullName 'SCons\Platform\__init__.py'
    if (-not (Test-Path -LiteralPath $platformInit)) { continue }
    $platformSource = [System.IO.File]::ReadAllText($platformInit)
    $patchedSource = $platformSource.Replace(
        'TEMPFILE_DEFAULT_ENCODING = "utf-8"',
        'TEMPFILE_DEFAULT_ENCODING = "mbcs"'
    ).Replace(
        'bytearray(join_char.join(args) + "\n", ''utf-8'')',
        'bytearray(join_char.join(args) + "\n", ''mbcs'')'
    )
    if ($patchedSource -ne $platformSource) {
        [System.IO.File]::WriteAllText(
            $platformInit,
            $patchedSource,
            (New-Object System.Text.UTF8Encoding($false))
        )
    }
}
# Smoke extraction is isolated; the compilation stage retains only the vault.
$capstoneDll = Join-Path $environment 'Lib\site-packages\capstone\lib\capstone.dll'
if (-not (Test-Path -LiteralPath $capstoneDll)) {
    throw 'Protected build dependency is incomplete: capstone.dll'
}
$arguments = @('-m','nuitka','--mode=onefile','--lto=yes','--python-flag=no_docstrings',
    '--python-flag=no_asserts','--assume-yes-for-downloads','--windows-console-mode=disable',
    '--nofollow-import-to=PySide6','--nofollow-import-to=pytest',
    "--windows-icon-from-ico=$(Join-Path $stage 'build_icon.ico')",
    "--include-data-files=$(Join-Path $stage 'protected_payload.bin')=protected_payload.bin",
    "--include-data-files=$capstoneDll=capstone/lib/capstone.dll",
    "--output-dir=$compiled",'--output-filename=Stellarry_GNAT.runtime.exe',
    (Join-Path $stage 'runtime_entry.py'))
& $python @arguments
if ($LASTEXITCODE -ne 0) { throw 'Protected service compilation failed' }
$savedEmbeddedService = $env:STELLARRY_EMBED_SERVICE
try {
    $env:STELLARRY_EMBED_SERVICE = Join-Path $compiled 'Stellarry_GNAT.runtime.exe'
    & (Join-Path $PSScriptRoot 'build_tauri_desktop.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'Single EXE desktop compilation failed' }
} finally { $env:STELLARRY_EMBED_SERVICE = $savedEmbeddedService }
$publicExe = Join-Path $output 'Stellarry_GNAT.exe'
Copy-Item -LiteralPath (Join-Path $root 'Stellarry_GNAT.exe') -Destination $publicExe -Force
$framework = Join-Path $output 'framework\game_runtime'
$frameworkFilters = Join-Path $framework 'filters'
$frameworkScoring = Join-Path $framework 'scoring'
New-Item -ItemType Directory -Force -Path $frameworkFilters,$frameworkScoring | Out-Null
Get-ChildItem -LiteralPath (Join-Path $root 'framework\game_runtime\filters') -File |
    Copy-Item -Destination $frameworkFilters -Force
Copy-Item -LiteralPath (Join-Path $root 'framework\game_runtime\scoring\V2.0.json') -Destination $frameworkScoring -Force
$releaseDocuments = @('README.md','详细使用说明.txt','评分版本与筛选器模板制作教程.txt','JSON评分版本与筛选器制作教程.txt','类地乐土评分标准2.0 (@狐狸与九月心).png','更新通知Q群341814940.txt','LICENSE','USE_NOICE.md')
$outputDocs = New-Item -ItemType Directory -Force -Path (Join-Path $output 'docs')
foreach ($guide in $releaseDocuments) {
    Copy-Item -LiteralPath (Join-Path (Join-Path $root 'docs') $guide) -Destination $outputDocs.FullName -Force
}
$archive = Join-Path $output 'Stellarry_GNAT星球勘测器v8.4.2-Framework.zip'
$packageRoot = Join-Path $compiled 'package-layout'
New-Item -ItemType Directory -Force -Path $packageRoot | Out-Null
Copy-Item -LiteralPath $publicExe -Destination (Join-Path $packageRoot 'Stellarry_GNAT.exe') -Force
$packageDocs = New-Item -ItemType Directory -Force -Path (Join-Path $packageRoot 'docs')
foreach ($guide in $releaseDocuments) {
    Copy-Item -LiteralPath (Join-Path $outputDocs.FullName $guide) -Destination $packageDocs.FullName -Force
}
$packageFramework = Join-Path $packageRoot 'framework\game_runtime'
$packageFilters = Join-Path $packageFramework 'filters'
$packageScoring = Join-Path $packageFramework 'scoring'
New-Item -ItemType Directory -Force -Path $packageFilters,$packageScoring | Out-Null
Get-ChildItem -LiteralPath $frameworkFilters -File |
    Copy-Item -Destination $packageFilters -Force
Copy-Item -LiteralPath (Join-Path $frameworkScoring 'V2.0.json') -Destination $packageScoring -Force
Compress-Archive -Path (Join-Path $packageRoot '*') -DestinationPath $archive -Force
Get-FileHash -Algorithm SHA256 -LiteralPath $publicExe,$archive
# Keep reusable tool/dependency caches, but remove this run's temporary stages
# after the protected package has been produced successfully.
Remove-Item -LiteralPath $runRoot -Recurse -Force

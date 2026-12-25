param([switch]$SkipInstall, [string]$OutputDirectory = '')
$ErrorActionPreference = 'Stop'
$root = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$projectBuildRoot = Join-Path $root '.build'
$plainRoot = Join-Path $projectBuildRoot 'plain'
$output = if ($OutputDirectory) {
    [System.IO.Path]::GetFullPath($OutputDirectory)
} else {
    Join-Path $root 'release'
}
$rootPrefix = $root.TrimEnd('\') + '\'
if (-not $output.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw '构建输出目录必须位于项目文件夹内'
}

$temporaryRoot = Join-Path $plainRoot 'tmp'
$env:TEMP = $temporaryRoot
$env:TMP = $temporaryRoot
$env:PIP_CACHE_DIR = Join-Path $projectBuildRoot 'pip-cache'
$env:NUITKA_CACHE_DIR = Join-Path $plainRoot 'nuitka-cache'
$env:PYTHONPYCACHEPREFIX = Join-Path $plainRoot 'pycache'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:CARGO_HOME = Join-Path $projectBuildRoot 'cargo-home'
$env:CARGO_TARGET_DIR = Join-Path $projectBuildRoot 'cargo-target'
$installedRustupHome = Join-Path $env:USERPROFILE '.rustup'
$env:RUSTUP_HOME = if (Test-Path -LiteralPath (Join-Path $installedRustupHome 'toolchains')) {
    $installedRustupHome
} else {
    Join-Path $projectBuildRoot 'rustup'
}
New-Item -ItemType Directory -Force -Path $plainRoot,$temporaryRoot,$env:PIP_CACHE_DIR,
    $env:NUITKA_CACHE_DIR,$env:PYTHONPYCACHEPREFIX,$env:CARGO_HOME,$env:CARGO_TARGET_DIR | Out-Null

$runRoot = Join-Path $plainRoot ('runs\' + [Guid]::NewGuid().ToString('N'))
$stage = Join-Path $runRoot 'source'
$compiled = Join-Path $runRoot 'compiled'
$environment = Join-Path $plainRoot 'environment'
$python = Join-Path $environment 'Scripts\python.exe'
New-Item -ItemType Directory -Force -Path $stage,$compiled | Out-Null

function Copy-CleanTree([string]$Source, [string]$Destination) {
    if (-not (Test-Path -LiteralPath $Source)) { return }
    $base = [System.IO.Path]::GetFullPath($Source)
    foreach ($file in Get-ChildItem -LiteralPath $base -Recurse -File) {
        $relative = $file.FullName.Substring($base.Length).TrimStart([char[]]@(92, 47))
        $segments = $relative -split '[\\/]'
        if ($segments -contains '__pycache__' -or $file.Extension -in '.pyc', '.pyo') { continue }
        $target = Join-Path $Destination $relative
        $parent = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
    }
}

& py -3.12 (Join-Path $PSScriptRoot 'verify_public_tree.py')
if ($LASTEXITCODE -ne 0) { throw 'Public tree verification failed' }
if (-not (Test-Path -LiteralPath $python)) {
    & py -3.12 -m venv $environment
    if ($LASTEXITCODE -ne 0) { throw 'Plain build environment creation failed' }
}
& $python -c 'import nuitka, ordered_set, zstandard, pefile, capstone, lz4.block'
if ($LASTEXITCODE -ne 0) {
    if ($SkipInstall) { throw 'Plain build dependencies are incomplete' }
    & $python -m pip install --disable-pip-version-check nuitka ordered-set zstandard pefile capstone lz4
    if ($LASTEXITCODE -ne 0) { throw 'Plain build dependencies could not be installed' }
}

# Stage readable source and only the resources used by the running surveyor.
Copy-CleanTree (Join-Path $root 'Stellarry_GNAT') (Join-Path $stage 'Stellarry_GNAT')
foreach ($directory in @('web', 'data', 'assets')) {
    Copy-CleanTree (Join-Path $root $directory) (Join-Path $stage $directory)
}
$framework = Join-Path $stage 'framework'
$scoring = Join-Path $framework 'scoring'
New-Item -ItemType Directory -Force -Path $scoring | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'framework\scoring\V2.0.json') -Destination $scoring -Force
Copy-CleanTree (Join-Path $root 'framework\filters') (Join-Path $framework 'filters')
$nativeFiles = @(
    'surveyor_runtime.dll', 'surveyor_host.exe', 'surveyor_occupancy.dll',
    'v645\surveyor_runtime.dll', 'v645\surveyor_host.exe',
    'v179292\surveyor_runtime.dll', 'v179292\surveyor_host.exe',
    'v179292\nms170671_planet_positions.enable', 'v179292\nms170671_restore_reload.enable',
    'adaptive_v7x_36c0\entry_resolution.txt', 'adaptive_v7x_36c0\surveyor_runtime.dll',
    'adaptive_v7x_36c0\surveyor_host.exe',
    'adaptive_v7x_36c0\nms170671_planet_positions.enable',
    'adaptive_v7x_36c0\nms170671_restore_reload.enable'
)
foreach ($relative in $nativeFiles) {
    $source = Join-Path (Join-Path $root 'native_runtime') $relative
    $destination = Join-Path (Join-Path $stage 'native_runtime') $relative
    $parent = Split-Path -Parent $destination
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    Copy-Item -LiteralPath $source -Destination $destination -Force
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'plain_runtime_entry.py') -Destination (Join-Path $stage 'runtime_entry.py') -Force
$icon = Join-Path $stage 'build_icon.ico'
Copy-Item -LiteralPath (Join-Path $root 'assets\Stellarry_GNAT.ico') -Destination $icon -Force

# The following mirrors the proven Nuitka invocation but omits every protection step.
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
        [System.IO.File]::WriteAllText($platformInit, $patchedSource, (New-Object System.Text.UTF8Encoding($false)))
    }
}
$capstoneDll = Join-Path $environment 'Lib\site-packages\capstone\lib\capstone.dll'
if (-not (Test-Path -LiteralPath $capstoneDll)) { throw 'Missing capstone/lib/capstone.dll' }
$binaryDataArguments = @(
    "--include-data-files=$(Join-Path $stage 'data\hashed_technology.bin')=data/hashed_technology.bin"
)
foreach ($relative in $nativeFiles) {
    if ($relative -notmatch '\.(dll|exe)$') { continue }
    $binarySource = Join-Path (Join-Path $stage 'native_runtime') $relative
    $binaryTarget = 'native_runtime/' + ($relative -replace '\\', '/')
    $binaryDataArguments += "--include-data-files=$binarySource=$binaryTarget"
}
$arguments = @(
    '-m', 'nuitka', '--mode=onefile', '--lto=yes', '--assume-yes-for-downloads',
    '--windows-console-mode=disable',
    '--nofollow-import-to=PySide6', '--nofollow-import-to=pytest', '--nofollow-import-to=cryptography',
    "--windows-icon-from-ico=$icon",
    "--include-data-dir=$(Join-Path $stage 'web')=web",
    "--include-data-dir=$(Join-Path $stage 'data')=data",
    "--include-data-dir=$(Join-Path $stage 'assets')=assets",
    "--include-data-dir=$(Join-Path $stage 'framework')=framework",
    "--include-data-dir=$(Join-Path $stage 'native_runtime')=native_runtime",
    "--include-data-files=$capstoneDll=capstone/lib/capstone.dll",
    "--output-dir=$compiled", '--output-filename=Stellarry_GNAT.runtime.exe'
) + $binaryDataArguments + @((Join-Path $stage 'runtime_entry.py'))
& $python @arguments
if ($LASTEXITCODE -ne 0) { throw 'Plain service compilation failed' }
$serviceExe = Join-Path $compiled 'Stellarry_GNAT.runtime.exe'
if (-not (Test-Path -LiteralPath $serviceExe)) { throw 'Plain service executable missing' }

$savedEmbeddedService = $env:STELLARRY_EMBED_SERVICE
try {
    $env:STELLARRY_EMBED_SERVICE = $serviceExe
    & (Join-Path $PSScriptRoot 'build_tauri_desktop.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'Readable single-EXE desktop compilation failed' }
} finally {
    $env:STELLARRY_EMBED_SERVICE = $savedEmbeddedService
}

New-Item -ItemType Directory -Force -Path $output | Out-Null
$publicExe = Join-Path $output 'Stellarry_GNAT.exe'
Copy-Item -LiteralPath (Join-Path $root 'Stellarry_GNAT.exe') -Destination $publicExe -Force
$releaseDocuments = @(
    'README.md', '详细使用说明.txt', '评分版本与筛选器模板制作教程.txt',
    'JSON评分版本与筛选器制作教程.txt', '类地乐土评分标准2.0 (@狐狸与九月心).png',
    '更新通知Q群341814940.txt', 'LICENSE', 'USE_NOICE.md'
)
$packageRoot = Join-Path $compiled 'package-layout'
New-Item -ItemType Directory -Force -Path $packageRoot | Out-Null
Copy-Item -LiteralPath $publicExe -Destination (Join-Path $packageRoot 'Stellarry_GNAT.exe') -Force
foreach ($guide in $releaseDocuments) {
    Copy-Item -LiteralPath (Join-Path (Join-Path $root 'docs') $guide) -Destination (Join-Path $output $guide) -Force
    Copy-Item -LiteralPath (Join-Path (Join-Path $root 'docs') $guide) -Destination (Join-Path $packageRoot $guide) -Force
}
$packageFramework = Join-Path $packageRoot 'framework\game_runtime'
$packageFilters = Join-Path $packageFramework 'filters'
$packageScoring = Join-Path $packageFramework 'scoring'
New-Item -ItemType Directory -Force -Path $packageFilters,$packageScoring | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'framework\filters\通用_无筛选条件.txt') -Destination $packageFilters -Force
Copy-Item -LiteralPath (Join-Path $root 'framework\scoring\V2.0.json') -Destination $packageScoring -Force
$releaseFramework = Join-Path $output 'framework\game_runtime'
$releaseFilters = Join-Path $releaseFramework 'filters'
$releaseScoring = Join-Path $releaseFramework 'scoring'
New-Item -ItemType Directory -Force -Path $releaseFilters,$releaseScoring | Out-Null
Copy-Item -LiteralPath (Join-Path $packageFilters '通用_无筛选条件.txt') -Destination $releaseFilters -Force
Copy-Item -LiteralPath (Join-Path $packageScoring 'V2.0.json') -Destination $releaseScoring -Force
$archive = Join-Path $output 'Stellarry_GNAT星球勘测器v8.4.2-Framework.zip'
Compress-Archive -Path (Join-Path $packageRoot '*') -DestinationPath $archive -Force
$englishArchive = $archive.Replace('-Framework.zip', '-Framework_en.zip')
New-Item -ItemType File -Path (Join-Path $packageRoot 'framework\default.en') | Out-Null
Compress-Archive -Path (Join-Path $packageRoot '*') -DestinationPath $englishArchive -Force
Get-FileHash -Algorithm SHA256 -LiteralPath $publicExe,$archive,$englishArchive

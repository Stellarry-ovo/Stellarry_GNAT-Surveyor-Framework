param(
    [ValidateSet("Debug", "Release")]
    [string]$Configuration = "Release",
    [string]$OutputDirectory = "",
    [switch]$EnableRuntimeMutation,
    [switch]$Nms700,
    [switch]$Nms701,
    [switch]$NmsCurrent,
    [switch]$Adaptive,
    [switch]$DescriptorBatchDiagnostic,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$selectedVersions = @($Nms700, $Nms701, $NmsCurrent) | Where-Object { $_ }
if ($selectedVersions.Count -gt 1) {
    throw "Nms700, Nms701 and NmsCurrent are mutually exclusive"
}

$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$sourceRoot = Join-Path $PSScriptRoot "game_runtime"
$outputRoot = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $projectRoot ".build\native\game_runtime"
} else {
    [System.IO.Path]::GetFullPath($OutputDirectory)
}
$vsDevCmdCandidates = @(
    "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\Common7\Tools\VsDevCmd.bat",
    "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\Tools\VsDevCmd.bat"
)
$vsDevCmd = $vsDevCmdCandidates |
    Where-Object { Test-Path -LiteralPath $_ } |
    Select-Object -First 1

if ([string]::IsNullOrWhiteSpace($vsDevCmd)) {
    throw "Visual Studio developer command file not found"
}
if (-not (Test-Path -LiteralPath $sourceRoot)) {
    throw "Game runtime source directory not found: $sourceRoot"
}
if ($Clean -and (Test-Path -LiteralPath $outputRoot)) {
    Remove-Item -LiteralPath $outputRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $outputRoot -Force | Out-Null

$dll = Join-Path $outputRoot "surveyor_runtime.dll"
$implib = Join-Path $outputRoot "surveyor_runtime.lib"
$pdb = Join-Path $outputRoot "surveyor_runtime.pdb"
$runtimeHost = Join-Path $outputRoot "surveyor_host.exe"
$compilePdb = Join-Path $outputRoot "surveyor_runtime.compile.pdb"
$hostCompilePdb = Join-Path $outputRoot "surveyor_host.compile.pdb"
$optimization = if ($Configuration -eq "Debug") { "/Od /Zi" } else { "/O2 /Zi" }
$mutationDefine = if ($EnableRuntimeMutation) { "/DNMS170671_ENABLE_RUNTIME_MUTATION=1" } else { "/DNMS170671_ENABLE_RUNTIME_MUTATION=0" }
$adaptiveDefine = if ($Adaptive) { "/DSTELLARRY_GNAT_ADAPTIVE=1" } else { "/DSTELLARRY_GNAT_ADAPTIVE=0" }
$descriptorBatchDefine = if ($DescriptorBatchDiagnostic) { "/DSTELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC=1" } else { "/DSTELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC=0" }
$versionDefine = if ($NmsCurrent) {
    "/DSTELLARRY_GNAT_NMS_CURRENT=1 /DSTELLARRY_GNAT_NMS701=0 /DSTELLARRY_GNAT_NMS700=1"
} elseif ($Nms701) {
    "/DSTELLARRY_GNAT_NMS_CURRENT=0 /DSTELLARRY_GNAT_NMS701=1 /DSTELLARRY_GNAT_NMS700=1"
} elseif ($Nms700) {
    "/DSTELLARRY_GNAT_NMS_CURRENT=0 /DSTELLARRY_GNAT_NMS701=0 /DSTELLARRY_GNAT_NMS700=1"
} else {
    "/DSTELLARRY_GNAT_NMS_CURRENT=0 /DSTELLARRY_GNAT_NMS701=0 /DSTELLARRY_GNAT_NMS700=0"
}
$compileCommand = @(
    "cl.exe /nologo /FS /Fd:`"$compilePdb`" /std:c++17 /EHsc /W4 /WX /LD /MT /DWIN32_LEAN_AND_MEAN /DUNICODE /D_UNICODE $mutationDefine $adaptiveDefine $descriptorBatchDefine $versionDefine $optimization",
    "`"$sourceRoot\dllmain.cpp`" `"$sourceRoot\bridge.cpp`" `"$sourceRoot\signature_scan.cpp`"",
    "/Fe:`"$dll`" /link /DEBUG /OUT:`"$dll`" /IMPLIB:`"$implib`" /PDB:`"$pdb`" /SUBSYSTEM:WINDOWS",
    "&& cl.exe /nologo /FS /Fd:`"$hostCompilePdb`" /std:c++17 /EHsc /W4 /WX /MT /DWIN32_LEAN_AND_MEAN /DUNICODE /D_UNICODE $optimization",
    "`"$sourceRoot\loader.cpp`" /Fe:`"$runtimeHost`" /link /DEBUG /OUT:`"$runtimeHost`" /SUBSYSTEM:CONSOLE"
) -join " "
$command = "call `"$vsDevCmd`" -arch=x64 && $compileCommand"

Write-Host "Building $dll"
$buildExitCode = 0
Push-Location -LiteralPath $outputRoot
try {
    & cmd.exe /d /c $command
    $buildExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($buildExitCode -ne 0) {
    throw "cl.exe failed with exit code $buildExitCode"
}
Write-Host "Built $dll"
Write-Host "Built $runtimeHost"

param([ValidateSet("Debug", "Release")][string]$Configuration = "Release")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$source = Join-Path $PSScriptRoot "occupancy.cpp"
$buildDirectory = Join-Path $root ".build\native"
$output = Join-Path $buildDirectory "surveyor_occupancy.dll"
$runtimeOutput = Join-Path $root "native_runtime\surveyor_occupancy.dll"
New-Item -ItemType Directory -Path $buildDirectory -Force | Out-Null
$vsCandidates = @(
    "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\Common7\Tools\VsDevCmd.bat",
    "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\Tools\VsDevCmd.bat"
)
$vs = $vsCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $vs) { throw "Visual Studio Build Tools not found" }
$optimization = if ($Configuration -eq "Debug") { "/Od /Zi" } else { "/O2" }
$command = "call `"$vs`" -arch=x64 && cl.exe /nologo /std:c++17 /EHsc /W4 /WX /LD /MT /fp:strict $optimization `"$source`" /Fe:`"$output`" /link /OUT:`"$output`""
& cmd.exe /d /c $command
if ($LASTEXITCODE -ne 0) { throw "Native coordinate component build failed" }
Copy-Item -LiteralPath $output -Destination $runtimeOutput -Force
Write-Host "Built $runtimeOutput"

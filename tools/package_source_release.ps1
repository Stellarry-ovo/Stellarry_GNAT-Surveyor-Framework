param([string]$OutputDirectory = '')

$ErrorActionPreference = "Stop"
$root = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$release = if ($OutputDirectory) { [System.IO.Path]::GetFullPath($OutputDirectory) } else { Join-Path $root "release" }
$archive = Join-Path $release "Stellarry_GNAT星球勘测器v8.4.2-Framework_Source.zip"
$excludedRoots = @(
    ".git", ".build", ".analysis", ".pytest_cache", "__pycache__", "release",
    "outputs", "research", "user_data"
)
$excludedSuffixes = @(
    ".pyc", ".pyo", ".obj", ".pdb", ".ilk", ".lib", ".exp", ".log",
    ".tmp", ".bak", ".orig", ".rej", ".swp"
)
$excludedNames = @(
    "AGENTS.md", "CLAUDE.md", "GEMINI.md", "COPILOT.md", "INSTRUCTIONS.md",
    "SKILL.md", ".cursorrules", ".clinerules", ".windsurfrules",
    ".aider.conf.yml", ".aiderignore", "Thumbs.db", "Desktop.ini", ".DS_Store"
)
$excludedDirectories = @(
    ".codex", ".claude", ".cursor", ".gemini", ".vscode", ".idea", ".vs",
    ".aider", ".windsurf", ".continue", "prompts", "prompt", "handoff",
    ".handoff", "提示词"
)
$runtimePackages = @("v645", "v179292", "adaptive_v7x_36c0")
$runtimePackageFiles = @(
    "surveyor_runtime.dll", "surveyor_host.exe",
    "entry_resolution.txt",
    "nms170671_planet_positions.enable", "nms170671_restore_reload.enable"
)
$runtimeRootFiles = @("surveyor_runtime.dll", "surveyor_host.exe", "surveyor_occupancy.dll")

New-Item -ItemType Directory -Path $release -Force | Out-Null
if (Test-Path -LiteralPath $archive) {
    Remove-Item -LiteralPath $archive -Force
}

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open(
    $archive,
    [System.IO.Compression.ZipArchiveMode]::Create
)
try {
    $files = Get-ChildItem -LiteralPath $root -Recurse -File
    foreach ($file in $files) {
        $relative = $file.FullName.Substring($root.Length).TrimStart([char[]]@(92, 47))
        $segments = $relative -split '[\\/]'
        $relativePosix = $relative -replace '\\', '/'
        if ($relative -eq 'Stellarry_GNAT.exe') { continue }
        if ($excludedNames -contains $file.Name) { continue }
        if ($segments | Where-Object { $excludedDirectories -contains $_ }) { continue }
        if ($file.Name -match '^_tmp|\.(bak|tmp|orig|rej|swp)$') { continue }
        if ($relativePosix -match '^docs/当前版本.*审计.*\.md$') { continue }
        if ($segments.Count -gt 0 -and $excludedRoots -contains $segments[0]) {
            continue
        }
        if ($segments -contains "__pycache__") {
            continue
        }
        if ($segments[0] -eq 'desktop' -and $segments -contains 'target') { continue }
        if ($excludedSuffixes -contains $file.Extension.ToLowerInvariant()) {
            continue
        }
        if ($segments.Count -ge 2 -and $segments[0] -eq "native_runtime") {
            if ($segments[1] -eq "source") {
                # The source tree is required so the archive remains buildable.
            } elseif ($segments.Count -eq 2) {
                if ($runtimeRootFiles -notcontains $file.Name) { continue }
            } elseif ($runtimePackages -contains $segments[1]) {
                if ($runtimePackageFiles -notcontains $file.Name) { continue }
            } else {
                continue
            }
        }
        if ($segments[0] -eq "framework") {
            if ($segments[1] -notin @("scoring", "filters", "examples")) { continue }
            if ($segments[1] -eq "scoring" -and $file.Name -ne "V2.0.json") { continue }
        }
        if ($file.Name -like "类地乐土评分标准1.6.7*") {
            continue
        }
        if ($file.Name -like "nms170268_*") {
            continue
        }
        if ($file.Name -match '^surveyor_runtime_\d+_\d+\.dll$') {
            continue
        }
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $zip,
            $file.FullName,
            ($relative -replace '\\', '/'),
            [System.IO.Compression.CompressionLevel]::Optimal
        ) | Out-Null
    }
} finally {
    $zip.Dispose()
}

$hash = Get-FileHash -LiteralPath $archive -Algorithm SHA256
Write-Host "Source release: $archive"
Write-Host "SHA256: $($hash.Hash)"

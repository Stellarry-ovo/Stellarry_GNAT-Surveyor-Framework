param([string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')))
$ErrorActionPreference = 'Stop'
$destination = Join-Path $ProjectRoot 'assets\desktop-licenses'
New-Item -ItemType Directory -Path $destination -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $ProjectRoot 'desktop\Cargo.lock') -Destination (Join-Path $destination 'Cargo.lock') -Force
$lock = Get-Content -LiteralPath (Join-Path $ProjectRoot 'desktop\Cargo.lock') -Raw
$packages = [regex]::Matches($lock, '(?m)^name = "([^"]+)"\r?\nversion = "([^"]+)"')
$registry = if ($env:CARGO_HOME) {
    Join-Path $env:CARGO_HOME 'registry\src'
} else {
    Join-Path (Join-Path $ProjectRoot '.build\cargo-home') 'registry\src'
}
foreach ($package in $packages) {
    $name = $package.Groups[1].Value + '-' + $package.Groups[2].Value
    foreach ($index in Get-ChildItem -LiteralPath $registry -Directory) {
        $crate = Join-Path $index.FullName $name
        if (-not (Test-Path -LiteralPath $crate)) { continue }
        $licenses = @(Get-ChildItem -LiteralPath $crate -File | Where-Object { $_.Name -match '^(LICENSE|COPYING|NOTICE)' })
        if ($licenses.Count) {
            $target = Join-Path $destination $name
            New-Item -ItemType Directory -Path $target -Force | Out-Null
            foreach ($license in $licenses) { Copy-Item -LiteralPath $license.FullName -Destination (Join-Path $target $license.Name) -Force }
        }
    }
}
Write-Output "DESKTOP_LICENSES_OK $destination"

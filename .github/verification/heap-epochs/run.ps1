$ErrorActionPreference = 'Stop'
$revision = '6e6357b710cc3edd4afe0978d84558ff99fe45e1'
$source = Join-Path $env:GITHUB_WORKSPACE 'exact-source'
$fixture = Join-Path $env:RUNNER_TEMP 'heap-epoch-checked-source'
$logs = Join-Path $env:RUNNER_TEMP 'heap-epoch-logs'
New-Item -ItemType Directory -Path $logs | Out-Null

if (![System.OperatingSystem]::IsWindows()) { throw 'Expected native Windows' }
$committed = (git -C $source rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $committed -ne $revision) { throw "Unexpected revision $committed" }
Write-Host "Source $committed"
foreach ($dll in @('d3d10warp.dll', 'D3D12Core.dll', 'dxgi.dll')) {
    $module = Join-Path $env:windir "System32/$dll"
    if (Test-Path -LiteralPath $module) {
        $version = (Get-Item -LiteralPath $module).VersionInfo.FileVersion
        Write-Host "$dll $version"
    }
}
python (Join-Path $PSScriptRoot 'prepare.py') $source $fixture
if ($LASTEXITCODE -ne 0) { throw 'Fixture setup failed' }

function Run-HeapTest($Checkout, $Target, $Log, [string[]]$Select) {
    $env:CARGO_TARGET_DIR = Join-Path $env:RUNNER_TEMP $Target
    Push-Location -LiteralPath $Checkout
    try {
        $rust = rustc -vV
        if ($LASTEXITCODE -ne 0 -or $rust -notcontains 'host: x86_64-pc-windows-msvc') { throw 'Expected x64 MSVC Rust' }
        $rust | Out-Host
        $build = cargo test --locked --target x86_64-pc-windows-msvc -p larp-gpu --lib --no-run --message-format=json
        if ($LASTEXITCODE -ne 0) { throw "Compiler failed in $Target" }
        $testFiles = @(
            $build | ForEach-Object { ConvertFrom-Json -InputObject $_ } |
                Where-Object { $_.reason -eq 'compiler-artifact' -and $_.target.name -eq 'larp_gpu' -and $_.profile.test -and $_.executable } |
                ForEach-Object { $_.executable } | Select-Object -Unique
        )
        if ($testFiles.Count -ne 1) { throw "Expected exactly one larp-gpu test executable in $Target" }
        $binary = $testFiles[0]
        Write-Host "$Target test binary SHA256 $((Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash)"
        & $binary @Select 2>&1 | Tee-Object -FilePath $Log
        if ($LASTEXITCODE -ne 0) { throw "Tests failed in $Target" }
    } finally {
        Pop-Location
    }
}

$unitLog = Join-Path $logs 'unit.log'
$warpLog = Join-Path $logs 'warp.log'
Run-HeapTest $source 'heap-epoch-unit-target' $unitLog @('heaps::tests::', '--test-threads=1')
Run-HeapTest $fixture 'heap-epoch-warp-target' $warpLog @('heaps::epoch_fixture::concurrent_growth_reuses_the_freed_range', '--exact', '--ignored', '--nocapture', '--test-threads=1')
python (Join-Path $PSScriptRoot 'verify.py') $unitLog $warpLog
if ($LASTEXITCODE -ne 0) { throw 'Native trace did not verify' }

param([Parameter(Mandatory)][string]$Source)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$sourcePath = (Resolve-Path $Source).Path
$revision = git -C $sourcePath rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $revision -ne $env:MED3_POSITION_SHA) {
    throw 'Unexpected MED3 source revision'
}
Write-Host "MED3_POSITION_REVISION $revision"
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host
foreach ($module in @('d3d10warp.dll', 'D3D12Core.dll', 'dxgi.dll')) {
    $path = Join-Path (Join-Path $env:windir 'System32') $module
    if (Test-Path $path) {
        $file = Get-Item $path
        Write-Host "MED3_POSITION_MODULE $module $($file.VersionInfo.FileVersion)"
    }
}

$scratch = Join-Path $env:RUNNER_TEMP 'med3-position'
New-Item -ItemType Directory $scratch | Out-Null
$archive = Join-Path $scratch 'dxc.zip'
$download = 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.10.2611/dxc_2026_11_26.zip'
Invoke-WebRequest -Uri $download -OutFile $archive
$sha256 = 'c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113'
if ((Get-FileHash -Algorithm SHA256 $archive).Hash -ne $sha256) {
    throw 'DXC archive digest mismatch'
}
$tool = Join-Path $scratch 'dxc'
Expand-Archive -LiteralPath $archive -DestinationPath $tool
$env:LARP_DXIL = Join-Path $tool 'bin/x64/dxil.dll'
$probe = Join-Path $scratch 'src'
python (Join-Path $PSScriptRoot 'prepare.py') $sourcePath $probe $env:MED3_POSITION_ROLE
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "MED3_POSITION_FIXTURE $((Get-FileHash -Algorithm SHA256 (Join-Path $PSScriptRoot 'position-test.rs')).Hash)"
$env:CARGO_TARGET_DIR = Join-Path $scratch 'target'
$log = Join-Path $scratch 'test.log'
$test = 'emit::buffer_tests::gpu::host_float_tests::med3_ieee_observes_signaling_nan_order_and_ignores_omod'
Push-Location $probe
try {
    rustc -Vv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $test -- --exact --nocapture --test-threads=1 2>&1 |
        Tee-Object -FilePath $log
    $testStatus = $LASTEXITCODE
} finally {
    Pop-Location
}
python (Join-Path $PSScriptRoot 'verify.py') $log $env:MED3_POSITION_ROLE $testStatus
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

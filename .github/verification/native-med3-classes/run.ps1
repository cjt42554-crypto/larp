param([Parameter(Mandatory)][string]$Source)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$sourcePath = (Resolve-Path $Source).Path
$revision = git -C $sourcePath rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $revision -ne $env:MED3_CLASSES_SHA) {
    throw 'Unexpected MED3 source revision'
}
Write-Host "MED3_CLASSES_REVISION $revision"
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host
foreach ($module in @('d3d10warp.dll', 'D3D12Core.dll', 'dxgi.dll')) {
    $path = Join-Path (Join-Path $env:windir 'System32') $module
    if (Test-Path $path) {
        $file = Get-Item $path
        Write-Host "MED3_CLASSES_MODULE $module $($file.VersionInfo.FileVersion)"
    }
}

$scratch = Join-Path $env:RUNNER_TEMP 'med3-classes'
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
Write-Host "MED3_CLASSES_VALIDATOR $((Get-FileHash -Algorithm SHA256 $env:LARP_DXIL).Hash.ToLowerInvariant())"
$probe = Join-Path $scratch 'src'
python (Join-Path $PSScriptRoot 'prepare.py') $sourcePath $probe $env:MED3_CLASSES_ROLE
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "MED3_CLASSES_FIXTURE $((Get-FileHash -Algorithm SHA256 (Join-Path $PSScriptRoot 'classes-test.rs')).Hash)"
$env:MED3_CLASSES_DXIL = Join-Path $scratch 'dxil'
New-Item -ItemType Directory $env:MED3_CLASSES_DXIL | Out-Null
$env:CARGO_TARGET_DIR = Join-Path $scratch 'target'
$log = Join-Path $scratch 'test.log'
$test = 'emit::buffer_tests::gpu::host_float_tests::med3_ieee_result_classes_with_fixed_denorm_mode'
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
Get-ChildItem -Path $env:MED3_CLASSES_DXIL -Filter '*.dxil' | Sort-Object Name | ForEach-Object {
    $digest = (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLowerInvariant()
    Write-Host "MED3_CLASSES_DXV $($_.Name) $($_.Length) $digest"
    Add-Content -LiteralPath $log -Value "MED3_CLASSES_DXV $($_.Name) $($_.Length) $digest"
}
python (Join-Path $PSScriptRoot 'verify.py') $log $env:MED3_CLASSES_ROLE $testStatus --tsv (Join-Path $scratch 'readback.tsv')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

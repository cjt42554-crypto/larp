param([Parameter(Mandatory)][ValidateSet('baseline', 'candidate')][string]$Role)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if (![System.OperatingSystem]::IsWindows()) { throw 'A native Windows host is required' }
$revision = git rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $revision -ne $env:GITHUB_SHA) { throw 'Unexpected workflow checkout' }
Write-Host "FP16_WORKFLOW $revision"
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host
foreach ($module in @('d3d10warp.dll', 'D3D12Core.dll', 'dxgi.dll')) {
    $path = Join-Path (Join-Path $env:windir 'System32') $module
    if (Test-Path $path) {
        $file = Get-Item $path
        Write-Host "FP16_MODULE $module $($file.VersionInfo.FileVersion)"
    }
}

$scratch = (New-Item -ItemType Directory (Join-Path $env:RUNNER_TEMP "fp16-warp-$Role")).FullName
$source = Join-Path $scratch 'source'
python (Join-Path $PSScriptRoot 'prepare.py') $PWD.Path $source $Role
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$dxc = Join-Path $scratch 'dxc.zip'
$uri = 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.10.2611/dxc_2026_11_26.zip'
Invoke-WebRequest -Uri $uri -OutFile $dxc
$expected = 'c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113'
if ((Get-FileHash -Algorithm SHA256 $dxc).Hash -ne $expected) { throw 'DXC archive digest mismatch' }
$tools = Join-Path $scratch 'dxc'
Expand-Archive -LiteralPath $dxc -DestinationPath $tools
$env:LARP_DXIL = Join-Path $tools 'bin/x64/dxil.dll'
$validator = Get-Item $env:LARP_DXIL
Write-Host "FP16_VALIDATOR $($validator.VersionInfo.FileVersion) SHA256 $((Get-FileHash -Algorithm SHA256 $validator.FullName).Hash)"

$env:CARGO_TARGET_DIR = Join-Path $scratch 'target'
$cpuTest = 'emit::buffer_tests::half_fma_reference::reference_resolves_binary16_ties_on_the_exact_grid'
$gpuTest = 'emit::buffer_tests::gpu::fused_half_multiply_add_rounds_once'
$verify = Join-Path $PSScriptRoot 'verify.py'
$cpuLog = Join-Path $scratch 'cpu.log'
Push-Location $source
try {
    $toolchain = rustc -Vv
    if ($LASTEXITCODE -ne 0 -or $toolchain -notcontains 'host: x86_64-pc-windows-msvc') { throw 'Expected native MSVC Rust' }
    $toolchain | Out-Host
    cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $cpuTest -- --exact --nocapture 2>&1 |
        Tee-Object -FilePath $cpuLog
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if (!(Select-String -Path $cpuLog -Pattern 'test result: ok\. 1 passed; 0 failed')) { throw 'The exact oracle self-test did not run' }

    $variants = if ($Role -eq 'candidate') { @('candidate') } else { @('baseline-32', 'baseline-64') }
    foreach ($variant in $variants) {
        if ($variant -eq 'baseline-64') { $env:FP16_WARP_ONLY_GUEST64 = '1' }
        else { Remove-Item Env:FP16_WARP_ONLY_GUEST64 -ErrorAction SilentlyContinue }
        Write-Host "FP16_RUN $variant"
        $gpuLog = Join-Path $scratch "$variant.log"
        $readback = Join-Path $scratch "$variant.tsv"
        cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $gpuTest -- --exact --nocapture --test-threads=1 2>&1 |
            Tee-Object -FilePath $gpuLog
        $status = $LASTEXITCODE
        python $verify $gpuLog $variant $status $readback
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
} finally {
    Pop-Location
}

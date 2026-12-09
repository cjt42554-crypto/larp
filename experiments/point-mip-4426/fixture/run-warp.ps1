param([Parameter(Mandatory)][string]$Source, [switch]$Followup)
$ErrorActionPreference = 'Stop'

$variant = $env:MIP_VARIANT
if ($variant -notin @('base', 'head', 'step', 'review')) {
    throw "MIP_VARIANT must select one of the four source variants"
}
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host
foreach ($module in @('d3d10warp.dll', 'D3D12Core.dll', 'dxgi.dll')) {
    $path = Join-Path (Join-Path $env:windir 'System32') $module
    if (Test-Path -LiteralPath $path) {
        $file = Get-Item -LiteralPath $path
        Write-Host "SYSTEM_MODULE $module $($file.VersionInfo.FileVersion)"
    }
}

$sourcePath = (Resolve-Path $Source).Path
$scratch = Join-Path $env:RUNNER_TEMP 'warp-point-sampling'
$output = Join-Path $scratch 'output'
$probe = Join-Path $scratch 'probe'
New-Item -ItemType Directory $output -Force | Out-Null
$prepareFlags = @()
$caseFlags = @()
if ($Followup) {
    $prepareFlags += '--with-linear'
    $caseFlags += '--stress'
}
python (Join-Path $PSScriptRoot 'prepare.py') --repo $sourcePath --build $probe --variant $variant @prepareFlags
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
python (Join-Path $PSScriptRoot 'cases.py') @caseFlags
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$zip = Join-Path $scratch 'dxc.zip'
$url = 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.10.2611/dxc_2026_11_26.zip'
Invoke-WebRequest -Uri $url -OutFile $zip
$sha256 = 'c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113'
if ((Get-FileHash -Algorithm SHA256 $zip).Hash -ne $sha256) {
    throw "DXC release integrity check failed"
}
$tool = Join-Path $scratch 'dxc'
Expand-Archive -LiteralPath $zip -DestinationPath $tool
$dxc = Join-Path $tool 'bin/x64/dxc.exe'
$dxv = Join-Path $tool 'bin/x64/dxv.exe'
& $dxc --version
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$env:MIP_ADAPTER = '1414:008c'
$caseFile = if ($Followup) { 'stress-cases.tsv' } else { 'cases.tsv' }
$env:MIP_INPUT = Join-Path $PSScriptRoot $caseFile
$env:MIP_OUTPUT = $output
$env:LARP_DXIL = Join-Path $tool 'bin/x64/dxil.dll'
Remove-Item Env:MIP_CONTROL -ErrorAction SilentlyContinue
Remove-Item Env:MIP_EMIT_ONLY -ErrorAction SilentlyContinue
if ($variant -eq 'base') {
    $control = Join-Path $scratch 'sample.dxil'
    & $dxc -T cs_6_6 -E main -O3 -Fo $control (Join-Path $PSScriptRoot 'sample.hlsl')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $dxv $control
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $dxcHash = (Get-FileHash -Algorithm SHA256 $control).Hash
    if ($dxcHash -ne '33f9e59a76f48db5fd652af4eb9dfea75acca3fbd0906dcd37f95daa25d87bf2') {
        throw "The signed DXC control differs from the GPU run"
    }
    Write-Host "DXC_CONTROL $dxcHash"
    $env:MIP_CONTROL = $control
}

Push-Location (Join-Path $probe $variant)
try {
    rustc -Vv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $tests = @('emit::buffer_tests::gpu::mip_samples::sample_mip_matrix')
    if ($Followup) {
        $tests += 'emit::buffer_tests::gpu::mip_samples::mip_blend::sample_linear_mips'
    }
    foreach ($test in $tests) {
        cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $test -- --exact --ignored --nocapture
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
} finally {
    Pop-Location
}

$containers = @(Get-ChildItem -LiteralPath $output -Filter '*.dxil' -File)
$expectedShaders = if ($Followup) { 9 } else { 8 }
if ($containers.Count -ne $expectedShaders) { throw "Incomplete guest DXIL matrix" }
foreach ($binary in $containers | Sort-Object Name) {
    & $dxv $binary.FullName
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "GUEST_DXIL $($binary.Name) $($binary.Length) $((Get-FileHash -Algorithm SHA256 $binary.FullName).Hash)"
}
$table = Join-Path $output 'readback.tsv'
$expectedSamples = if ($Followup) { 366 } else { 286 }
$report = python (Join-Path $PSScriptRoot 'report.py') $env:MIP_INPUT $table $variant --expect $expectedSamples
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$report | Set-Content -Encoding utf8 (Join-Path $output 'summary.tsv')
$report | Out-Host
Write-Host "GUEST_READBACK $((Get-FileHash -Algorithm SHA256 $table).Hash)"
Select-String -LiteralPath $table -Pattern '3effe99a|3effd99a|3effeccd' | ForEach-Object { Write-Host $_.Line }
if ($Followup) {
    $linear = Join-Path $output 'mip-linear.tsv'
    python (Join-Path $PSScriptRoot 'report-linear.py') $linear $variant
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "LINEAR_READBACK $((Get-FileHash -Algorithm SHA256 $linear).Hash)"
}

param([Parameter(Mandatory)][string]$Source)
$ErrorActionPreference = 'Stop'

$sourcePath = (Resolve-Path $Source).Path
if ((git -C $sourcePath rev-parse HEAD) -ne $env:BASE_COMMIT) {
    throw "Unexpected Larp checkout"
}
git -C $sourcePath log -1 --format="%H %s"

Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host
foreach ($module in @('d3d10warp.dll', 'D3D12Core.dll', 'dxgi.dll')) {
    $path = Join-Path (Join-Path $env:windir 'System32') $module
    if (Test-Path $path) {
        $file = Get-Item $path
        Write-Host "$module $($file.VersionInfo.FileVersion)"
    }
}

$scratch = Join-Path $env:RUNNER_TEMP 'precise-fma'
$dxil = Join-Path $scratch 'dxil'
New-Item -ItemType Directory $dxil -Force | Out-Null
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

$hlsl = Join-Path $PSScriptRoot 'probe.hlsl'
$controls = @{
    'mad' = @()
    'precise-mad' = @('-D', 'PRECISE_MAD=1')
    'precise-separate' = @('-D', 'PRECISE_SEPARATE=1')
}
foreach ($name in @('mad', 'precise-mad', 'precise-separate')) {
    $definitions = $controls[$name]
    $binary = Join-Path $dxil "$name.dxil"
    & $dxc -T cs_6_6 -E main -O3 @definitions -Fo $binary $hlsl
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $dxv $binary
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "$name $((Get-FileHash -Algorithm SHA256 $binary).Hash)"
    $assembly = & $dxc -dumpbin $binary
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $fmads = @($assembly | Select-String '@dx\.op\.tertiary\.f32\(i32 46')
    $math = @($assembly | Select-String '^\s+%[0-9]+ = f(mul|add)\s')
    $tagged = @($fmads | Where-Object Line -Match '!dx\.precise !\d+')
    switch ($name) {
        'mad' { if ($fmads.Count -ne 1 -or $math.Count -ne 0 -or $tagged.Count -ne 0) { throw "Unexpected ordinary MAD DXIL" } }
        'precise-mad' { if ($fmads.Count -ne 1 -or $math.Count -ne 0 -or $tagged.Count -ne 1) { throw "Unexpected precise MAD DXIL" } }
        'precise-separate' {
            $adds = @($math | Where-Object Line -Match ' = fadd float ')
            $muls = @($math | Where-Object Line -Match ' = fmul float ')
            if ($fmads.Count -ne 0 -or $adds.Count -ne 1 -or $muls.Count -ne 1) {
                throw "Unexpected separate MUL and ADD DXIL"
            }
        }
    }
    $fmads + $math | ForEach-Object { Write-Host $_.Line }
}

python (Join-Path $PSScriptRoot 'prepare.py') $sourcePath $scratch
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$env:PRECISE_WARP_ROOT = $scratch
$env:LARP_DXIL = Join-Path $tool 'bin/x64/dxil.dll'
Push-Location $sourcePath
try {
    rustc -Vv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $test = 'emit::buffer_tests::gpu::warp_fma::readback_dxc_on_warp'
    cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $test -- --exact --ignored --nocapture
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
$results = Join-Path $scratch 'readbacks.tsv'
python (Join-Path $PSScriptRoot 'check.py') $results
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

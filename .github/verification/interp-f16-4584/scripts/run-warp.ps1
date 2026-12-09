param([Parameter(Mandatory)][string]$Upstream)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

$package = Split-Path $PSScriptRoot -Parent
$fixture = Join-Path $package 'fixture'
$sourceRepo = (Resolve-Path $Upstream).Path
$scratch = Join-Path $env:RUNNER_TEMP 'interp-f16-4584'
$sources = Join-Path $scratch 'sources'
$control = Join-Path $scratch 'control'
$modules = Join-Path $scratch 'modules'
$results = Join-Path $scratch 'results'
New-Item -ItemType Directory $scratch, $control, $modules, $results -Force | Out-Null
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host
(Get-Item (Join-Path $env:windir 'System32/d3d10warp.dll')).VersionInfo.FileVersion | Out-Host

python (Join-Path $fixture 'prepare.py') $sourceRepo $sources
$zip = Join-Path $scratch 'dxc.zip'
$dxcRoot = Join-Path $scratch 'dxc'
Invoke-WebRequest -Uri 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.10.2611/dxc_2026_11_26.zip' -OutFile $zip
if ((Get-FileHash -Algorithm SHA256 $zip).Hash -ne 'c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113') {
    throw 'DXC release SHA-256 differs'
}
Expand-Archive -LiteralPath $zip -DestinationPath $dxcRoot
$dxc = Join-Path $dxcRoot 'bin/x64/dxc.exe'
$dxv = Join-Path $dxcRoot 'bin/x64/dxv.exe'
$hlsl = Join-Path $fixture 'probe.hlsl'
$cases = Join-Path $fixture 'cases.tsv'

foreach ($field in 0..2) {
    & $dxc -T vs_6_6 -E vs_main -O3 -pack-prefix-stable -D "FIELD=$field" -Fo (Join-Path $control "vertex-$field.dxil") $hlsl
}
& $dxc -T gs_6_6 -E gs_main -O3 -pack-prefix-stable -Fo (Join-Path $control 'geometry.dxil') $hlsl
foreach ($row in (Import-Csv -LiteralPath $cases -Delimiter "`t")) {
    $shader = Join-Path $control "control-$($row.case).dxil"
    & $dxc -T ps_6_6 -E ps_main -O3 -pack-prefix-stable -D "OUT_HIGH=$($row.high)" -D "OUT_CLAMP=$($row.clamp)" -D "OUT_MOD=$($row.omod)" -Fo $shader $hlsl
}
foreach ($module in (Get-ChildItem -LiteralPath $control -Filter '*.dxil')) {
    & $dxv $module.FullName
}

$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { throw 'No Visual Studio C++ x64 toolchain' }
$vcvars = Join-Path $vs 'VC/Auxiliary/Build/vcvars64.bat'
$cpp = Join-Path $fixture 'raster_readback.cpp'
$exe = Join-Path $scratch 'interp-raster.exe'
$obj = Join-Path $scratch 'interp-raster.obj'
$batch = Join-Path $scratch 'build-raster.cmd'
@(
    "@call `"$vcvars`"",
    'if errorlevel 1 exit /b %errorlevel%',
    "cl.exe /nologo /std:c++17 /EHsc /O2 /Fo:`"$obj`" /Fe:`"$exe`" `"$cpp`" /link d3d12.lib dxgi.lib dxguid.lib",
    'exit /b %errorlevel%'
) | Set-Content -LiteralPath $batch -Encoding ascii
& $env:ComSpec /d /c $batch

$env:INTERP_CASES = $cases
$env:CARGO_PROFILE_TEST_DEBUG = '0'
$knownDxil = @{}
foreach ($row in (Import-Csv -LiteralPath (Join-Path $fixture 'dxil-lock.tsv') -Delimiter "`t")) {
    $knownDxil["$($row.source_role)/$($row.file)"] = $row.sha256
}
foreach ($variant in @('base', 'split', 'overlap')) {
    $env:CARGO_TARGET_DIR = Join-Path $scratch "target-$variant"
    $env:INTERP_OUTPUT = Join-Path $modules $variant
    $out = Join-Path $results "warp/$variant"
    New-Item -ItemType Directory $env:INTERP_OUTPUT, $out -Force | Out-Null
    Push-Location (Join-Path $sources $variant)
    try {
        cargo test --locked -p larp-shader --lib emit::lower::raster_emit::write_pixel_shaders_for_raster_readback -- --exact --ignored --nocapture
    } finally {
        Pop-Location
    }
    $guest = @(Get-ChildItem -LiteralPath $env:INTERP_OUTPUT -Filter '*-raw.dxil')
    if ($guest.Count -ne 9) { throw "Incomplete pixel fixture in $variant" }
    foreach ($module in $guest) {
        $signed = $module.FullName -replace '-raw\.dxil$', '.dxil'
        & $dxv -o $signed $module.FullName
        $hash = (Get-FileHash -Algorithm SHA256 $signed).Hash
        $name = Split-Path $signed -Leaf
        if ($knownDxil["$variant/$name"] -ne $hash) {
            throw "Unexpected guest DXIL from $variant for $name ($hash)"
        }
        Write-Host "GUEST_DXIL $variant $name $hash"
    }
    $table = Join-Path $out 'readback.tsv'
    & $exe $env:INTERP_OUTPUT $control $cases '1414:008c' | Set-Content -Encoding utf8 $table
    Write-Host "READBACK $variant $((Get-FileHash -Algorithm SHA256 $table).Hash)"
}
python (Join-Path $package 'verify.py') --results $results warp

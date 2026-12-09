param([Parameter(Mandatory)][string]$Source)
$ErrorActionPreference = 'Stop'

$sourcePath = (Resolve-Path $Source).Path
$revision = git -C $sourcePath rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $revision -ne $env:MED3_PROBE_SHA) {
    throw 'Unexpected MED3 checkout'
}
Write-Host "MED3_REVISION $revision"
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host
foreach ($module in @('d3d10warp.dll', 'D3D12Core.dll', 'dxgi.dll')) {
    $path = Join-Path (Join-Path $env:windir 'System32') $module
    if (Test-Path $path) {
        $file = Get-Item $path
        Write-Host "MED3_WARP_MODULE $module $($file.VersionInfo.FileVersion)"
    }
}

$scratch = Join-Path $env:RUNNER_TEMP 'med3'
New-Item -ItemType Directory $scratch | Out-Null
$zip = Join-Path $scratch 'dxc.zip'
$url = 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.10.2611/dxc_2026_11_26.zip'
Invoke-WebRequest -Uri $url -OutFile $zip
$sha256 = 'c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113'
if ((Get-FileHash -Algorithm SHA256 $zip).Hash -ne $sha256) {
    throw 'DXC release integrity check failed'
}
$tool = Join-Path $scratch 'dxc'
Expand-Archive -LiteralPath $zip -DestinationPath $tool
$dxc = Join-Path $tool 'bin/x64/dxc.exe'
$dxv = Join-Path $tool 'bin/x64/dxv.exe'
& $dxc --version
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$probeSource = Join-Path $scratch 'src'
python (Join-Path $PSScriptRoot 'prepare.py') $sourcePath $probeSource $revision
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$env:CARGO_TARGET_DIR = Join-Path $scratch 'target'
$env:MED3_PROBE_DIR = $PSScriptRoot
$output = Join-Path $scratch 'output'
$env:MED3_PROBE_OUTPUT = $output
$env:MED3_PROBE_WAVE = '32'
Remove-Item Env:MED3_COMPILE_ONLY -ErrorAction SilentlyContinue
$env:LARP_DXIL = Join-Path $tool 'bin/x64/dxil.dll'
Push-Location $probeSource
try {
    rustc -Vv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $test = 'emit::buffer_tests::gpu::med3_warp_probe::probe_med3_modes'
    cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $test -- --exact --ignored --nocapture --test-threads=1
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

$containers = @(Get-ChildItem $output -Filter '*.dxil' -File)
if ($containers.Count -ne 39) { throw 'Incomplete MED3 DXIL matrix' }
foreach ($binary in $containers | Sort-Object Name) {
    $validation = & $dxv $binary.FullName 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0 -or $validation -notmatch 'Validation succeeded\.') {
        throw "DXV rejected $($binary.Name): $validation"
    }
    Write-Host "MED3_DXIL $($binary.Name) $($binary.Length) $((Get-FileHash -Algorithm SHA256 $binary.FullName).Hash)"
}

$table = Join-Path $output 'readback.tsv'
python (Join-Path $PSScriptRoot 'score.py') $table
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "MED3_READBACK_BEGIN $((Get-FileHash -Algorithm SHA256 $table).Hash)"
Get-Content -LiteralPath $table
Write-Host 'MED3_READBACK_END'

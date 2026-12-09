param([Parameter(Mandatory)][string]$Source)
$ErrorActionPreference = 'Stop'

$sourcePath = (Resolve-Path $Source).Path
if ((git -C $sourcePath rev-parse HEAD) -ne $env:LARP_PROBE_SHA) {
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

$scratch = Join-Path $env:RUNNER_TEMP 'guest-fma'
$output = Join-Path $scratch 'output'
New-Item -ItemType Directory $output -Force | Out-Null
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

$probeSource = Join-Path $scratch 'source'
python (Join-Path $PSScriptRoot 'prepare.py') $sourcePath $probeSource --revision $env:LARP_PROBE_SHA
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$env:PRODUCTION_F32_DIR = $PSScriptRoot
$env:PRODUCTION_F32_OUT = $output
$env:PRODUCTION_F32_VENDOR = '1414'
$env:PRODUCTION_F32_WARP = '1'
$env:LARP_DXIL = Join-Path $tool 'bin/x64/dxil.dll'
Push-Location $probeSource
try {
    rustc -Vv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $test = 'emit::buffer_tests::gpu::production_probe::readback_f32_production'
    cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $test -- --exact --ignored --nocapture
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

$containers = @(Get-ChildItem $output -Recurse -Filter '*.dxil' -File)
if ($containers.Count -ne 16) { throw "Incomplete guest DXIL matrix" }
foreach ($binary in $containers | Sort-Object Name) {
    & $dxv $binary.FullName
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "GUEST_DXIL $($binary.Name) $($binary.Length) $((Get-FileHash -Algorithm SHA256 $binary.FullName).Hash)"
    $assembly = & $dxc -dumpbin $binary.FullName
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $assembly | Select-String '!dx\.precise|@dx\.op\.tertiary\.f32\(i32 46|^\s+%[0-9]+ = f(mul|add)\s|^; WaveSize' | ForEach-Object {
        Write-Host $_.Line
    }
}

$table = Join-Path $output 'readback-warp.tsv'
Move-Item (Join-Path $output 'readback.tsv') $table
python (Join-Path $PSScriptRoot 'production_oracle.py') $table
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "GUEST_READBACK $((Get-FileHash -Algorithm SHA256 $table).Hash)"
Get-Content -LiteralPath $table

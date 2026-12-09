$ErrorActionPreference = 'Stop'
$expected = [ordered]@{parent='13e71fe84009bd3fe9a8832f9b9776dd4b3195c4'; pr='e902f10e05d751ccb3b4eb511627593b0133a6d7'}
Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber | Format-List
Get-CimInstance Win32_Processor | Select-Object Name | Format-List
rustc -Vv
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
foreach ($role in $expected.Keys) {
    $tree = (Resolve-Path $role).Path
    $revision = git -C $tree rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $revision -ne $expected[$role]) { throw 'Unexpected source revision' }
    Write-Host "DSP_REVISION $role $revision"
    python (Join-Path $PSScriptRoot 'prepare_stream.py') $tree
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $env:DSP_STREAM_CAPTURE = Join-Path $env:RUNNER_TEMP "dsp-stream-$role"
    New-Item -ItemType Directory -Path $env:DSP_STREAM_CAPTURE | Out-Null
    $env:LARP_DSP_REVERB='1'
    Push-Location $tree
    try {
        cargo test --release --target x86_64-pc-windows-msvc --locked -p larp-hle --lib modules::dsp::stream_reference::valid_dsp_stream_matches_direct_f64_reference -- --exact --nocapture --test-threads=1
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
    $files = @(Get-ChildItem $env:DSP_STREAM_CAPTURE -Filter '*.f32le' -File)
    if ($files.Count -ne 3) { throw 'Incomplete stream capture' }
}
python (Join-Path $PSScriptRoot 'compare_pcm.py') (Join-Path $env:RUNNER_TEMP 'dsp-stream-parent') (Join-Path $env:RUNNER_TEMP 'dsp-stream-pr')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

param([Parameter(Mandatory)][string]$Source)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$variant = $env:MIP_VARIANT
if ($variant -notin @('revised', 'author', 'mutant')) {
    throw "MIP_VARIANT must select revised, author, or mutant"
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
$verifiedHead = 'a905289e0e5417976881691443a802f11e806162'
if ((git -C $sourcePath rev-parse HEAD) -ne $verifiedHead) { throw 'Unexpected checked-out PR tip' }
$scratch = Join-Path $env:RUNNER_TEMP 'warp-point-sampling-revised'
$out = Join-Path $scratch 'output'
$snapshot = Join-Path $scratch 'src'
New-Item -ItemType Directory $out -Force | Out-Null
python (Join-Path $PSScriptRoot 'prepare.py') --repo $sourcePath --build $snapshot --variant $variant --trace-adapter
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$zip = Join-Path $scratch 'dxc.zip'
$url = 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.10.2611/dxc_2026_11_26.zip'
Invoke-WebRequest -Uri $url -OutFile $zip
if ((Get-FileHash -Algorithm SHA256 $zip).Hash -ne 'c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113') {
    throw 'DXC release integrity check failed'
}
$dx = Join-Path $scratch 'dxc'
Expand-Archive -LiteralPath $zip -DestinationPath $dx
$env:LARP_DXIL = Join-Path $dx 'bin/x64/dxil.dll'
$dxv = Join-Path $dx 'bin/x64/dxv.exe'
$env:MIP_ADAPTER = '1414:008c'
Remove-Item Env:MIP_CONTROL -ErrorAction SilentlyContinue
Remove-Item Env:MIP_EMIT_ONLY -ErrorAction SilentlyContinue

Push-Location (Join-Path $snapshot $variant)
try {
    if ($variant -eq 'revised') {
        foreach ($mode in @('point', 'wide-point', 'mip-linear')) {
            $env:MIP_OUTPUT = Join-Path $out $mode
            New-Item -ItemType Directory $env:MIP_OUTPUT -Force | Out-Null
            if ($mode -eq 'mip-linear') {
                $test = 'emit::buffer_tests::gpu::mip_samples::mip_blend::sample_linear_mips'
            } else {
                $fixtureArguments = @()
                if ($mode -eq 'wide-point') { $fixtureArguments += '--stress' }
                $env:MIP_INPUT = Join-Path $env:MIP_OUTPUT 'inputs.tsv'
                python (Join-Path $PSScriptRoot 'cases.py') @fixtureArguments --output $env:MIP_INPUT
                if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
                $test = 'emit::buffer_tests::gpu::mip_samples::sample_mip_matrix'
            }
            cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $test -- --exact --ignored --nocapture
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            if ($mode -eq 'mip-linear') {
                $table = Join-Path $env:MIP_OUTPUT 'mip-linear.tsv'
                python (Join-Path $PSScriptRoot 'report-linear.py') $table revised
            } else {
                $table = Join-Path $env:MIP_OUTPUT 'readback.tsv'
                $expectedRows = if ($mode -eq 'wide-point') { 366 } else { 286 }
                python (Join-Path $PSScriptRoot 'report.py') $env:MIP_INPUT $table revised --expect $expectedRows
            }
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            Write-Host "READBACK $mode $((Get-FileHash -Algorithm SHA256 $table).Hash)"
            $shaders = @(Get-ChildItem -LiteralPath $env:MIP_OUTPUT -Filter '*.dxil')
            $expectedShaders = if ($mode -eq 'mip-linear') { 1 } else { 8 }
            if ($shaders.Count -ne $expectedShaders) { throw "Missing translated DXIL in $mode" }
            foreach ($shader in $shaders) {
                & $dxv $shader.FullName
                if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
                Write-Host "GUEST_DXIL $mode $($shader.Name) $((Get-FileHash -Algorithm SHA256 $shader.FullName).Hash)"
            }
        }
    } else {
        $test = 'emit::buffer_tests::gpu::point_samples_on_a_texel_edge_read_the_texel_after_it'
        $console = @(cargo test --target x86_64-pc-windows-msvc --locked -p larp-shader --lib $test -- --exact --nocapture 2>&1 |
            ForEach-Object { $_.ToString() })
        $status = $LASTEXITCODE
        $console | Out-Host
        $adapter = @($console | Select-String '^AUTHOR_ADAPTER warp=true 1414:008c flags=0x2$')
        if ($adapter.Count -lt 1) { throw 'The natural WARP case did not run on the Microsoft software adapter' }
        $result = ($console | Select-String '^test result:').Line
        $mip2Failures = @($console | Select-String '^warp: lod=2 bias=0/256 range=0\.\.2 mip=2 u=.*: read .* expected .*')
        $witness = @($mip2Failures | Where-Object { $_.Line -match 'u=0\.049804688: read 0, expected 1$' })
        if ($variant -eq 'author' -and ($status -ne 0 -or $result -notmatch 'ok\. 1 passed')) {
            throw 'The unmutated upstream test failed'
        }
        if ($variant -eq 'mutant' -and ($status -ne 101 -or $result -notmatch 'FAILED\. 0 passed; 1 failed' -or $mip2Failures.Count -lt 1 -or $witness.Count -lt 1)) {
            throw 'The mutant did not produce the expected WARP texel failure'
        }
        @(('variant', 'exit_code', 'warp_device_calls', 'named_mip2_failures', 'shared_witness_count' -join [char]9),
          ($variant, $status, $adapter.Count, $mip2Failures.Count, $witness.Count -join [char]9)) |
            Set-Content -Encoding utf8 (Join-Path $out 'author-test.tsv')
    }
} finally {
    Pop-Location
}
# A successful mutation check intentionally observed Cargo exit 101.
exit 0

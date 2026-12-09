param([Parameter(Mandatory)][string]$Checkout, [Parameter(Mandatory)][string]$Results)
$ErrorActionPreference = 'Stop'
$Repo = (Resolve-Path $Checkout).Path
$Output = (New-Item -ItemType Directory -Path $Results).FullName
$calls = @(
    @{ Name='baseline'; Build='base'; Patch=$false; Trace=$false },
    @{ Name='disabled'; Build='candidate'; Patch=$true; Trace=$false },
    @{ Name='enabled'; Build='candidate'; Patch=$true; Trace=$true }
)
foreach ($run in $calls) {
    $env:CARGO_TARGET_DIR = Join-Path $Output ('target-' + $run.Build)
    $scratch = Join-Path $Output $run.Build
    if (!(Test-Path $scratch)) {
        $prepare = @((Join-Path $PSScriptRoot 'prepare.py'), $Repo, $scratch)
        if ($run.Patch) { $prepare += '--probe' }
        python @prepare
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    if ($run.Trace) { $env:LARP_XAPU_PITCH_PROBE = '1' }
    else { Remove-Item Env:LARP_XAPU_PITCH_PROBE -ErrorAction SilentlyContinue }
    $manifest = Join-Path $scratch 'Cargo.toml'
    $log = Join-Path $Output ($run.Name + '.log')
    cargo test --locked --release --target x86_64-pc-windows-msvc --manifest-path $manifest apu::synthetic_pitch -- --test-threads=1 --nocapture 2>&1 | Tee-Object -FilePath $log
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
python (Join-Path $PSScriptRoot 'verify.py') $Output
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

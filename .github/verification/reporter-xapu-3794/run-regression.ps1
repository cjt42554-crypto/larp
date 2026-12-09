$ErrorActionPreference = 'Stop'
$root = (New-Item -ItemType Directory -Path (Join-Path $env:RUNNER_TEMP 'xapu-reporter-regression')).FullName
$archive = Join-Path $root 'portable-evidence.tar'
$results = (New-Item -ItemType Directory -Path (Join-Path $root 'logs')).FullName
$evidenceHead = git -C evidence rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $evidenceHead -cne $env:XAPU_EVIDENCE_SHA) { throw 'Unexpected portable evidence revision' }
git -C evidence -c core.autocrlf=false archive --format=tar --output=$archive $env:XAPU_EVIDENCE_SHA experiments/xapu-pitch-3794
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
tar.exe -xf $archive -C $root
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$evidence = Join-Path $root 'experiments/xapu-pitch-3794'
python (Join-Path $PSScriptRoot 'verify-source.py') source --source-commit $env:XAPU_SOURCE_SHA --evidence $evidence --fixture-root $root
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

foreach ($run in @('baseline', 'disabled', 'enabled')) {
    $build = if ($run -eq 'baseline') { 'base' } else { 'candidate' }
    if ($run -eq 'enabled') { $env:LARP_XAPU_PITCH_PROBE = '1' }
    else { Remove-Item -LiteralPath Env:LARP_XAPU_PITCH_PROBE -ErrorAction SilentlyContinue }
    $env:CARGO_TARGET_DIR = Join-Path $root "target-$build"
    $manifest = Join-Path $root "$build/Cargo.toml"
    $log = Join-Path $results "$run.log"
    cargo test --locked --release --target x86_64-pc-windows-msvc --manifest-path $manifest apu::synthetic_pitch -- --test-threads=1 --nocapture 2>&1 | Tee-Object -FilePath $log
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
python (Join-Path $evidence 'verify.py') $results
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Remove-Item -LiteralPath Env:LARP_XAPU_PITCH_PROBE -ErrorAction SilentlyContinue
Remove-Item -LiteralPath Env:CARGO_TARGET_DIR -ErrorAction SilentlyContinue

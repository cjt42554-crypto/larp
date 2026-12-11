param([Parameter(Mandatory)][string]$Source)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if (!$IsWindows) { throw 'Native Windows runner required' }
$sourcePath = (Resolve-Path $Source).Path
$role = $env:F10_VERIFICATION_ROLE
$revision = git -C $sourcePath rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $revision -ne $env:F10_VERIFICATION_SHA) {
    throw 'Unexpected F10 source revision'
}
Write-Host "F10_SOURCE $role $revision"
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-List | Out-Host

$scratch = Join-Path $env:RUNNER_TEMP "f10-stick-backup-$role"
New-Item -ItemType Directory $scratch | Out-Null
$package = Join-Path $scratch 'package'
New-Item -ItemType Directory $package | Out-Null
foreach ($path in @('bin', 'logs', 'cache', 'data')) {
    New-Item -ItemType Directory (Join-Path $package $path) | Out-Null
}
Get-ChildItem Env:LARP_* | ForEach-Object { Remove-Item -LiteralPath ("Env:" + $_.Name) }
$env:LARP_CACHE_DIR = Join-Path $package 'cache'
$env:LARP_DATA_DIR = Join-Path $package 'data'
$env:LARP_PIPELINE_CACHE_DIR = Join-Path $package 'cache/pipelines'
$env:LARP_CONTROLS_INI = Join-Path $package 'controls.ini'
$env:LARP_CONTROLS = 'mnk'
$env:CARGO_TEST_LARP_MOVEMENT_BACKUP_DIR = $package
$env:CARGO_TEST_LARP_STICK_BACKUP_PHASE = "round-trip"
$env:CARGO_TARGET_DIR = Join-Path $scratch 'target'
$env:CARGO_PROFILE_TEST_DEBUG = '0'
$env:CARGO_PROFILE_DEV_DEBUG = '0'
$verifier = Join-Path $PSScriptRoot 'verify.py'

Push-Location $sourcePath
try {
    $vkSource = Join-Path $scratch 'vk_name.rs'
    python $verifier seed $sourcePath $package $vkSource $role
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($role -eq 'baseline' -and (git diff --name-only) -ne 'crates/larp-hle/src/settings/share.rs') {
        throw 'Unexpected baseline fixture scope'
    }
    $compiler = rustc -Vv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $compiler | Out-Host
    if ($compiler -notcontains 'host: x86_64-pc-windows-msvc') { throw 'Expected native Windows MSVC' }
    $vkExe = Join-Path $scratch 'vk_name.exe'
    rustc --edition=2024 --target x86_64-pc-windows-msvc $vkSource -o $vkExe
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $vkLog = Join-Path $scratch 'vk-name.log'
    & $vkExe | Tee-Object -FilePath $vkLog
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $testLog = Join-Path $scratch 'test.log'
    $test = 'settings::share::tests::an_f10_backup_keeps_the_active_stick_keys'
    cargo test --locked --target x86_64-pc-windows-msvc -p larp-hle --lib $test -- --exact --nocapture --test-threads=1 2>&1 |
        Tee-Object -FilePath $testLog
    $testStatus = $LASTEXITCODE
    $testDirectory = Join-Path $env:CARGO_TARGET_DIR 'x86_64-pc-windows-msvc/debug/deps'
    $testBinaries = @(Get-ChildItem -LiteralPath $testDirectory -Filter 'larp_hle-*.exe' -File)
    if ($testBinaries.Count -ne 1) { throw 'Expected exactly one isolated HLE test binary' }
    $testBinary = $testBinaries[0].FullName
    $testDigest = (Get-FileHash -Algorithm SHA256 $testBinary).Hash.ToLowerInvariant()
    Write-Host "F10_TEST_EXE_SHA256 $testDigest"
    $caseArguments = @($package, $testLog, $role, $testStatus, $revision, $vkLog)
    if ($role -eq 'candidate') {
        if ($testStatus -ne 0) { exit $testStatus }
        $env:CARGO_TEST_LARP_STICK_BACKUP_PHASE = 'reload'
        $reloadLog = Join-Path $scratch 'reload.log'
        cargo test --locked --target x86_64-pc-windows-msvc -p larp-hle --lib $test -- --exact --nocapture --test-threads=1 2>&1 |
            Tee-Object -FilePath $reloadLog
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        if ((Get-FileHash -Algorithm SHA256 $testBinary).Hash.ToLowerInvariant() -ne $testDigest) {
            throw 'The restored-profile check must use the same HLE binary'
        }
        $caseArguments += @('--reload-log', $reloadLog)
    }
    python $verifier case @caseArguments
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($role -eq 'baseline') {
        git restore --worktree -- crates/larp-hle/src/settings/share.rs
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    cargo build --locked --target x86_64-pc-windows-msvc -p larp
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

$exe = Join-Path $package 'bin/larp.exe'
Copy-Item (Join-Path $env:CARGO_TARGET_DIR 'x86_64-pc-windows-msvc/debug/larp.exe') $exe
Write-Host "F10_LARP_SHA256 $((Get-FileHash -Algorithm SHA256 $exe).Hash.ToLowerInvariant())"
Push-Location $package
try {
    & $exe zip-logs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    python $verifier archive $package
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

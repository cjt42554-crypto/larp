# Reproduce the native WARP fixture

The CI harness is pinned to fork commit `bd03e939ad5f1b668b1fa3d6afe34de2d044e3dc`. That revision contains the Windows workflow, runner, exact guest programs, input vectors, and reference scorer. The matrix checks out Larp source independently at base `9e67deae61b30935407fdf248085f8a98af71c78` and candidate `fa1f26aed04d583bda40569ad671839b5c8ba22e`. [Pinned workflow](https://github.com/cjt42554-crypto/larp/blob/bd03e939ad5f1b668b1fa3d6afe34de2d044e3dc/.github/workflows/native-med3.yml) · [Pinned source preparation and runner](https://github.com/cjt42554-crypto/larp/tree/bd03e939ad5f1b668b1fa3d6afe34de2d044e3dc/.github/verification/native-med3)

On Windows with PowerShell, Git, Python, Rust and MSVC, clone the fork into a fresh scratch area. Use a new temporary runner directory for each invocation. The pinned runner downloads and checksums the documented Microsoft DXC/DXV release, builds the matching Rust test and requires native Microsoft WARP `1414:008c` with the software flag before dispatching the guest fixture.

```powershell
git clone https://github.com/cjt42554-crypto/larp.git harness
git -C harness checkout --detach bd03e939ad5f1b668b1fa3d6afe34de2d044e3dc
git clone https://github.com/cjt42554-crypto/larp.git source
foreach ($sha in @('9e67deae61b30935407fdf248085f8a98af71c78', 'fa1f26aed04d583bda40569ad671839b5c8ba22e')) {
    git -C source checkout --detach $sha
    $env:MED3_PROBE_SHA = $sha
    $env:RUNNER_TEMP = (New-Item -ItemType Directory -Path "scratch-$sha").FullName
    ./harness/.github/verification/native-med3/run.ps1 source
}
```

Run `python3 -B audit_warp.py` in this section to recheck the recorded source and readback hashes, both scores for all 13 shapes, the changed output words and the 78 recorded DXIL signatures. The audit derives both native modes from the sibling physical package, using the same 5,024 AMD reference values as the pinned scorer.

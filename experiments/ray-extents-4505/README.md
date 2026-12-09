# Ray extent correctness and GPU timing

This experiment calls LarpCity's production `emit_ray_valid` in a compute shader. It reads back the validity bit and the exact lower-bound bits that the production callers use for an inline ray. The performance measurement times the guard on finite, varying inputs. Actual acceleration-structure traversal and frame time were outside this workload.

The baseline is `1243a7b09f00129114726d15fea8db49b944b666`. The submitted fix is `481f903fc9fd7ac02ee823fda63897f7cd2a237b`. Its entire Git tree is identical to measured development commit `27924a2d03a8529622f995598954a7817b0a4aec`. The other measured implementation is the initial exact fix `f67d7abc7577e1c7e7173f492679d9a6425c480f`.

## Correctness

On an RTX 5060 Laptop and AMD RADV under GE-Proton11-16, both final shaders matched their reference on all 484 input pairs. The 22 endpoint encodings include both zeros, several subnormals, the smallest normals, ordinary finite values, both infinities, and quiet and signaling NaNs of either sign. The dynamic shader consumes both input endpoints. The constant-zero shader ignores the input TMin and uses literal zero. The two-stage reference first clamps TMin, then compares the endpoints in binary64, which represents every binary32 finite value exactly. [Physical-device readbacks](validity/readback.tsv) · [DXIL hashes and sizes](validity/dxil.tsv)

For native Microsoft WARP, the following public workflow checks out the exact commit, runs the untouched workspace, then extends the existing GPU test with the 22 × 22 matrix. It confirms the software adapter flag and checks the readback on the device returned by DXGI. [Executable workflow](https://github.com/cjt42554-crypto/larp/blob/7f0dad750dd88290959a88995bbe167dffb4f26a/.github/workflows/native-ray-final.yml) · [Windows run](https://github.com/cjt42554-crypto/larp/actions/runs/48273599003)

To repeat the physical-device measurements, use a disposable checkout of the submitted commit. The PowerShell commands below use the absolute path of this experiment for `$experiment`. Run them from the checkout root with MSVC Rust and a D3D12 device supporting shader model 6.6. Each test also attempts WARP. The checker chooses the requested backend and checks the descriptor flags.

```powershell
python "$experiment/validity/instrument.py" .
$env:RAY_PROBE_MATRIX = '1'
foreach ($entry in @(
    @{ Mode='dynamic'; Test='ray_valid_clamps_negative_tmin_and_rejects_nan_or_negative_tmax_on_gpu' },
    @{ Mode='zero'; Test='ray_valid_with_constant_zero_tmin_on_gpu' }
)) {
    $mode = $entry.Mode
    $test = 'emit::lower::rayquery::tests::' + $entry.Test
    cargo test --locked -p larp-shader --lib $test -- --exact --nocapture | Tee-Object -FilePath "$mode.txt"
    if ($LASTEXITCODE -ne 0) { throw "GPU test failed" }
    python "$experiment/validity/check.py" "$mode.txt" $mode hardware
    if ($LASTEXITCODE -ne 0) { throw "Readback differed" }
}
```

## Timing

The timestamp experiment emitted shaders from three independent source checkouts and executed them in the same command list on each physical adapter. It used two sessions with 48 measured rounds each, balanced over all six variant orders. NVIDIA was run at wave32, and AMD at wave32 and wave64. Each dispatch checked 16 intervals per thread over 2,048 groups of 128 threads. The readbacks from every lane matched the expected values. [Timing method, per-adapter times and raw records](timing/README.md)

For a new measurement, prepare a separate clean checkout for each of the three commits. From each root, attach the fixture and emit the kernels. Assign a separate absolute target and output directory per checkout.

```powershell
python "$experiment/timing/install.py" .
$env:CARGO_TARGET_DIR = "$runRoot/target-$variant"
$env:RAY_GUARD_EMIT_DIR = "$runRoot/kernels/$variant"
cargo test --locked -p larp-shader --lib emit_guard_kernels -- --ignored --nocapture
```

Use `baseline`, `first`, and `final` as the three variant directory names. Run the timing test from the instrumented final checkout on the desired physical adapter, with vendor `10de` for NVIDIA or `1002` for AMD. The runner checks the selected adapter and supported wave sizes. Use an absolute output directory for each session.

```powershell
$env:RAY_GUARD_BASELINE = "$runRoot/kernels/baseline"
$env:RAY_GUARD_CANDIDATE = "$runRoot/kernels/first"
$env:RAY_GUARD_OPTIMIZED = "$runRoot/kernels/final"
$env:RAY_GUARD_VENDOR = $vendor
$env:RAY_GUARD_GROUPS = '2048'
foreach ($first in @(0, 3)) {
    $env:RAY_GUARD_FIRST = "$first"
    $env:RAY_GUARD_OUTPUT = "$runRoot/results/$vendor-$first"
    cargo test --locked -p larp-shader --lib time_guard_pairs -- --ignored --nocapture
    if ($LASTEXITCODE -ne 0) { throw "Timing test failed" }
}
```

To recompute the published statistics from the included timestamps, run `python timing/summarize-triple.py --third D abd-1 abd-2`.

## Cache scope

`python scope/install.py BASE_CHECKOUT FINAL_CHECKOUT` verifies all 27 global source inputs and installs a focused test in the disposable baseline checkout. From that checkout, run `cargo test --locked -p larp-shader --lib cache_extent_source_delta -- --nocapture`. The test uses the actual baseline and final source digests with the existing rule-key function. All seven identifiers in the ray-query site table changed, and 154 non-site controls retained their keys.

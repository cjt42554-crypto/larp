# FP32 FMad startup calibration for larpcity/larp#4565

The smoke test exercises the production device initializer from commit [2d024bc6](https://github.com/cjt42554-crypto/larp/commit/2d024bc6e2d0391e7f0c959b6b25b77eeec68d92). A fresh process checks the ordinary default, initializes the host through its singleton entrypoint, authenticates the physical DXGI adapter using the live device's LUID, and reads the resulting precision mode. It checks that a repeated initializer call returns the same host. The smoke function is the only addition to the archived source. [Source hashes](results/source-hashes.tsv)

| Runtime | Adapter | Final precision mode | Calibration DXIL observed |
| --- | --- | --- | ---: |
| GE-Proton11-16, VKD3D `020fc944` | AMD `1002:13c0`, RADV 26.2.4 | Precise | 2 |
| GE-Proton11-16, VKD3D `020fc944` | NVIDIA RTX 5060 Laptop `10de:2d59`, 580.178.04 | Ordinary | 0 |
| Official VKD3D-Proton 3.1 `4522cc1` | AMD `1002:13c0`, RADV 26.2.4 | Ordinary | 2 |
| Official VKD3D-Proton 3.1 `4522cc1` | NVIDIA RTX 5060 Laptop `10de:2d59`, 580.178.04 | Ordinary | 0 |

All four runs reused the same smoke executable and GE Wine and DXGI, with separate prefixes for the two D3D12 runtimes. The loader identified the native D3D12Core and each runtime printed its build. Each AMD process submitted the same two calibration containers. GE emitted one `Fma` with `NoContraction` for the marked variant. Stock 3.1 emitted a decorated `FMul` and `FAdd` for it. Both NVIDIA shader dump directories were empty. The four captured SPIR-V modules passed Vulkan 1.3 validation. [Host observations](results/host-observations.tsv) · [DXIL and SPIR-V fingerprints](results/probe-dumps.tsv) · [GE-Proton release](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-16) · [Official VKD3D-Proton 3.1](https://github.com/HansKristian-Work/vkd3d-proton/releases/tag/v3.1)

## Startup cost and timeout

A separate instrumented prototype, based on `0f8ee0a1` plus the dynamic probe emitter, measures worker creation, DXIL emission, PSO creation, GPU completion and CPU readback after the device has been created. Its submitted DXIL hashes match both AMD runs of the production host. Disk shader caches were disabled. Each of nine fresh AMD processes had its own D3D12 device. Their times were 13.25–31.32 ms, median 18.96 ms. The next 23 probes in a separate same-device session took 2.21–4.49 ms, median 3.29 ms. These are probe times from the unoptimized Windows-GNU test build with a synthetic compute dispatch. [Individual probe samples](results/startup-results.tsv) · [Prototype readback words](results/prototype-readbacks.tsv)

With a 100 ms caller deadline, a deliberately delayed generator returned the ordinary choice after 100.29 ms. An independent test submitted the real diagnostic behind a test-only queue fence. Startup returned the ordinary choice after 100.35 ms. After a test thread released the fence, the worker finished the readback and retired the GPU objects after 262.14 ms. The cleanup follows the D3D12 fence completion contract. [Timeout observations](results/watchdog.tsv) · [D3D12 fence documentation](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12fence-seteventoncompletion)

## Reproduce

Use an x86-64 Linux machine with physical GPUs, Python 3.12 or newer, Git, a Windows-GNU Rust toolchain, MinGW C/C++ and Vulkan SDK tools. Fetch the two pinned Larp commits into a local clone of the fork. Run the commands from this package directory. Substitute absolute tool and repository paths. The release archive's SHA-256 is verified by the prefix setup script.

```sh
pkg="$PWD"
scratch="$(mktemp -d)"
repo=/path/to/larp
proton=/path/to/GE-Proton11-16/files
stock_archive=/path/to/vkd3d-proton-3.1.tar.zst

bash "$pkg/prepare-prefixes.sh" "$proton" "$stock_archive" "$scratch/prefixes"
python3 "$pkg/prepare.py" host "$repo" "$scratch/source"
export CARGO_TARGET_DIR="$scratch/target"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CARGO_PROFILE_TEST_DEBUG=0
export DXC=/path/to/dxc
cargo +1.99.1 test --manifest-path "$scratch/source/Cargo.toml" --locked \
  --target x86_64-pc-windows-gnu -p larp-gpu --lib --no-run --message-format=json > "$scratch/build.json"
exe="$(jq -r 'select(.reason == "compiler-artifact" and .target.name == "larp_gpu" and .profile.test and .executable).executable' "$scratch/build.json")"

mkdir "$scratch/executable" "$scratch/runs"
install -m 755 "$exe" "$scratch/executable/larp.exe"
install -m 644 "$proton/lib/vkd3d/x86_64-windows/"libvkd3d-*.dll "$scratch/executable"
for dll in libstdc++-6.dll libgcc_s_seh-1.dll libwinpthread-1.dll; do
  install -m 644 "$(x86_64-w64-mingw32-g++ -print-file-name="$dll")" "$scratch/executable"
done

for stack in ge stock; do
  if [ "$stack" = ge ]; then amd_expected=1; else amd_expected=0; fi
  bash "$pkg/run-smoke.sh" host "$proton/bin/wine" "$scratch/prefixes/prefix-$stack" \
    /usr/share/vulkan/icd.d/radeon_icd.json "$scratch/executable/larp.exe" \
    "$scratch/runs/$stack-radeon" 1002:13c0 "$amd_expected"
  bash "$pkg/run-smoke.sh" host "$proton/bin/wine" "$scratch/prefixes/prefix-$stack" \
    /usr/share/vulkan/icd.d/nvidia_icd.json "$scratch/executable/larp.exe" \
    "$scratch/runs/$stack-nvidia" 10de:2d59 0
done
python3 "$pkg/check-smokes.py" "$scratch/runs" "$scratch/check"
python3 "$pkg/prototype/verify_cases.py"
```

For the timed prototype, prepare a second checkout with `prepare.py timing`. Use a fresh `CARGO_TARGET_DIR` and the same Windows-GNU compilation command. Pass `timing` to `run-smoke.sh` with the AMD ICD and the GE prefix. Its optional `ITERATIONS` argument controls same-device probes. Pass `24` to capture one first probe and 23 repeats, or pass `1 1` to run both timeout cases. Run nine separate processes with `ITERATIONS=1` for the cold measurements. The exact assembler inputs and their independent rational reference are in [the prototype inputs](prototype/cases.tsv).

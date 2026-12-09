# Physical D3D12 MED3 timestamp experiment

Each dispatch runs one of two compute programs containing 32 GFX10 `V_MED3_F32` instructions with runtime inputs and explicit guest IEEE on. The throughput program varies all three operands per instruction without feeding one median into the next. The dependent program XORs the low 16 result bits into the second operand of the next median. The finite profile uses normal inputs. The signaling-NaN profile feeds a varying third-operand signaling NaN to lane 0 of each 32-lane input period. Each program writes three XOR checksums and the last median as raw 32-bit words. [Assembler and independent arithmetic model](kernels.py) · [Production translation and timing fixture](med3_timing.rs)

The test builds both D3D12 pipelines before measuring. Each of the four workloads dispatches 65,536 lanes, with 12 warm-up pairs followed by 48 recorded pairs. Each pair alternates order. Two D3D12 direct-queue timestamps bracket each `Dispatch`. Pipeline selection and the inter-dispatch UAV barrier happen outside those timestamps. Separate post-timing dispatches use a sentinel reset and verify every result word for each variant. The raw data include queue ticks, adapter flags, wave capabilities, reported lane counts, frequencies and driver versions. The Radeon run used guest wave64 and a 100 MHz queue clock. The NVIDIA run used guest wave32 and a 1 GHz queue clock. Both used GE-Proton11-16 with VKD3D-Proton `020fc9441762f67+`. [Raw timestamp tables](timestamps/) · [Console observations](console-observations.tsv) · [Wine DLL hashes](runtime-dlls.sha256)

| Main run | Radeon `1002:13c0` paired median change | NVIDIA `10de:2d59` paired median change |
| --- | ---: | ---: |
| Throughput, finite | +66.314% | +77.108% |
| Throughput, signaling NaN | +66.242% | +77.419% |
| Dependent, finite | +62.909% | +77.264% |
| Dependent, signaling NaN | +62.879% | +77.264% |

The reversed-order NVIDIA repeat gives +77.108% to +77.419%. The separate Radeon diagnostics session gave +62.856% to +66.294% with `RADV_DEBUG=shaders`. The median change is the median of `100 × (candidate_ticks / base_ticks − 1)` across pairs. The summary includes each side's median time and the empirical P10 and P90 of the paired changes. Results characterize those two synthetic dispatch shapes, selected drivers, and measured queue clocks. The experiment uses mask 0, explicit IEEE on, and three dynamic operands. [All runs and spread](summary.tsv)

## Confirm the exact shaders under test

The timing device submitted the baseline shaders emitted from `9e67deae61b30935407fdf248085f8a98af71c78` and candidate shaders emitted from that base with the frozen patch. A separate source checkout at each exact revision, baseline `9e67deae61b30935407fdf248085f8a98af71c78` and candidate `fa1f26aed04d583bda40569ad671839b5c8ba22e`, regenerated the same eight distinct DXIL containers actually submitted, plus eight IEEE-off control emissions. Each replayed container matched its original byte-for-byte and passed Microsoft DXV 1.10.2611.19. The eight on and eight off binding records were compared byte-for-byte too. The runtime fixture checks the bound DXIL's expected resource metadata against its base and candidate emission records before creating the pipelines. The finite and signaling-NaN profiles use the same DXIL per shape and vary only the root constants. [Replayed DXIL and binding fingerprints](emissions.tsv) · [Actual VKD3D captures](timed-dumps.tsv) · [Guest code fingerprints](guest-signatures.tsv)

The [readback hashes](readback-checks.tsv) cover all 32 full buffers from the four sessions, four workloads and two variants. Each full buffer was checked against its recorded 32-lane period. The audit regenerates the expected period independently and reconstructs each original SHA-256 from the [observed words](readback-lanes.tsv).

## Reproduce

Run `python3 -B audit.py` in this directory to regenerate the summary and verify the saved readings. For a fresh replay, make a scratch copy of this directory. Keep the sibling `physical/with-omod.patch.b64` available if building the original frozen patch variant.

Use Bash, Git, Python 3.10 or newer, Clang with AMDGPU assembly support (recorded version 21.1.8), Rust 1.99.1 with `x86_64-pc-windows-gnu`, a MinGW-w64 POSIX toolchain, and Wine with an initialized prefix. For timing, install VKD3D-Proton and a DXGI implementation in that prefix. The fixture checks the stated adapter PCI IDs and maximum wave widths. Set the linker and runtime library options appropriate to your installed Rust target and MinGW. The following example uses the GNU POSIX compiler with a static MinGW runtime. If the Rust sysroot is separate, include its `--sysroot` option in `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS`.

```bash
git clone https://github.com/larpcity/larp.git /path/to/larp
git -C /path/to/larp fetch https://github.com/cjt42554-crypto/larp.git fa1f26aed04d583bda40569ad671839b5c8ba22e
export RUSTUP_TOOLCHAIN=1.99.1
rustup target add x86_64-pc-windows-gnu
export CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$(command -v x86_64-w64-mingw32-gcc-posix)"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu="$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"
export CXX_x86_64_pc_windows_gnu="$(command -v x86_64-w64-mingw32-g++-posix)"
export AR_x86_64_pc_windows_gnu="$(command -v x86_64-w64-mingw32-ar)"
export MED3_WINE=/path/to/wine
export MED3_WINEPREFIX=/path/to/initialized-wine-prefix

python3 -B kernels.py guest --clang clang-21
for revision in base committed; do
    bash build.sh /path/to/larp "$revision"
    for vendor in radeon nvidia; do
        bash run.sh emit "$vendor" "$revision"
    done
done
python3 -B audit.py --replay . --dxv /path/to/dxv

MED3_ICD=/path/to/radeon_icd.json bash run.sh measure radeon main 0
MED3_ICD=/path/to/nvidia_icd.json bash run.sh measure nvidia main 0
MED3_ICD=/path/to/nvidia_icd.json bash run.sh measure nvidia repeat 1
MED3_ICD=/path/to/radeon_icd.json MED3_RADV_ISA=1 bash run.sh measure radeon isa 1
```

Use `bash build.sh /path/to/larp frozen` and `bash run.sh emit <vendor> frozen` to check the original patch directly. For a hardware run of that variant set `MED3_TIMING_CANDIDATE=frozen` and choose a fresh run label. The replay produces its own artifacts under the scratch directory.

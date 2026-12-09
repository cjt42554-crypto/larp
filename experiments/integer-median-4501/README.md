# PR #4501 integer median hardware validation

## Provenance and readback

| Comparison | Source revision |
| --- | --- |
| Author’s measured parent | `b82c6f8a8f2347ceaf66d141c204bed23933912f` |
| Exact PR head | `6655493c0085ad10fa57f6841ca4bb164cbf646a` |

The parent, PR target `1bbec0a4`, and checked `main` `1243a7b0` share the
`larp-shader` tree `3cad7ff9399da90bce8f930bb61dcc0583a64bc5`. Builds
used separate Cargo targets and Rust 1.99.1 Windows GNU. Each physical
GPU used its own ICD under GE-Proton11-16 and VKD3D-Proton `020fc9441762f67+`.

| D3D12 adapter | Driver | D3D12 wave capability | PR’s own tests | Independent matrix per revision |
| --- | --- | --- | ---: | ---: |
| AMD RADV RAPHAEL_MENDOCINO `1002:13c0` | Mesa 26.2.4 | 32–64 | 2 passed | 9,920 / 9,920 |
| NVIDIA RTX 5060 Laptop GPU `10de:2d59` | 580.178.04 | 32 | 2 passed | 9,920 / 9,920 |

The matrix verified the DXGI adapter by LUID with flags `0x0`. DXVK
logged hardware fallback on the PR suite’s WARP request. Guest mode
varied between wave32 and wave64 with the host’s default wave width.
[PR #4501](https://github.com/larpcity/larp/pull/4501),
[related issue #4272](https://github.com/larpcity/larp/issues/4272).

## Coverage

The production emitter translated 124 synthetic shaders with 80 cases
each. The cases cover signed and unsigned extrema, ties, operand
positions, equal or reversed bounds, and value transitions at 8, 16,
24 and 31 bits. Each extra wide constant uses a `v_mov_b32` literal in
its own instruction, keeping the VOP3 median to at most one literal.
An independent Rust sort supplies each expected result. Every readback
matched, and the four transcripts were byte-identical. [Checksums](checksums.txt).

DXIL matched across adapter runs per revision. The PR changed 104 of
124 shaders, with total bytes 312,432 → 309,480 (96 smaller, 20 the
same size, 8 larger by 4 bytes). Microsoft `dxv` validated 96 unique
containers. A representative wide-bound clamp replaces four median
compare/select pairs with two signed or unsigned min/max intrinsics.
The distinction persists in VKD3D-Proton’s emitted SPIR-V. The results
cover synthetic readback and static code size. [Base DXIL hashes](dxil-base.sha256),
[head DXIL hashes](dxil-head.sha256).

## Replay

Use Python 3.12+ and a local Larp git repository containing both pinned
commits. `python prepare.py <larp-repo> <new-scratch-directory>` stages
the fixture in each snapshot. On native Windows, run the following in
each snapshot with a distinct Cargo target directory. Set the vendor
to `10de` for the NVIDIA case or `1002` for the AMD case.

```powershell
$env:CARGO_TARGET_DIR = Join-Path $PWD "target-median"
$env:INT_MEDIAN_OUTPUT = Join-Path $PWD "median-results"
$env:INT_MEDIAN_MODE = "matrix"
$env:INT_MEDIAN_VENDOR = "1002"
cargo test --locked -p larp-shader --lib probe_median_matrix -- --ignored --nocapture --test-threads=1
```

To repeat the GE-Proton run, build the Windows GNU test binary with the
same Cargo selection flags and `--target x86_64-pc-windows-gnu --no-run`.
Launch that binary in a DXVK/VKD3D-Proton prefix with the indicated
`INT_MEDIAN_*` settings, one `VK_DRIVER_FILES` ICD, and arguments
`probe_median_matrix --ignored --nocapture --test-threads=1`.

[Full readback table](readback.tsv) contains the inputs, expected median and observed median for each of the 9,920 cases. The four original device/revision tables have the same SHA-256.

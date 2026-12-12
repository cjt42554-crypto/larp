# PR #3249 point-sampling view probe

On both tested devices, changing static zero-LOD point sampling from
`SampleLevel` to `TextureLoad` changed the result when the synthetic
SRV had a nonzero `ResourceMinLODClamp`. With only
`MostDetailedMip` set, both instructions read the first mip in the
view. The synthetic descriptors model these two SRV fields as
separate settings. [D3D12_TEX2D_SRV documentation](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ns-d3d12-d3d12_tex2d_srv)

The production default in this PR enables point loads on NVIDIA under
Wine. This experiment forces the switch both ways on each card. The
Radeon load results are a diagnostic. There is no observation here that
a game actually binds a plain 2D view with this clamp.

## Probe

`direct` used PR head `feee14507401eaed1a9aec36aacb9fc57df4a24f`.
`first` used the trial merge with main at
`55d0a172cf4cbce055bab60d29add08e7500755a`, tree `358bd7d0`.
That run also forced the #4426 coordinate-bias lowering for synthetic
shaders marked `listed=1`. Each device produced 11,940 labels for
`direct` and 23,880 for `first`. The unlisted labels matched between
the two revisions on each device.

The fixture binds an 80-wide R32_FLOAT texture with three mips. It
uses a synthetic sampler word `w2 = 1 << 26` and encodes each texel
as `65536 * (resource_mip + 1) + x`. Each case contains 80 centers,
two exterior coordinates, and 316 edge coordinates. For the latter,
the four offsets below each integer boundary are 1/1024, 1/560,
1/480, and 1/256 of a base-mip texel.

Both runs used GE-Proton11-16 with VKD3D-Proton `020fc9441762f67`.
The adapters were Radeon `1002:13c0` with RADV 26.2.4 and NVIDIA
GeForce RTX 5060 Laptop GPU `10de:2d59` with driver 620.73.04.

## Results

These outcomes held on both adapters for LZ and literal-zero LOD.

| View settings | `SampleLevel`, loads disabled | `TextureLoad`, loads enabled |
| --- | --- | --- |
| `MostDetailedMip=0`, clamp 0 | Resource mip 0 | Resource mip 0 |
| `MostDetailedMip=1` or `2`, clamp 0 | Resource mip 1 or 2 | Same mip. All 80 centers and both exterior labels match. |
| `MostDetailedMip=0`, clamp 1 or 2 | Resource mip 1 or 2 | Exact zero on all 398 coordinates per view. |

The dynamic-LOD control reads its LOD from input component 2 and
uses `SampleLevel` with either switch setting. The supplied LOD
was zero. All 11,940 paired dynamic results matched, including both
clamped views.

On the default view, LZ and literal-zero LOD gave the following
edge results. Counts in parentheses give the number of right-hand
texels selected at each offset in the order above, out of 79 per
offset. The left and right texels belong to the same mip.

| Adapter and lowering | `SampleLevel` right-hand counts | `TextureLoad` right-hand counts | Different labels out of 316 |
| --- | --- | --- | ---: |
| Radeon, unlisted | (79, 79, 0, 0) | (0, 0, 0, 0) | 158 |
| Radeon, listed | (79, 79, 79, 56) | (79, 79, 0, 0) | 135 |
| NVIDIA, unlisted | (0, 0, 0, 0) | (0, 0, 0, 0) | 0 |
| NVIDIA, listed | (79, 79, 0, 0) | (79, 79, 0, 0) | 0 |

These edge results describe the tested translation and driver
stacks. The fixture supplies its own SRVs. Applying the clamp
finding to production requires observing which SRV is actually
bound to the optimized shader.

## Verify the capture

Run the standard-library Python verifier against the directories
produced by the probe.

```sh
python3 summarize.py path/to/capture --out reproduced
cmp evidence.tsv reproduced/evidence.tsv
cmp capture-sha256.tsv reproduced/capture-sha256.tsv
cmp shader-sha256.tsv reproduced/shader-sha256.tsv
```

The verifier reconstructs each input bit pattern and checks its
mip and texel label, pairing every coordinate across the switch.
It checks 36 stored DXIL validation receipts and inspects the
texture instruction, LOD operand, and dimension queries. The SHA-256
of each named DXIL matches a runtime dump on each device. The two
devices received byte-identical DXIL for each configuration. Their
corresponding SPIR-V fingerprints differ.

`evidence.tsv` summarizes all 90 view, shader, and device pairs.
The two SHA-256 tables record the original captures and shader dumps.

## Build and run the physical test

Use an isolated directory, Python 3.10+, Bash, Git with merge-tree and
zdiff3 support, GNU tar, Rust 1.100.1 with the Windows GNU target, its
linker, DXC/DXV 1.10 and a local clone containing the two revisions.
`integrate.py` resolves the five conflicts from a temporary index.
It keeps both descriptor tests, the merged imports, both cache
settings, both manifest settings and the image helper. It does not
change any branch or checkout. The build requires the recorded trial
tree before it adds an ignored test and its texture upload fixture.
The earlier PR head gets the same texture data in its older test
harness. Both arms use their own production emitters.

```bash
export LARP_REPO=/path/to/larp
export POINT_WORK=/path/to/empty-directory
export DXC=/path/to/dxc DXV=/path/to/dxv
export POINT_WINE=/path/to/wine POINT_PREFIX=/path/to/isolated-prefix
bash build.sh
bash run.sh radeon
bash run.sh nvidia
python3 -B summarize.py "$POINT_WORK/capture" --out "$POINT_WORK/summary"
```

Use a dedicated Wine prefix with DXVK and VKD3D-Proton. The launcher
uses Xvfb and checks the PCI IDs listed above. Override `POINT_ICD` per
invocation for a different ICD manifest path. A new work directory
prevents mixing outputs. A clean rebuild and repeat of these commands
gave identical view labels and identical tables of capture and shader
hashes on this machine.

## Library controls

[Recorded test counts and control failures](library.tsv) are separate
from the dedicated readback. The exact PR source with the ignored
probe attached passed 135 shader tests on NVIDIA. On Radeon the MED3
signed-zero permutation test failed. It failed again at the unmodified
parent `f9d8aeef`. The trial merge had one NVIDIA failure and four Radeon
failures. All were also reproduced at unmodified main `55d0a172` with
the same focused filters. The common failure is the CPU FMA reference
for a normalized quotient. The three additional Radeon failures involve
wave counts, legacy multiply and an existing point-edge fixture. The
unmodified references were run only for the failing filters. The trial
merge's library runs did not include the extra level probe.

The four focused GPU-library filters on the trial merge passed under
Windows GNU and GE-Proton. They covered the point-load default and
translation key, view clamp detection, blob scoping and the manifest.
The manifest group includes the translation-key test. The checks do not
measure native Windows performance, image quality or frame rates. No
game data, runtime logs or compiled programs are included. AI-assisted.

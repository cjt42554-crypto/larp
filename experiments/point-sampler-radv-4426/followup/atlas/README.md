# Two-dimensional point-sample readbacks

The merged implementation read all **984 of 984** tested `n * (1 / dimension)` corners correctly on each physical GPU. On NVIDIA, removing the adjustment changed at least one axis at 939 corners. Radeon read every corner correctly with either implementation. Its regression becomes visible when a coordinate lies just outside the n.8 cutoff. [Scope of the upstream shader rule](https://github.com/larpcity/larp/blob/7d241d313c2535e1538cb0ab6d183909b0262a72/crates/larp-shader/src/emit/by_hash/rounded_point_samples.rs)

| Coordinate supplied to the listed program | Samples per adapter | Main Radeon disagreements | Main NVIDIA disagreements | Integer candidate disagreements on each |
| --- | ---: | ---: | ---: | ---: |
| `n * (1 / d)` on both axes | 984 | 0 | 0 | 0 |
| Compute group-of-eight origin and local offset separately, then add | 984 | 0 | 0 | 0 |
| Texel centers | 984 | 0 | 0 | 0 |
| Move X down by `1/480` texel, keep Y at its corner | 984 | 969 | 0 | 0 |
| Move Y down by `1/480` texel, keep X at its corner | 984 | 961 | 0 | 0 |
| Move both axes down by `1/480` texel | 984 | 984 | 0 | 0 |

The fixture encodes `x + 256*y + 262144*mip` in each texel of an R32_FLOAT texture. A wrong axis or mip can be identified directly from the returned number. It covers three non-square resources (160×96, 192×80 and 157×93) and five mip levels on each. The first two widths come from the documented 1280- and 1536-wide shadow atlases divided by eight. The heights, the third resource and the input patterns are authored test data. Every integer X and Y is represented at every level in every class. The table counts pairs whose selected texel differs in either axis. All variants returned the expected mip. This experiment uses synthetic inputs and provides no scene or pixel measurement from the title.

`prepare.py` adds an ignored hardware fixture to the upstream test harness on `7d241d313c2535e1538cb0ab6d183909b0262a72`. The shader is a synthetic guest `image_sample_l` translated by Larp on both paths. The test selects the same program rule as the existing checked-in regression. It supplies the binary32 inputs as root constants and samples through an immediate point/clamp sampler. The `plain` outputs are bit-identical between the two builds on each adapter. The CPU verifier decodes every input exactly as a fraction, quantizes to the nearest-even multiple of `1/256` and checks both axes and the mip against the encoded result.

## Reproduce

Run the verifier in this directory against the saved raw results.

```sh
python3 verify.py results/{radeon,nvidia}/{main,exact}.tsv
```

To regenerate the main fixture, give the preparation script a clone containing the pinned commit. Build the resulting workspace with a Rust toolchain and linker for the Windows target and note the path to the `larp_shader` test executable. For the exact run, prepare another directory and apply `../portable/portable-coordinate.patch` to it before building. The production lowering file in this snapshot and in the arithmetic fixture's `e04f8f0a` snapshot has the identical git blob `57bfaa88454ef1a68a537d6e4ae13d42f02be193`.

```sh
python3 prepare.py /path/to/larp /tmp/atlas-main
python3 prepare.py /path/to/larp /tmp/atlas-exact
git -C /tmp/atlas-exact apply --unidiff-zero "$PWD/../portable/portable-coordinate.patch"
(cd /tmp/atlas-main && cargo +1.100.1 test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run)
(cd /tmp/atlas-exact && cargo +1.100.1 test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run)
WINEPREFIX=/path/to/prefix VK_DRIVER_FILES=/path/to/radeon_icd.json \
    ATLAS_WINE=/path/to/wine bash run-physical.sh /path/to/test.exe ./repeat/radeon/main.tsv 1002:13c0
```

The reported physical devices were PCI `1002:13c0` with RADV 26.2.4 and PCI `10de:2d59` with NVIDIA 620.73.04. Both used GE-Proton11-16, DXVK `a541938e36e0587`, and vkd3d-proton `020fc9441762f67`. Each test checks the adapter's PCI ID and software flag before sampling. [Original cutoffs and native PC RDNA2 comparison](../../README.md)

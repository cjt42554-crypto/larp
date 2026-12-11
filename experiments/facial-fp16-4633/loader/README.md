# Which replacement the Larp loader selects

At `ddf82b36`, the facial `CS_FormulaOperation` file is selected through the ordinary translated-host interface with both the NVIDIA flag on and off. Both heap sizes select their own compiled DXIL. Removing the two new `.interface` files leaves the selected facial DXIL byte-for-byte identical in each configuration. Those sidecars belong to the separate `CS_TransmissionVolumetrics` and `CS_TransmissionVolumetricsSubmerged` programs. [Loader on the measured revision](https://github.com/larpcity/larp/blob/ddf82b36f84396e828125c4bc4c49011db2ec363/crates/larp-gpu/src/shader_replace.rs) · [Sidecar for the submerged shader on #349](https://github.com/larpcity/larp/pull/349)

| Package under test | Formula replacement with a translated interface | Water fallback, `6871…` | Submerged fallback, `926c…` |
| --- | --- | --- | --- |
| #4633 with its two sidecars | Selected | Six static samplers | Six static samplers |
| Same three DXIL files, sidecars omitted | Selected | Unavailable | Unavailable |
| Same three DXIL files, only the #349 sidecar | Selected | Unavailable | Six static samplers |
| `LARP_SHADER_REPLACE=0` | Original DXIL retained | Unavailable | Unavailable |

`prepare.py` builds all three actual replacement shaders with DXC 1.10.2611.19 using the project's build flags, for the 1,000,000- and 2,097,152-descriptor layouts. All six containers passed DXV. The six sampler declarations in the submerged sidecars from #4633 and #349 are identical, including comparison sampling at register `s4`. [Built container sizes and SHA-256](containers.tsv)

Each of 16 fresh Windows processes opens one package with `shader_replace::open`, applies the formula replacement to a synthetic compatible `HostShader`, and exercises `without_translation` followed by `apply` for both water programs using a synthetic two-table layout. The test checks the selected file path and every DXIL byte. It also checks `t252`, `t253`, all six sampler slots, and the comparison flag. A compiled empty shader supplies the original DXIL control for the disabled case. The fixture configures the driver's NVIDIA flag directly and exercises the actual loader on the CPU. It does not submit shaders to a GPU. [All 48 selections](routing.tsv)

## Verify and replay

```sh
python3 -B verify.py routing.tsv
```

Start with a Git checkout containing PR #4633 head `ddf82b36f84396e828125c4bc4c49011db2ec363` and PR #349 head `ed197a60a82fd66a9fe5124c0994af21573d09c1`. Run the preparation script with the DXC and DXV executables installed. Build the one crate for Windows and pass the resulting test executable to the runner. On Windows, omit `--wine` and use native paths. On Linux, supply a Wine prefix. The loader test runs without a physical GPU.

```sh
python3 -B prepare.py /path/to/larp ./source ./packages --dxc /path/to/dxc --dxv /path/to/dxv
(cd source && cargo +1.100.1 test --locked --target x86_64-pc-windows-gnu -p larp-gpu --lib --no-run)
WINEPREFIX=/path/to/prefix python3 -B run.py /path/to/larp_gpu-test.exe ./packages ./results --wine /path/to/wine
python3 -B verify.py ./results/routing.tsv
```

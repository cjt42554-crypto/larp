# Independent checks of DXIL handle hoisting

Larp #4534 at `cc98dd3e20e52b4d59e089b989d2a3f217254a03` was tested against the same binary with hoisting disabled. `LARP_SHADER_OPT=127` leaves HOIST off and `255` enables it. The fixtures are authored compute programs. [PR #4534](https://github.com/larpcity/larp/pull/4534)

## CPU translation and DXIL validation

| Fixture family | Exact-head comparison | Warm CPU time change |
| --- | --- | ---: |
| Direct emitter, uniform two-branch lookup | 2 → 1 heap calls. The common calculation moves before the branch. 2,468 → 2,420 bytes. | +14.2% to +14.5% |
| Direct emitter, non-uniform two-branch control | Two explicitly non-uniform calls remain below the branch. Container bytes match. | 0.0% to +0.6% |
| Direct emitter, counted and mixed loops | The invariant call leaves the loop. The iteration-dependent and non-uniform calls in the mixed loop stay. Container sizes stay the same. | +11.8% to +13.0% |
| Direct emitter, eight-tap two-branch lookup | 2 → 1 heap calls. The containers shrink by 40 bytes. | +11.2% to +12.2% |
| Production GFX10 translation, scalar branch, counted loop and eight stores per arm | On and off are byte-identical in all six shape/wave pairs. The containers are 2,688, 2,484 and 3,432 bytes respectively. | +4.6% to +10.2% |

Microsoft DXIL validation passed for all **32** normal CPU artifacts, comprising 20 direct-emitter containers and 12 from the production GFX10 entry path. In the three GFX10 shapes, the heap index depends on an actual root SRV table read from `SLOT_TABLES` (`t252, space1`). That read is outside HOIST's index whitelist. This accounts for the retained placements in these examples. [Index whitelist](https://github.com/larpcity/larp/blob/cc98dd3e20e52b4d59e089b989d2a3f217254a03/crates/larp-shader/src/emit/bitcode/opt.rs#L959-L997)

Timings are from an AMD Ryzen 9 9955HX with affinity to logical CPU 31. Each shape and wave size used eight pairs of fresh processes in alternating on/off order. “First” is the first in-process construction through completed container serialization. It excludes process startup. “Warm” is the average of 256 fresh constructions in that same process immediately afterward. Table deltas are medians of the paired percentage differences. The direct-emitter family enters at `Shader`; the GFX10 family includes decode, structure, resource tracking, I/O analysis and emission. DXIL validation and driver compilation are outside the timing interval. The GFX10 first-call paired deltas span −3.7% to +5.4%; the four moving emitter fixtures span +11.7% to +15.8%.

The [raw emitter timing rows](results/emitter/timings.tsv), [raw GFX10 timing rows](results/native/timings.tsv) and [paired summary](results/cpu-summary.tsv) retain the observed data. The validation logs are [emitter](results/emitter/validation.tsv) and [GFX10](results/native/validation.tsv). #782 reported roughly 0.39% isolated HOIST byte reduction on its 26,084-program corpus at older head `0cd04ac5`. That corpus report measured validation and size. The present eight shapes provide exact-head CPU measurements on small synthetic inputs. [#782 per-pass measurements](https://github.com/larpcity/larp/pull/782#issuecomment-7479369976)

We also replayed 17 existing shader-emission tests from the repository, including descriptor joins, mesh uniformity and heap atomics. Each mask produced 61 shader outputs, with 31 unique containers totaling 85,168 bytes per mask. Only two containers differed, both from typed UAV annotations moving before the branch in the existing atomic-add and compare-exchange fixtures. Container sizes stayed the same, and Microsoft DXV accepted all 33 distinct containers from the combined runs. [Paired outputs, static instruction locations and reproduction](suite/README.md)

## Hardware readbacks

The five ordinary emitter cases were read back on physical AMD and NVIDIA adapters via D3D12 on Wine/vkd3d-proton. Comparisons against independent CPU expectations passed for **26,880 dwords on AMD and 8,960 on NVIDIA**, including sentinels for unwritten outputs and separate counted-loop groups with zero to three trips. A separate branch-local uniformity control also passed all 64 combined on/off dword checks per adapter. The result covers the tested implementations and descriptors. The GFX10 cases above were checked through CPU translation and DXIL validation. [Hardware commands, source, readbacks and hashes](hardware/README.md)

## Reproduce

Run this command in the package directory with Linux Rust, Python 3 and Microsoft's `dxc` and `dxv` on `PATH`.

```bash
bash reproduce-cpu.sh fresh-cpu-results
```

Set `LARP_SOURCE` to a local checkout containing base commit `1243a7b09f00129114726d15fea8db49b944b666` to use it as the base archive. By default the script fetches the public archive. It verifies the exact #4534 implementations and lockfile against `source-sha256.txt`, adds the two fixture binaries in a temporary checkout, and emits both masks for wave32 and wave64. The measured build used Rust 1.99.1 and Microsoft DXC 1.10.2611.19. The same run writes the raw timings, validation diagnostics and disassembly. Set `HOIST_AUDIT_CPU` to select a specific available logical CPU if needed.

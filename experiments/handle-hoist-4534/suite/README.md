# Existing GFX10 shader fixtures with handle hoisting enabled

On exact PR head `cc98dd3e20e52b4d59e089b989d2a3f217254a03`, all 17 selected `emit::buffer_tests::gpu` tests passed with both optimizer masks. The fixtures cover descriptor joins and retries, compute and mesh uniformity, typed UAV formats, atomics and scoped-lowering reachability.

| LARP_SHADER_OPT | Returned containers | Unique containers | Total bytes | Unique bytes | Finished outputs with a handle relocation |
| --- | ---: | ---: | ---: | ---: | ---: |
| 127 | 61 | 31 | 164,168 | 85,168 | 0 |
| 255 | 61 | 31 | 164,168 | 85,168 | 2 |

Of the 61 corresponding outputs, 59 matched byte for byte. The two changed outputs are the existing heap-backed atomic-add and compare-exchange variants. Mask 255 moved two heap handle instructions during optimization for each of those variants. After subsequent reuse and cleanup, the final DXIL has two heap handle calls and eight annotation calls in each mode. The unsigned and signed UAV annotations appear before their branch when hoisting is on. Both container sizes remain 3,020 and 3,036 bytes respectively. Microsoft DXV 1.10.2611.19 accepted all 33 unique outputs across both masks. [Paired capture table](pairs.tsv) · [Validator results](validation.tsv)

The test-only observer writes the final shader returned by the existing compute and mesh helpers. The original test assertions still run. A counter records actual relocations of `createHandleFromHeap` in the corresponding `Shader::finish` call. Every captured final in this set had a single finish attempt. The same Windows GNU test executable and existing fixtures ran under Wine with one test per process, which fixes the mask for that process. These measurements cover generated shader containers and DXIL validation. [Final instruction counts and block locations](layout.tsv)

## Re-run

From this directory, pass a local Git checkout containing the exact PR commit to `prepare.py`. It installs the observer in a new `src` scratch directory. Record Cargo's JSON lines while building the Windows GNU shader library test executable without running it.

    python3 prepare.py PATH_TO_GIT_CHECKOUT
    cd src
    cargo test --locked -p larp-shader --lib --target x86_64-pc-windows-gnu --no-run --message-format=json > ../build.json
    cd ..
    python3 run.py PATH_TO_WINE PATH_TO_CONFIGURED_PREFIX PATH_TO_DXV
    python3 summarize.py
    python3 layout.py PATH_TO_DXC

Use a fresh experiment directory for each replay. `tests.txt` lists the exact test functions in run order. The runner pairs each test and its emission order, deduplicates complete DXIL containers by SHA-256, and validates the union.

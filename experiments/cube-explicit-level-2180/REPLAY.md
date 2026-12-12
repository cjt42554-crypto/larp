# Reproduce the cube sample regression

## Check the tables

Run these from the experiment directory with Python assertions enabled.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B collect.py
python3 -B descriptor/check_ranges.py /path/to/larp | cmp - descriptor/cases.tsv
```

The first Python command checks the recorded 64 readbacks against a fixed four-value oracle. It traces the explicit mip operand in each captured instruction sequence and compares parent and fixed container hashes. The second checks the separate descriptor model against the two pinned Git revisions.

## Run the emitter cases

Use a disposable export of the PR head for each configuration. The one-file [fix with tests](explicit-level-and-tests.patch) and the [native Linux guard](native-guard.patch) are independent. The following Linux commands show the passing case. For the expected test failure, substitute `level-contract.patch` for `explicit-level-and-tests.patch`. For the original link check, use a clean export with neither patch.

```sh
repo=/path/to/larp
bundle="$PWD"
testdir=$(mktemp -d)
git -C "$repo" archive 203963dfa70f12c572f8b3c379b07d60209b25fb | tar -xf - -C "$testdir"
git -C "$testdir" apply --whitespace=error-all "$bundle/native-guard.patch"
git -C "$testdir" apply --whitespace=error-all "$bundle/explicit-level-and-tests.patch"
(cd "$testdir" && cargo +1.100.1 test --locked --no-default-features -p larp-shader --lib -- --test-threads=1)
```

In a Windows build use the ordinary features and pass `emit::lower::image_tests::` as a libtest filter. The cases force both fallback settings in the emitter. They require no D3D12 adapter.

## Run the GPU readback

Use the pinned commit and apply the indicated patches in the stated order. The [build table](evidence/builds.tsv) gives the full source pins, file hashes and optional Windows binary hashes.

| Arm | Pin | Patches for the ordinary GPU test | Optional final layer |
| --- | --- | --- | --- |
| base | `0a1635a746cadb8a1ea15ed93be82703ea229801` | `head-cube-test.patch` | `head-capture.patch` |
| head | `203963dfa70f12c572f8b3c379b07d60209b25fb` | `head-cube-test.patch` | `head-capture.patch` |
| keep | `203963dfa70f12c572f8b3c379b07d60209b25fb` | `explicit-level.patch` then `head-cube-test.patch` | `head-capture.patch` |
| main | `6bf24d1fb2da9621ddd9af4710727e5f2d2781ae` | `tip-cube-test.patch` | `tip-capture.patch` |

Run the test with the filter below on an SM 6.6 adapter. The observed red result requires the PR's Wine host path. A message saying the cube test was skipped gives no hardware evidence. A completed run executes two cases, one for each guest wave mode.

```text
cargo test --locked -p larp-shader --lib -- --ignored --test-threads=1 --nocapture emit::buffer_tests::gpu::cube_view_relative_lod_
```

On Linux use `cargo +1.100.1 test --locked --lib -p larp-shader --target x86_64-pc-windows-gnu --no-run` with a MinGW linker. The recorded builds disabled incremental compilation and test debug info. Use a separate Cargo target directory for each export. Pass the arguments after the separator directly to the resulting executable under Wine. The measured environment used Xvfb, adapter-specific Vulkan ICD selection and an initialized disposable GE-Proton11-16 prefix with VKD3D-Proton.

For the capture variants, retain the combined stdout and stderr under `<card>-<arm>-trace.log`. The collector uses card labels `radeon` and `nvidia` and verifies the device text for the two recorded adapters. Update the identification checks for different hardware. A standalone DXC and DXV are required to reconstruct these tables. The collector reads the logged synthetic DXIL from a temporary file, validates it, inspects the disassembly and retains its code digest and the operand path.

```sh
python3 -B collect.py --logs /path/to/test-logs --out /path/to/new-tables --dxc /path/to/dxc --dxv /path/to/dxv
```

Ordinary GPU tests have no external HLSL or DXC dependency. The capture overlays and the two original level-selection checks use distinct harnesses. The one-thread pixel-value checks use the actual host decision. The emitter-only cases exercise the PR's host override in both states.

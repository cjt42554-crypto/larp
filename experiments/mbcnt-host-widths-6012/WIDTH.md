# v_mbcnt host wave width and guest half-wave readback

Source reviewed at trial-merge tree `d57c76ce6e08fbc3d64d3d7b77612bb662e0c0d0`.
The #6012 live test uses guest wave32 for both operations. A one-thread
group makes the low-word result independent of UAV store order. The high-word
dispatch still has 32 threads, all producing 7. Their generated compute
shaders require `WaveSize(32)`. The 64-thread guest wave64 shader in the
same test is used for opcode inspection and optional DXIL validation.

## Where the width comes from

- `crates/larp-shader/src/emit/lower.rs:5470–5505` recognizes `v_mbcnt`
  as sensitive to lane layout and initially picks the native program's
  wave size. `lower.rs:5616–5643` sets the requested width. A guest wave32
  compute shader with `v_mbcnt` therefore requests 32 even on equipment
  supporting 64.
- `crates/larp-gpu/src/host.rs:3646–3663` passes the adapter's maximum
  width or a supported override to the emitter. For the straight-line
  guest wave64 fixture, the compiler keeps 64 on the native-width path.
  The 32-wide path allocates exchange state and forms a 64-lane guest
  wave from two host waves. `lower.rs:8772–8849` reconstructs each guest
  lane with a shared counter and the host's lane index. In native mode,
  that branch is absent and the guest lane is the D3D12 lane index.
- `shader.rs:1217–1221` emits the wave-size metadata at the DXIL entry
  point, and `container.rs:194–196` writes the fixed minimum and maximum
  to PSV0. The adapter's capabilities alone do not show the width of a
  particular shader.
- Pixel and vertex lowering use host lane masks. The wave32 guest
  all-ones case masks its lane index with 31, explicitly handling
  upper lanes in a 64-wide host wave. The compute fixture exercises the
  fixed-width path, while graphics uses the lane mapping in
  `lower.rs:16460–16505`.

## Synthetic test

Apply [mbcnt-width-readback.patch](mbcnt-width-readback.patch) to a checkout
containing the trial merge. The patch only touches the opt-in test module.
`lib.rs:131–143` includes that module in auxiliary sources outside the
translation cache key.

```bash
cargo test -p larp-shader --lib \
  emit::buffer_tests::gpu::mbcnt_readback_distinguishes_host_and_guest_wave_widths \
  -- --exact --ignored --nocapture
```

The test uses the default hardware D3D12 adapter, requires SM 6.6, and checks
each advertised width. For each width it dispatches a separate direct DXIL
shader with 64 threads and fixed `WaveSize`. Every thread stores the host
`WaveGetLaneCount` and raw `WaveGetLaneIndex` at its raw group-thread
address. Sorted readbacks must contain these values.

| Requested host width | Runtime lane count | Runtime raw lane indices |
| ---: | ---: | --- |
| 32 | 32 for every thread | 0–31 twice |
| 64 | 64 for every thread | 0–63 once |

The translated guest program has the same group size. It stores one
four-dword record per guest thread, checks the emitted PSV0 wave width and
checks all 64 records. The combinations are guest32/host32, guest64/host32,
and guest64/host64. Native-width evidence requires the last combination
and the matching host-only control to run. The reported width is the
shader-visible D3D12 execution width.

The guest record stores these operations, using console lane `l`.

| Column | Expected dword |
| --- | --- |
| `v_mbcnt_lo(-1, 5)` | `5 + min(l, 32)` |
| `v_mbcnt_hi(-1, 7)` | `7 + max(l - 32, 0)` |
| `v_mbcnt_hi(-1, v_mbcnt_lo(-1, 0))` | `l` |
| `v_mbcnt_hi(vcc_lo, 11)` | `11 + uint(l > 32 + selected)` |

Here `vcc_lo` contains one bit set by a runtime root constant selecting
guest thread 3 or 19. In a split guest64 wave, every upper-half thread has
a false local comparison. The final column still steps from 11 to 12 at
guest lane 36 or 52, respectively, by using the lower half's ballot as
the high-count instruction's input. Using only the upper half's local
ballot would leave 11 in 28 or 12 upper-half lanes that require 12.
Guest32 stays at 11 in both of its host waves.

The expected records are in [expected.tsv](expected.tsv). Recreate them
with `python3 expected.py`. See the [results and hardware controls](README.md) for the full run.

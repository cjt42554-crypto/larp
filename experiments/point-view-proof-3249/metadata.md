# PR #3249 and the zero-clamp proof

**Keep `SampleLevel` unless the effective SRV's `ResourceMinLODClamp`
is proven zero.** At `feee14507401eaed1a9aec36aacb9fc57df4a24f`, the
existing metadata loses this distinction and the translator has no
compile-time proof for an ordinary 2D texture operand. This conclusion
applies to the clamp condition. The sampler, LOD, coordinate, and host
requirements still govern the separate load-equivalence decision.
[Review](https://github.com/larpcity/larp/pull/3249#pullrequestreview-6311838865)

## What the current shader sees

The load gate calls for a plain normalized 2D texture, an immediate
eligible sampler and a literal-zero LOD. The `Source::Constant`
test applies to the sampler. Its zero `MinLOD` is sampler state,
and `ResourceMinLODClamp` is independent SRV state.
`handle` accepts a constant sampler,
rejects constant resource descriptors, and accepts built root views
as CBVs or raw buffers. Texture handles are resolved through the
heap. The table path reads a host slot number from `SLOT_TABLES`
and the direct path computes one. Selects and control-flow joins
can choose the slot at runtime. A fixed table offset identifies a
binding position whose contents can still change.
[Load gate](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/lower.rs#L13660-L13674) · [Sampler predicate](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/lower.rs#L2447-L2453) · [Handle sources](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/lower.rs#L9514-L9623) · [Heap and table index](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/lower.rs#L10369-L10412)

| Existing metadata | Meaning at this revision |
| --- | --- |
| `SLOT_STRIDES`, `VIEW_INTEGER`, `VIEW_SIGNED` | Buffer element width and integer class. A texture produces zero through `view_stride` and `view_kind`. The current reader only accepts a loaded `ResourceHeap` descriptor. |
| `SLOT_SHIFTS` | Raw-buffer byte corrections and the RT structure marker. A normal texture SRV produces zero regardless of its clamp. The existing reader resolves both table and heap views. |
| `SLOT_TABLES`, `slot_views` | Runtime slots and which table words to treat as slots. The tagged constant/raw-byte entries encode memory location. |
| `GetDimensions` | Per-view dimensions and level count. The load path already queries mip zero, and the result contains no clamp scalar or documented zero-clamp witness. |

[Binding layout](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/shader.rs#L23-L110) · [Stride writer](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L197-L249) · [Slot readers](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/lower.rs#L10100-L10212) · [Load and dimension query](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/lower.rs#L13806-L13848)

Two plain 2D views of the same texture can occupy the same title
slot and carry identical available metadata with clamp zero or
positive. The public fixture holds its shader fixed while varying
that view property. At clamps 1 and 2, for each adapter and each
static-zero opcode, all 398 loads returned zero while sampling
returned the corresponding mip label. `MostDetailedMip=1/2`
with clamp zero is a separate control. A regular translated
program cannot derive the missing fact from its shader hash,
sampler words, or view-relative LOD. The fixture demonstrates
the difference for the synthetic views it binds.
[Fixture](patches/point_views.rs#L47) · [Results](evidence.tsv)

## Where an effective-view proof would come from

- **Creation and residency.** `create_srv` records the title's
  description. `srv_desc` converts the format and keeps the
  clamp. On a placed texture with `held > 0`, `texevents::find`
  remaps the mip range and minimum clamp to the resident host
  resource. The same title description can therefore yield
  different effective clamp values as the resident base changes.
  `note_min_lod` sees the descriptor near the final creation
  call, but only logs distinct positive values. Absence of a
  diagnostic is unknown. An explicit zero on the successful,
  final plain 2D creation is the appropriate positive proof.
  The default-description path would need its own verified
  view kind and creation contract before it could issue that
  proof. A missing record supplies neither.
  [Ordinary SRV record](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor.rs#L1584-L1593) · [Object creation](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L3655-L3676) · [Placed creation](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L3838-L3857) · [Remap](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/texevents.rs#L1608-L1650) · [Diagnostic](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L2199-L2242)
- **Copies, replacement and reuse.** `copy_simple` copies guest
  records and mirrors each destination, and range `copy` delegates
  to it. A current title record can describe a later view while
  its physical slot still shows the previous one pending
  residency or release. Cache reuse must follow the actual
  materialized slot, including staged and list-owned views, null
  substitution and retirement. The current mirror and staged
  makers explicitly publish zero shift for textures or nulls.
  [Copy paths](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor.rs#L1757-L1833) · [Deferred mirror](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L1819-L1840) · [Mirror metadata](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L1949-L1983) · [Staged maker](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/stage.rs#L1730-L1772) · [List-owned maker](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L1447-L1480)
- **Translation reuse.** The shader cache keys the container,
  translator sources, rules and host point-load setting. Runtime
  SRV identities and fields are outside that key. The table plan's
  fixed-entry hints and table-list caches identify what to bind
  and when to rebuild. They provide no per-SRV clamp invariant.
  A late warning or global switch flip cannot update already
  translated DXIL. Any future change to the shader-side proof
  contract belongs in coherent translation and pipeline variants.
  [Translation cache](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/shader_cache.rs#L45-L105) · [Table plan](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/pipeline/host.rs#L429-L451) · [Table-list cache](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/draw.rs#L5697-L5730)

## Scope of a future guard

A positive certificate could reuse the physical `SLOT_SHIFTS`
binding and dword width, if it reserved a disjoint encoding and
updated the producer and every existing reader. That would
extend the current metadata ABI. A sample-only shader may also
need to declare the binding. Missing or unavailable sidecars
need a defined conservative path. The shader must query the
same final host slot used by its handle, including selected and
staged views. The current raw-shift path consumes the full word
as an offset and the shift writer allows concurrent GPU reads.
[Raw-shift reader](https://github.com/larpcity/larp/blob/feee1450/crates/larp-shader/src/emit/lower.rs#L10174-L10224) · [Writer contract](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/host.rs#L2431-L2485) · [Root binding](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/draw.rs#L3648-L3668)

Publish a certificate only after a successful creation, for the
descriptor version the list will use. Clearing a bit before an
in-place replacement leaves a counterexample if a GPU can read
the old positive bit before the clear and dereference the new
descriptor afterward. A first implementation could limit positive
certificates to staged or list-owned slots whose lifetime prevents
replacement while a list can use them. A CPU-selected shader
variant for a fully known, frozen set of bindings could retain
the current wire layout. The current translation and draw paths
do not select such variants.
[Staged slot lifetime](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/descriptor/stage.rs#L419-L453) · [List-owned slot lifetime](https://github.com/larpcity/larp/blob/feee1450/crates/larp-gpu/src/draw.rs#L6491-L6509)

For a CPU regression check, give two otherwise identical synthetic
2D descriptions clamp 0 and 1. The current metadata must coincide.
A future proof model should distinguish an effective zero after
creation from an unknown view, preserve the effective descriptor
through a held old slot, and produce unknown on null, refusal and
reuse. Include a copy to another slot, a placed residency rebase,
and a stale-bit interleaving as controls. An emitter check can then
verify that both table and direct-heap operands use the selected
physical index and take the `SampleLevel` branch for unknown.

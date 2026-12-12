# Why the leader can sometimes wait

## One observation, two obligations

The first-lane read returns the input of the lowest active guest lane. See [AMD's LLVM description of `llvm.amdgcn.readfirstlane`](https://rocm.docs.amd.com/projects/llvm-project/en/docs-7.0.1/LLVM/llvm/html/AMDGPUUsage.html). This gives a test for removing a communication. It does not establish that a freely chosen host wave is a valid guest wave, nor that every thread reaches an inserted group barrier.

The implementation takes the new path only for a complete, nonempty compute group of guest waves of 64, translated to a 32-lane host. It requires a single terminating block without predecessors, phis, explicit EXEC updates, active guards, guest shared memory, guest barriers, waterfall reads, paired or wave-local lowering, other lane operations or any independent layout requirement. The caller and `FirstReads::supports` enforce those conditions together. A first-lane destination must be an ordinary SGPR with only vector ALU consumers. Scalar descriptor consumers stay on the general path. The existing FIRST optimization bit must be enabled. A dead read is removed inside the admitted path. It cannot cancel the layout requirements of an entire program.

## Failure witnesses

### Old destination bits

In the [RDNA 2 instruction reference](https://docs.amd.com/v/u/en-US/rdna2-shader-instruction-set-architecture), the 16-bit destination and its selection are described in the vector instruction entries and the OP_SEL rules. With thread number `t` the program below leaves `(t << 16) | 2` in the register. The low half is constant. The entire word varies.

```asm
v_lshlrev_b32 v3, 16, v0
v_add_nc_u16 v3, 1, 1
v_readfirstlane_b32 s12, v3
```

In the first complete guest wave the expected broadcast is 2. A 32-lane half can instead return `0x00200002`. A second synthetic family forces exact lane layout through an unrelated lane read. That isolates the old-destination issue from a missing layout request. Reversing the destination selection protects the other half. In an M0-relative move only one of several possible destination registers changes. All the other old values remain relevant even with every lane enabled.

`made::old_reads` centralizes the VGPRs still needed by active lanes. `made::operands` merges them with ordinary inputs without duplicating a register. Site analysis and `alike` use this source of dependencies. The straight-line uniformity pass checks the older reaching definitions before concluding that all lanes agree. Ordinary swaps and dot-product inputs still participate. In the 160-configuration dot check, the oracle extracts four signed bytes per input, multiplies as integers, adds the selected accumulator and wraps to 32 bits.

### A mask is more than a predicate

```asm
v_cmp_eq_u32 vcc, 32, v0
v_cndmask_b32 v3, vcc_hi, v0, vcc
v_readfirstlane_b32 s12, v3
```

The first lane sees a false predicate and therefore reads the high word. Its guest value is 1. A ballot limited to the lower physical half gives 0. Excluding every input of a conditional move from the word scan is unsound. The same problem occurs in add-with-carry. Replacing only the low word of a pair leaves the high word available as an independent scalar operand.

The tests also cover a mask high word used as the byte offset of a store. If lane 34 sets that bit, the offset is four bytes. The test gives either shift enough storage and checks just the intersection of written ranges, words 1 through `n−1`. No conclusion depends on an uninitialized boundary. A scalar immediate update such as `s_addk_i32` reads its previous destination through the IR's read set. Lane bits reached through carry-in or the implicit VCC of `v_div_fmas_f32` feed the tracked Boolean graph.

An early prototype ignored a dead first-lane read before deciding whether to preserve the layout. On NVIDIA this turned 5 into 1 for a scalar add and 12 into 0 for a multiply. It also exposed an existing refusal of a constant carry mask. The final patches account for these operands directly. Extra exchange eligibility stays in the straight-line domain. Untracked carry inputs, arbitrary rewritten mask pairs and multi-block rendezvous remain outside this extension.

### Floating-point reconstruction under a guard

Set `v3` to zero and activate only thread 32. Inside a wave-wide nonempty arm, compute `v3 = 1 + 1` followed by `v3 = 1 × 1 + v3`. The scalar broadcast is 3 everywhere. An inactive lane still holds its private floating-point zero, which would lead to 1 if used during whole-wave reconstruction.

The original float-source path and the implicit accumulator lookup both consulted the guarded float cache first. The integer path already selects the unguarded value when `free_on` is set and `free` has that SSA definition. Both float lookups now use `float_of`. It bypasses the selected register only under that same condition. Reads of the old register still observe the guarded value.

The dedicated runner invokes `with_made` around the same widening entry point as the specialization. A real lane read inside the arm requires widening. Each translation asserts a single widened branch, a 32-lane host result and one eligible scalar read. A separate run uses ordinary exchange. The root selects the first or last lane, either side of the physical boundary, an active suffix, or an empty mask. With an empty mask the branch is skipped. The `guarded` case also XORs in the ordinary register after restoring EXEC. An inserted integer move and an isolated initial sum are controls. This proves the specialized lowering on these inputs without claiming the public dispatcher selects it for a given application.

## Full groups

Let `f` be the logical flattened group index. Guest leader `L = f & ~63` has coordinates `L % X`, `(L / X) % Y` and `L / (X × Y)`, using integer division in the original dimensions. A 12×8×2 group tests a leader in the middle of a row. This calculation never assumes that host waves contain consecutive coordinates.

`Module::at_first` first inspects the complete dependency slice. It permits known roots, integer constants and a bounded set of integer operations, comparisons, selects and casts. It accepts at most twelve distinct instructions in a slice. It emits nothing until that walk succeeds. A call, an unbound load, a phi or an over-budget slice requires a different implementation. A previously computed leader mapping can be reused only in this straight-line domain. Re-emission works on the actual lowered DAG, including retained bits.

For an unavailable result, only `f == L` writes to group memory. Slot `2 × (L / 64) + parity` belongs to that wave. One reconverged barrier publishes a value, then all lanes read it. Only actual publications advance parity. The next publication uses another slot. Every consumer of slot `k` completes its load before reaching the barrier of `k+1`. The writer cannot reuse that slot for `k+2` before passing the same barrier. One slot lacks that ordering. The [bounded model](kit/laws.py) finds a one-slot counterexample and exhausts 186 reachable states for two slots, one writer, three additional readers and eight publications. The ordering argument covers the general case.

## One terminal observation

The additional pass admits only a restricted integer instruction set and one terminal dword store. The proof tracks four kinds of value. An exact input retains its SSA identity. A shared result has one original value throughout the guest wave. An offset result is an exact base plus a shared dword. A leader-only result agrees with the original only at the leader. Literal operands are also known.

At the leader, every intermediate first-lane operation is the identity. Consequently, after substituting each thread's own value for a broadcast, the leader stays correct through any accepted nesting. This by itself says nothing about other lanes. To reconstruct the final observation, the pass exploits one more invariant. For an exact base `b` and an original result `b + d` with `d` shared by the wave, the leader's local result `r[L]` equals `b[L] + d`. Every lane can recover the result with one shared dword.

```text
shared_delta = first(r − b)
output[i]    = b[i] + shared_delta        (modulo 2^32)
```

For a fully shared output the base can be omitted. Addition of a shared term preserves an offset. So does subtraction of a shared term from an offset. Subtracting the offset from the shared term reverses the sign of the base. It cannot use that same rule. XOR with a varying base has no such guarantee. A later first read may still turn a leader-only input into a shared value. The solver checks 16 bit-vector implications and finds witnesses against four invalid generalizations. These checks cover the algebra. They do not prove the Rust implementation or a driver's behavior.

The pass leaves addresses and resource operands unchanged and rejects dependent address uses, extra stores and results without a reconstruction. It preserves per-thread load addresses. Delayed load chains use a group UAV fence together with execution synchronization and the shared-memory fence, giving DXIL barrier mode 13. Other publications use mode 9. See [the DXIL barrier bits](https://github.com/microsoft/DirectXShaderCompiler/blob/main/include/dxc/DXIL/DxilConstants.h#L1786-L1791) and [group synchronization semantics](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/allmemorybarrierwithgroupsync). The in-place fixtures read across guest lanes and restore the input before every dispatch. All observation addresses have a single writer. Cross-group races are outside the claim.

Two safeguards concern cost. Projection continues until a live read actually fails. An unrelated bit reversal no longer turns a zero-barrier program into a one-barrier program. Cost tracking follows the dependency that reaches the output. It requires an estimated depth of at least four expensive broadcasts in a block with buffer loads and at least two otherwise. This threshold is an empirical choice, independent of adapter names. It is not part of the algebraic proof.

# Native dispatch-boundary MODE reads for Larp #4612

One unchanged AMDHSA code object runs twelve dispatches on physical gfx1036. It contains four kernels with fixed wave32/wave64 and entry IEEE=0/1 descriptors. The HIP host loads the module once. It dispatches each kernel three times with the scalar IEEE argument `0, 1, 0` and reuses the kernel handle and input allocation. [Larp #4612 dispatch-boundary request](https://github.com/larpcity/larp/issues/4612#issuecomment-7550720607)

The first instruction in each kernel reads the actual MODE register. The last scalar instruction before `V_MED3_F32` reads MODE again. Between them `S_SETREG_B32` writes the bit from the SGPR loaded at kernarg offset `0x10`. The delay covers the same-register write/read hazard. Disassembly verifies both instruction positions and the register form of the write. The kernel echoes the SGPR and all three input words as integers. [AMD MODE fields](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=24) · [AMD scalar HW register access](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=45) · [LLVM AMDGPU same-register wait states](https://www.llvm.org/doxygen/GCNHazardRecognizer_8cpp_source.html#l01469)

| Physical wave width | Descriptor IEEE | Entry MODE across dispatches | MODE immediately before MED3 |
| --- | --- | --- | --- |
| 32 | 0 | `c0, c0, c0` | `c0, 2c0, c0` |
| 32 | 1 | `2c0, 2c0, 2c0` | `c0, 2c0, c0` |
| 64 | 0 | `c0, c0, c0` | `c0, 2c0, c0` |
| 64 | 1 | `2c0, 2c0, 2c0` | `c0, 2c0, c0` |

All 1,536 output rows passed the raw MODE and arithmetic checks. Each dispatch writes 128 rows across two 64-workitem groups. Each lane writes its input tag, its index, the native lane and workgroup IDs, both full MODE words, the echoed argument, and the raw result. The verifier checks the row and lane identities and checks padding guard words during the live readback. The `V_MBCNT` results confirm the physical width independently of the descriptor flags.

The twelve cases use one signaling NaN in each operand position, both signed payloads, and both orders of `-1` and `+1`. IEEE=0 returns `bf800000` in every case. With IEEE=1, a signaling NaN in the first pair makes the third numeric input win. A signaling NaN in the last position returns `7fc12345` for `7f812345` and `ffc23456` for `ff823456`. The quieted output preserves the sign and payload bits. [AMD MED3 ordered NaN path](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=178) · [AMD V_MIN_F32 and signaling NaNs](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=140)

The measured device is AMD PCI `1002:13c0`, PCI revision `d8` and GC IP `10.3.6`, with Linux HIP runtime value `70152801`. This is a native arithmetic probe with synthetic inputs. Larp's translated behavior and the title's shader mode are outside this measurement.

## Reproduce

Build on Linux with Python 3 and the Clang/LLVM 21 AMDGPU tools. Use a Linux machine with the identified PCI device and `libamdhip64.so.7` to perform the readback. The builder audits the generated code and decodes the actual descriptor IEEE and wave fields. A fresh build with the measured tool versions produced SHA-256 `11d10f05eddc7a3368f47b55632aabb2e7e811c994a04a024bca3e6950409d94`.

```sh
python3 build.py --lld /path/to/lld --objdump llvm-objdump-21 --readobj llvm-readobj-21
python3 readback.py
python3 verify.py readback.tsv --output checked
```

`rust-lld` also works as the linker. The package contains the source, disassembly, decoded descriptors, per-lane integer readback, and summaries. Rebuild the saved dispatch and case tables without a GPU using the following commands.

```sh
sha256sum --check SHA256SUMS
python3 verify.py results/readback.tsv --output checked
diff -u results/dispatches.tsv checked/dispatches.tsv
diff -u results/cases.tsv checked/cases.tsv
```

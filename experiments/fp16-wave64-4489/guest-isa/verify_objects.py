"""Read the linked HSA descriptors and disassemble the normal generated ISA."""

import argparse
import ctypes as C
import hashlib
from pathlib import Path
import re
from struct import unpack_from
from subprocess import check_output

from build import DENORMS, MODES


def inspect(path, readelf):
    data = path.read_bytes()
    header = check_output([readelf, "-hW", path], text=True)
    assert "AMD GPU" in header and "gfx1036" in header
    table = check_output([readelf, "-SW", path], text=True)
    symbols = check_output([readelf, "-Ws", path], text=True)
    section, offset, size = section_range(table, ".text")
    text = data[offset:offset + size]
    control, offset, size = section_range(table, ".rodata")
    assert size == 128
    descriptors = {}
    for kernel in ("half_probe", "half_controls"):
        addr, size = symbol_range(symbols, f"{kernel}.kd")
        assert size == 64
        raw = data[offset + addr - control:offset + addr - control + size]
        descriptors[kernel] = raw
    return data[offset:offset + 128], text, section, symbols, descriptors


def section_range(table, name):
    match = re.search(r"^\s*\[\s*\d+\]\s+" + re.escape(name)
                      + r"\s+\S+\s+(\w+)\s+(\w+)\s+(\w+)", table, re.M)
    return tuple(int(s, 16) for s in match.groups())


def symbol_range(symbols, name):
    matches = {(int(addr, 16), int(size))
               for addr, size in re.findall(r"^\s*\d+:\s+(\w+)\s+(\d+).*\s"
                                             + re.escape(name) + r"$", symbols, re.M)}
    assert len(matches) == 1
    return matches.pop()


def disassemble(llvm_path, binary, start, wave):
    llvm = C.CDLL(llvm_path)
    for suffix in ("TargetInfo", "TargetMC", "Disassembler"):
        getattr(llvm, f"LLVMInitializeAMDGPU{suffix}")()
    context = llvm.LLVMCreateDisasmCPUFeatures
    context.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p, C.c_void_p, C.c_int, C.c_void_p, C.c_void_p]
    context.restype = C.c_void_p
    feature = b"+wavefrontsize64" if wave == 64 else b"+wavefrontsize32"
    obj = context(b"amdgcn-amd-amdhsa", b"gfx1036", feature, None, 0, None, None)
    if not obj:
        raise RuntimeError("unable to initialize the LLVM disassembler")
    decode = llvm.LLVMDisasmInstruction
    decode.argtypes = [C.c_void_p, C.c_void_p, C.c_uint64, C.c_uint64, C.c_char_p, C.c_size_t]
    decode.restype = C.c_size_t
    release = llvm.LLVMDisasmDispose
    release.argtypes = [C.c_void_p]
    release.restype = None
    pos = 0
    try:
        while pos < len(binary):
            asm = C.create_string_buffer(1024)
            size = decode(obj, binary[pos:], len(binary) - pos, start + pos, asm, len(asm))
            if not size:
                raise RuntimeError(f"LLVM could not disassemble the linked instruction at {start + pos:#x}")
            yield (start + pos, binary[pos:pos + size].hex(), asm.value.decode().strip())
            pos += size
    finally:
        release(obj)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("objects", type=Path)
    parser.add_argument("isa", type=Path)
    parser.add_argument("--readelf", default="readelf")
    parser.add_argument("--llvm", default="libLLVM.so.21.1")
    parser.add_argument("--wave", type=int, choices=(32, 64), default=32)
    args = parser.parse_args()
    baseline = inspect(args.objects / "rne-keep.hsaco", args.readelf)
    _, text, start, symbols, desc0 = baseline

    print("object\tkernel\twave\trsrc1\tf16_round_bits\tf16_denorm_bits\ttext_sha256")
    for round_code, rounding in MODES.items():
        for denorm_code, denorm in DENORMS.items():
            label = f"{rounding}-{denorm}"
            _, code, addr_text, _, descs = inspect(args.objects / f"{label}.hsaco", args.readelf)
            assert text == code and start == addr_text
            for name, desc in descs.items():
                (rsrc1,) = unpack_from("<I", desc, 48)
                (properties,) = unpack_from("<H", desc, 56)
                actual_wave = 32 if properties & (1 << 10) else 64
                assert actual_wave == args.wave, (label, name, actual_wave)
                assert ((rsrc1 >> 14) & 3, (rsrc1 >> 18) & 3) == (round_code, denorm_code), (label, name)
                (base_rsrc1,) = unpack_from("<I", desc0[name], 48)
                selection = (3 << 14) | (3 << 18)
                assert rsrc1 & ~selection == base_rsrc1 & ~selection
                assert desc[:48] == desc0[name][:48] and desc[52:] == desc0[name][52:]
                print(label, name, actual_wave, f"{rsrc1:08x}", round_code, denorm_code,
                      hashlib.sha256(code).hexdigest(), sep="\t")
    with args.isa.open("w") as out:
        for kernel in ("half_probe", "half_controls"):
            addr, size = symbol_range(symbols, kernel)
            for pc, encoded, asm in disassemble(args.llvm, text[addr - start:addr - start + size], addr, args.wave):
                if re.match(r"^(?:v_(?:fma|fmac|add|mul|pk_fma|pk_add|pk_mul)_f16|s_getreg_b32)", asm):
                    print(kernel, f"{pc:04x}", encoded, asm, sep="\t", file=out)


if __name__ == "__main__":
    main()

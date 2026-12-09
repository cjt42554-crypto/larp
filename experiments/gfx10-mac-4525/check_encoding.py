"""Compare #4525's GFX10 MAC fields with the AMD XML and LLVM disassembler."""

import ctypes as C
import struct
from xml.etree import ElementTree

OPCODES = (0x106, 0x11F, 0x12B, 0x136, 0x14B, 0x34B)
print("isa\topcode\tname\tencoded_fields")
for generation in (1, 2):
    root = ElementTree.parse(f"rdna{generation}.xml")
    instructions = {}
    for instruction in root.findall(".//Instruction"):
        for form in instruction.findall("./InstructionEncodings/InstructionEncoding"):
            if form.findtext("EncodingName") != "ENC_VOP3":
                continue
            opcode = int(form.findtext("Opcode", "0"))
            if opcode in OPCODES:
                name = instruction.findtext("InstructionName")
                fields = ",".join(operand.findtext("FieldName")
                                  for operand in form.findall("./Operands/Operand"))
                instructions[opcode] = name, fields
    for opcode in OPCODES:
        name, fields = instructions.get(opcode, ("unlisted", "-"))
        print(f"RDNA{generation}\t{opcode:#05x}\t{name}\t{fields}")

llvm = C.CDLL("libLLVM.so.21.1")
for component in ("TargetInfo", "TargetMC", "Disassembler"):
    getattr(llvm, f"LLVMInitializeAMDGPU{component}")()

llvm.LLVMCreateDisasmCPUFeatures.argtypes = [
    C.c_char_p, C.c_char_p, C.c_char_p, C.c_void_p, C.c_int,
    C.c_void_p, C.c_void_p,
]
llvm.LLVMCreateDisasmCPUFeatures.restype = C.c_void_p
llvm.LLVMDisasmInstruction.argtypes = [
    C.c_void_p, C.c_char_p, C.c_uint64, C.c_uint64, C.c_char_p, C.c_size_t,
]
llvm.LLVMDisasmInstruction.restype = C.c_size_t
llvm.LLVMDisasmDispose.argtypes = [C.c_void_p]

print("cpu\topcode\tabs2\tneg2\tbytes_consumed\tdisassembly")
for cpu in (b"gfx1010", b"gfx1030"):
    ctx = llvm.LLVMCreateDisasmCPUFeatures(
        b"amdgcn-amd-amdhsa", cpu, b"", None, 0, None, None,
    )
    if not ctx:
        raise RuntimeError(f"no LLVM decoding context for {cpu!r}")
    try:
        for opcode in OPCODES:
            for abs2, neg2 in ((0, 0), (1, 0), (0, 1), (1, 1)):
                words = struct.pack("<II", (0x35 << 26) | (opcode << 16) | (abs2 << 10),
                                    257 | (258 << 9) | (neg2 << 31))
                out = C.create_string_buffer(512)
                length = llvm.LLVMDisasmInstruction(
                    ctx, words, len(words), 0, out, len(out),
                )
                asm = " ".join(out.value.decode().split()) if length else "unknown"
                print(f"{cpu.decode()}\t{opcode:#05x}\t{abs2}\t{neg2}\t{length}\t{asm}")
    finally:
        llvm.LLVMDisasmDispose(ctx)

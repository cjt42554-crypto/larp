#!/usr/bin/env python3
"""Generate synthetic GFX10 streams and a CPU prediction for each lane. Require exact assembler agreement."""
from pathlib import Path
import csv
import hashlib
import re
import struct
import subprocess as sp
import sys
import micro

THREADS=64
KINDS=("mul","ss","su","us","uu")
LENGTHS=(16,64,256)

def source(name,steps):
    lines=[
        ".text","s_mov_b32 s5, 0","s_load_dwordx4 s[12:15], s[4:5], 0",
        "s_waitcnt lgkmcnt(0)",
        # s8 is group X. v0 holds the lane's local X in this 1D workgroup.
        "v_mov_b32_e32 v7, s8","v_lshlrev_b32_e32 v7, 6, v7","v_add_nc_u32_e32 v7, v0, v7",
        "v_lshlrev_b32_e32 v7, 2, v7",
    ]
    lines.extend(f"v_mov_b32_e32 v{v+1}, s{v}" for v in range(4))
    lines.append("v_xor_b32_e32 v1, v0, v1")
    body=[]
    for i in range(steps):
        if name=="mul":
            body.append(f"v_mul_legacy_f32_e32 v1, v1, v{2+i%2}")
        else:
            a,b=micro.PHASES[i%3]
            body.extend((f"v_xor_b32_e32 v5, v{a}, v1",f"v_xor_b32_e32 v6, v{b}, v1",
                         f"v_cvt_f32_{'i' if name[0]=='s' else 'u'}32_e32 v5, v5",
                         f"v_cvt_f32_{'i' if name[1]=='s' else 'u'}32_e32 v6, v6",
                         "v_mul_legacy_f32_e32 v1, v5, v6"))
    return "\n".join(lines+body+["buffer_store_dword v1, v7, s[12:15], 0 offen","s_endpgm",""])


def reference(name,steps):
    kind="mul" if name=="mul" else "converted"
    cases=micro.MUL_TIMING if name=="mul" else micro.CONVERTED_TIMING
    for roots in cases:
        row=[micro.verify_case(kind,steps,name,False,roots,True,lane,timed=True)[0] for lane in range(THREADS)]
        yield roots,row


def assemble(clang,output):
    output.mkdir()
    with (output/"shaders.tsv").open("w") as report:
        w=csv.writer(report,delimiter="\t",lineterminator="\n")
        w.writerow("kind steps bytes words_sha256 oracle_sha256".split())
        for name in KINDS:
            for depth in LENGTHS:
                stem=f"{name}-{depth}"
                assembly=source(name,depth)
                parts=micro.mul_chain(depth) if name=="mul" else micro.converted_chain(depth,name)
                expected=struct.pack(f"<{len(parts)}I",*parts)
                records=list(reference(name,depth))
                assert len(records)==4
                oracle=b"".join(struct.pack("<68I",*r,*vals) for r,vals in records)
                (output/(stem+".oracle")).write_bytes(oracle)
                shaders=[]
                for wave in (32,64):
                    program=sp.check_output([clang,"-cc1as","-triple","amdgcn-amd-amdhsa","-target-cpu","gfx1036",
                                             "-target-feature",f"+wavefrontsize{wave}","-show-encoding","-filetype","asm","-","-o","-"],
                                            input=assembly,text=True)
                    code=bytes(int(b,16) for line in re.findall(r"encoding: \[([^\]]+)\]",program) for b in line.split(","))
                    assert len(code)>len(expected) and code.count(expected)==1,(name,depth,wave,len(code))
                    assert code[-12:-8]==struct.pack("<I",micro.MUBUF_STORE_OFFEN)
                    assert code[-8:-4]==struct.pack("<I",micro.STORE_FIELDS+(1<<16))
                    assert code[-4:]==bytes.fromhex("000081bf")
                    shaders.append(code)
                assert shaders[0]==shaders[1],stem
                (output/(stem+".gcn")).write_bytes(shaders[0])
                w.writerow((name,depth,len(shaders[0]),hashlib.sha256(shaders[0]).hexdigest(),hashlib.sha256(oracle).hexdigest()))
    print("Verified 15 assembled programs at both wave sizes, 4 root sets and 64 expected words per case.")


if __name__=="__main__":
    assemble(sys.argv[1],Path(sys.argv[2]))

"""Build the GFX1036 input in both modes, keeping lane masks live from root constants."""
from pathlib import Path
import re
import subprocess as sp
import sys

ROOT=Path(__file__).resolve().parent
ARMS=("root","copy","compare","tracked","number","high")
TOKEN=re.compile(r"encoding: \[([^]]+)\]")


def source(wave,arm):
    s=(ROOT/"probe.s").read_text()
    assert s.count("v_cndmask_b32_e64")==1
    pair="s[2:3]" if wave==64 else "s2"
    dst="s[6:7]" if wave==64 else "s6"
    vcc="vcc" if wave==64 else "vcc_lo"
    cmp=f"v_cmp_ne_u32_e32 {vcc}, s0, v0\n"
    lines,mask={
        "root":("",pair),
        "copy":(f"s_mov_b{wave} {dst}, {pair}\n",dst),
        "compare":(cmp,vcc),
        "tracked":(cmp+f"s_and_b{wave} {dst}, {vcc}, {pair}\n",dst),
        "number":("s_mov_b32 s6, 0x80000001\n"+("s_mov_b32 s7, 0x00000006\n" if wave==64 else ""),dst),
        "high":("s_mov_b32 s6, s2\n"+("s_xor_b32 s7, s3, 0x01100010\n" if wave==64 else ""),dst),
    }[arm]
    return s.replace("v_cndmask_b32_e64 v3, v1, v2, s2",lines+f"v_cndmask_b32_e64 v3, v1, v2, {mask}")


def words(clang,wave,arm):
    asm=source(wave,arm)
    run=sp.run([clang,"-cc1as","-triple","amdgcn-amd-amdhsa","-target-cpu","gfx1036",
                "-target-feature",f"+wavefrontsize{wave}","-show-encoding","-filetype","asm","-o","-","-"],
               input=asm,capture_output=True,text=True)
    if run.returncode or run.stderr or "Invalid register" in run.stdout:
        raise ValueError(asm+"\n"+run.stderr)
    records=TOKEN.findall(run.stdout)
    assert len(records)==len(asm.splitlines())-1
    raw=bytes(int(token,16) for rec in records for token in rec.split(","))
    assert len(raw)%4==0
    return [int.from_bytes(raw[i:i+4],"little") for i in range(0,len(raw),4)]


def variants(clang):
    results=[]
    for wave in [32,64]:
        for arm in ARMS:
            data=words(clang,wave,arm)
            line=", ".join(f"0x{v:08x}" for v in data)
            results.append(f'            ({wave}, "{arm}") => &[{line}],')
    return "\n".join(results)


if __name__=="__main__":
    print(variants(sys.argv[1] if len(sys.argv)>1 else "clang-21"))

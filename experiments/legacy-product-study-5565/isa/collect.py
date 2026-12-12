#!/usr/bin/env python3
"""Collect untimed RADV machine-code observations in a separate run."""
import csv
from collections import Counter
from hashlib import sha256
import gzip
from itertools import product
from pathlib import Path
import re
import sys

STUDIES={
    "port": (("mul","ss"),[("base","guarded"),("base","direct"),("guarded","direct"),
                             ("base","integer"),("base","cross")]),
    "product": (("ss","su","us"),[("base","bits"),("source","bits"),("base","add"),("base","mad"),
                                     ("base","float"),("source","umin"),("bits","hybrid"),("bits","mixbits"),
                                     ("original","candidate"),("bits","candidate")]),
}
DEPTHS=(16,64,256)
TARGETS=("v_mul_legacy_f32","v_mul_f32","v_cmp_eq_i32","v_cmp_eq_f32","v_cndmask_b32","v_min_u32",
         "v_min_f32","v_cvt_f32_i32","v_cvt_f32_u32","v_add_f32","v_fma_f32","v_fmac_f32")
ISA="Compute Shader\ndisasm:\n"
READBACK=re.compile(r"^(\w+)-(\d+) root_set=([0-3]) groups=8 words_per_variant=512 hash=([0-9a-f]{16})$")
OBS="study first second kind depth root arm assembly_sha256 dxil_sha256 readback_fnv64"
SHAPE="study arm kind depth assembly_sha256 observations instructions "+" ".join(TARGETS)


def write(path,header,rows):
    with path.open("x") as f:
        out=csv.writer(f,delimiter="\t",lineterminator="\n")
        out.writerow(header.split())
        out.writerows(rows)


def jobs():
    for study,(kinds,pairs) in STUDIES.items():
        for left,right in pairs:
            for a,b in ((left,right),(right,left)):
                yield study,a,b,kinds


def take(asm):
    # Hash the emitted assembly up to the first end marker. This includes operand
    # registers, immediate words and the driver's machine-code comments.
    body,marker,_=asm.partition("\ts_endpgm")
    assert marker and body.startswith("BB0:\n")
    tokens=re.findall(r"^\t(\w+)",body,re.MULTILINE)
    assert len(tokens)==sum(line.startswith("\t") for line in body.splitlines())
    assert tokens[-1]=="buffer_store_dword" and tokens.count("buffer_store_dword")==1
    return sha256(body.encode()).hexdigest(),[re.sub(r"_e(?:32|64)$","",name) for name in tokens]


def main(roots,out):
    out.mkdir(exist_ok=False)
    obs=[]
    code={}
    count=Counter()
    for study,a,b,kinds in jobs():
        root=roots[study]
        path=root/f"active-radeon-{a}-{b}"/"device.log.gz"
        with gzip.open(path,"rt") as f:
            data=f.read()
        adapter="adapter=1002:13c0 flags=0x0 guest_wave=64 available_waves=32..=64"
        assert data.count(adapter)==1 and "test result: ok. 1 passed; 0 failed;" in data
        blocks=data.split(adapter)[1].split("\nreadback program=")
        expected=list(product(kinds,DEPTHS,range(4)))
        assert len(blocks)==len(expected)+1,path
        for block,(kind,n,i) in enumerate(expected):
            m=READBACK.fullmatch(blocks[block+1].splitlines()[0])
            assert m and m.groups()[:3]==(kind,str(n),str(i))
            kernels=blocks[block].split(ISA)[1:]
            assert len(kernels)==2,(path,block,len(kernels))
            for variant,asm in zip((a,b),kernels):
                digest,ops=take(asm)
                key=(study,variant,kind,n)
                assert code.setdefault(key,(digest,ops))==(digest,ops)
                count[key]+=1
                dxil=root/"container"/variant/"radeon"/f"{kind}-{n}.dxil"
                assert "Validation succeeded." in Path(str(dxil)+".validation").read_text()
                obs.append((study,a,b,kind,n,i,variant,digest,sha256(dxil.read_bytes()).hexdigest(),m[4]))
    write(out/"observations.tsv",OBS,obs)
    streams=[]
    shapes=[]
    for key,(digest,ops) in sorted(code.items()):
        streams.append((*key,digest," ".join(ops)))
        freq=Counter(ops)
        shapes.append((*key,digest,count[key],len(ops),*(freq[t] for t in TARGETS)))
    write(out/"mnemonics.tsv","study arm kind depth assembly_sha256 mnemonics",streams)
    write(out/"counts.tsv",SHAPE,shapes)
    print(len(obs),"pipeline observations,",len(shapes),"unique study/arm/program tuples")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    if sys.argv[1:]==["--plan"]:
        for study,a,b,kinds in jobs():
            print(study,a,b,",".join(kinds))
    else:
        port,variants,output=map(Path,sys.argv[1:])
        main({"port":port,"product":variants},output)

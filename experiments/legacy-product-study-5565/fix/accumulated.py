#!/usr/bin/env python3
"""Check rounded integer-conversion products before a separately rounded add."""
import csv
from functools import lru_cache
from hashlib import sha256
from itertools import product
from pathlib import Path
import re
import struct
import subprocess as sp
import sys

HERE=Path(__file__).resolve().parent
MASK=2**32-1
VALUES=(0,1,2,3,7,42,32767,32768,65535,65536,0xffffff,0x1000000,0x1000001,0x1000002,
        0x7fffff00,0x7ffffffe,0x7fffffff,0x80000000,0x80000001,0x8000007f,0xfeffffff,0xff000000,
        0xff000001,0xffffffd6,0xfffffff9,0xfffffffd,0xfffffffe,0xffffffff,4095,4099,(-4095)&MASK,(-4099)&MASK)
SHAPES=("ss","su","us","uu")
DEVICES={"radeon":"1002:13c0 64","nvidia":"10de:2d59 32"}
COLUMNS="run card arm op kind flags word_sha256 dxil_sha256 checked wrong negative_zero fused_diff fmul fadd"


def rounded(n):
    # Round the exact integer to 24 significant bits with ties to even.
    s=max(0,abs(n).bit_length()-24)
    q,r=divmod(abs(n),1<<s)
    twice=2*r
    q+=int(twice>1<<s or (twice==1<<s and q%2))
    return (-q if n<0 else q)<<s


def convert(n,s):
    return rounded(n-(1<<32) if s=="s" and n>>31 else n)


def word(n):
    if n==0:
        return 0
    v=abs(rounded(n))
    exp=v.bit_length()-1
    mantissa=(v<<23)>>exp
    assert (mantissa<<exp)==v<<23 and exp<=65
    return (int(n<0)<<31) | ((exp+127)<<23) | (mantissa&0x7fffff)


@lru_cache(None)
def reference(kind):
    want=[]
    fused=[]
    negatives=set()
    for x,y in product(VALUES,repeat=2):
        a=convert(x,kind[0])
        b=convert(y,kind[1])
        exact=a*b
        m=rounded(exact)
        for i,c in enumerate((0,0,1,-1,16785404,-16785404,-m)):
            # The second zero is −0. The negation of a corrected zero is also −0.
            if (i==1 or (i==6 and m==0)) and ((a==0 and b<0) or (b==0 and a<0)):
                negatives.add(len(want))
            want.append(word(m+c))
            fused.append(word(exact+c))
    assert len(want)==7168
    assert word(rounded(4095*4099)-16785404)==0
    assert word(4095*4099-16785404)==0x3f800000
    return want,negatives,sum(x!=y for x,y in zip(want,fused))


def classify(raw,card,arm,kind):
    want,positions,fused=reference(kind)
    got=struct.unpack("<7168I",raw)
    wrong={i for i,(u,v) in enumerate(zip(got,want)) if u!=v}
    minus={i for i in wrong if want[i]==0 and got[i]==0x80000000}
    required=positions if card=="radeon" and arm=="original" else set()
    assert wrong==minus==required,(card,arm,kind,len(wrong),len(required))
    assert fused>0
    return (len(got),len(wrong),len(minus),fused)


def assembly(kind,op):
    lines=[".text"]
    for i,ch in enumerate(kind):
        lines.append(f"v_cvt_f32_{'i' if ch=='s' else 'u'}32_e32 v{i+5}, v{i+1}")
    if op=="mac":
        lines.extend(("v_mov_b32_e32 v0, v3","v_mac_legacy_f32_e32 v0, v5, v6"))
    else:
        lines.append("v_mad_legacy_f32 v0, v5, v6, v3")
    return "\n".join(lines)+"\n"


def assemble(clang,kind,op):
    result=sp.check_output([clang,"-cc1as","-triple","amdgcn-amd-amdhsa","-target-cpu","gfx1010",
                              "-show-encoding","-filetype","asm","-o","-","-"],input=assembly(kind,op),text=True)
    enc=re.findall(r"encoding: \[([^\]]+)\]",result)
    binary=bytes(int(v,16) for line in enc for v in line.split(","))
    return " ".join(f"{v:08x}" for v in struct.unpack("<4I",binary))


def collect(run,out,clang):
    out.mkdir(exist_ok=False)
    words=out/"words"
    words.mkdir()
    enc={(tag,op):assemble(clang,tag,op) for tag,op in product(SHAPES,("mac","mad"))}
    with (out/"encoding.tsv").open("x") as f:
        print("kind","op","gfx1010_words",sep="\t",file=f)
        for (tag,op),bits in enc.items():
            print(tag,op,bits,sep="\t",file=f)
    with (out/"observations.tsv").open("x") as f:
        writer=csv.writer(f,delimiter="\t",lineterminator="\n")
        writer.writerow(COLUMNS.split())
        for i,card,arm in product(range(1,4),DEVICES,("original","candidate")):
            directory=run/f"mac{i}"/f"{card}-{arm}"
            log=(directory/"test.log").read_text()
            assert f"ADAPTER {DEVICES[card]}" in log
            assert len(re.findall(r"^ACCUM ",log,re.M))==24
            errors=0
            for (kind,op),code in enc.items():
                assert f"PROGRAM {kind} {op} [{code.replace(' ', ', ')}]" in log
                for flags in (0,2,7):
                    stem=directory/f"{op}-{kind}-{flags}"
                    data=stem.with_suffix(".words").read_bytes()
                    dxil=stem.with_suffix(".dxil").read_bytes()
                    assert "Validation succeeded." in stem.with_suffix(".dxil.validation").read_text()
                    ir=stem.with_suffix(".dxil.ll").read_text()
                    n,bad,minus,diff=classify(data,card,arm,kind)
                    assert f"ACCUM {op} {kind} {flags} {n} {bad}" in log
                    errors+=bad
                    digest=sha256(data).hexdigest()
                    path=words/(digest+".txt")
                    if not path.exists():
                        path.write_text("\n".join(data[j:j+28].hex() for j in range(0,len(data),28))+"\n")
                    writer.writerow((i,card,arm,op,kind,flags,digest,sha256(dxil).hexdigest(),n,bad,minus,diff,
                                     ir.count(" = fmul "),ir.count(" = fadd ")))
            assert f"ACCUMULATED 172032 {errors}" in log
            assert ("test result: FAILED. 0 passed; 1 failed;" if errors else "test result: ok. 1 passed; 0 failed;") in log


def check(out,clang=None):
    with (out/"encoding.tsv").open() as f:
        entries=list(csv.DictReader(f,delimiter="\t"))
    assert [(r["kind"],r["op"]) for r in entries]==list(product(SHAPES,("mac","mad")))
    for row in entries:
        tag,op,v=row.values()
        a="7e0a0b01" if tag[0]=="s" else "7e0a0d01"
        b="7e0c0b02" if tag[1]=="s" else "7e0c0d02"
        tail="7e000303 0c000d05" if op=="mac" else "d5400000 040e0d05"
        assert v==f"{a} {b} {tail}"
        if clang:
            assert v==assemble(clang,tag,op)
    expected=set(product(("1","2","3"),DEVICES,("original","candidate"),("mac","mad"),SHAPES,("0","2","7")))
    seen={}
    blob={}
    with (out/"observations.tsv").open() as f:
        names,*rows=csv.reader(f,delimiter="\t")
    assert names==COLUMNS.split()
    for i,card,arm,op,tag,bits,sha,dxil,*stats in rows:
        expected.remove((i,card,arm,op,tag,bits))
        assert re.fullmatch("[0-9a-f]{64}",sha) and re.fullmatch("[0-9a-f]{64}",dxil)
        if sha not in blob:
            blob[sha]=bytes.fromhex((out/"words"/(sha+".txt")).read_text())
            assert sha256(blob[sha]).hexdigest()==sha
        key=(card,arm,op,tag,bits)
        assert seen.setdefault(key,(sha,dxil))==(sha,dxil)
        assert tuple(map(int,stats))==(*classify(blob[sha],card,arm,tag),1,1)
    assert not expected
    assert {p.stem for p in (out/"words").iterdir()}==set(blob)
    for (card,arm,op,tag,bits),(sha,shader) in seen.items():
        before=seen[card,"original",op,tag,bits][1]
        after=seen[card,"candidate",op,tag,bits][1]
        assert (before==after)==(tag=="uu")
    count=len({r[1] for r in seen.values()})
    assert count==7
    print(len(rows),"accumulator readbacks,",count,"distinct container digests,",sum(int(r[8]) for r in rows),"words,",
          sum(int(r[9]) for r in rows),"baseline sign mismatches, zero after correction")
    print("Inputs distinguishing split and fused computations per operation and flag setting:",
          sum(reference(k)[2] for k in SHAPES))


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    out=HERE/"results"/"accum"
    if len(sys.argv)==4:
        out=Path(sys.argv[2])
        collect(Path(sys.argv[1]),out,sys.argv[3])
    check(out,sys.argv[1] if len(sys.argv)==2 else None)

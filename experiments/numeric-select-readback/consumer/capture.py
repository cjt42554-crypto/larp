#!/usr/bin/env python3
"""Capture every output and compare each with the guest's lane and wave boundaries."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import csv
import re
import subprocess as sp
import sys

from probe import ARMS,variants
from stage import PIN

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"results"
CARDS={"nvidia":(3232,6432),"radeon":(3232,6432,6464)}
VARIANTS=("before-opt","stage1-opt","complete-opt","complete-debug")
INPUTS=((3,0x80000001,6),(31,0,0xffffffff),(32,0xffffffff,0),(33,0xaaaaaaaa,0x55555555),
        (63,0x01020408,0x80402010),(64,0x30303333,0x30303333),(95,0xe48349a5,0x231c0dda))
PROGS="variant card repeat case pair size minimum maximum bytes sha256"
FIELDS="card repeat case pair size scenario exclude low high bits wrong"
RECEIPTS="variant pin lower_sha256 buffer_tests_sha256 alike_sha256 partial_wave_tests_sha256 binary_sha256"


def manifest(variant):
    return tuple(n for n in ARMS if not (variant=="before-opt" and n.split("_")[0] in ("tracked","combined")))


def series(variant):
    for card,widths in CARDS.items():
        for repeat in (1,2):
            for pair in widths:
                for size in (64,128):
                    for case in manifest(variant):
                        yield card,repeat,case,pair,size


def expected(case,pair,size,index):
    name,_,after=case.partition("_")
    gwidth=pair//100
    exclude,lo,hi=INPUTS[index]
    if name=="number":
        lo,hi=0x80000001,6
    if name=="high":
        hi^=0x01100010
    def bit(i):
        q=i-i%gwidth if after else i
        if name in ("compare","plain"):
            return int(q!=exclude)
        if name in ("tracked","combined") and q==exclude:
            return 0
        lane=q%gwidth
        return ((lo if lane<32 else hi)>>(lane%32))&1
    return "".join(str(bit(i)) for i in range(size))


def diff(left,right):
    return sum(a!=b for a,b in zip(left,right,strict=True))


def write(path,header,items):
    with path.open("x") as f:
        wr=csv.writer(f,delimiter="\t",lineterminator="\n")
        wr.writerow(header.split())
        wr.writerows(items)


def processes(base,variant,card,n):
    path=base/f"large-{card}-{variant}-{n}"
    text=(path/"test.log").read_text()
    assert ("Found device: AMD" if card=="radeon" else "Found device: NVIDIA") in text
    assert "test result: ok. 1 passed;" in text and (path/"code").read_text().strip()=="0"
    return path,iter(line.split("\t") for line in text.splitlines() if line.startswith(("START\t","PROGRAM\t","READ\t")))


def capture(base,out,dxv,buildfiles):
    out.mkdir()
    receipts=[]
    for receipt in buildfiles:
        for r in csv.reader(receipt.open(),delimiter="\t"):
            assert len(r)==7 and r[1]==PIN
            with (base/(r[0]+"-larp-shader.exe")).open("rb") as exe:
                assert sha256(exe.read()).hexdigest()==r[-1]
            receipts.append(r)
    write(out/"builds.tsv",RECEIPTS,receipts)
    programs=[]
    seen=set()
    for variant in VARIANTS:
        results=[]
        home=None
        counts=Counter()
        errors=Counter()
        for card,repeat,name,pair,size in series(variant):
            key=card,repeat
            if key!=home:
                if home:
                    assert next(lines,None) is None
                home=key
                path,lines=processes(base,variant,card,repeat)
            tag=f"{name}-{pair}-{size}"
            assert next(lines)==["START",tag]
            key=card,repeat,name,pair,size
            mark,got,a,b,count=next(lines)
            assert (mark,got)==("PROGRAM",tag)
            f=path/"captures"/(tag+".dxil")
            raw=f.read_bytes()
            digest=sha256(raw).hexdigest()
            assert len(raw)==int(count) and raw.startswith(b"DXBC")
            assert "Validation succeeded." in f.with_suffix(".dxil.validation").read_text()
            if digest not in seen:
                test=sp.run([dxv,f],stdout=sp.PIPE,stderr=sp.STDOUT,check=True)
                assert b"Validation succeeded." in test.stdout
                seen.add(digest)
            programs.append((variant,*key,a,b,count,digest))
            bucket="comparison" if name.split("_")[0] in ("compare","plain") else "numeric"
            for n,inputs in enumerate(INPUTS):
                mark,got,idx,ex,lo,hi,bits=next(lines)
                assert (mark,got,int(idx))==("READ",tag,n)
                assert (int(ex),int(lo,16),int(hi,16))==inputs
                assert len(bits)==size and set(bits)<={"0","1"}
                wrong=diff(bits,expected(name,pair,size,n))
                counts[bucket]+=size
                errors[bucket]+=wrong
                results.append((*key,n,ex,lo,hi,bits,wrong))
        assert next(lines,None) is None
        write(out/(variant+".tsv"),FIELDS,results)
        print(variant,len(results),"dispatches",dict(counts),dict(errors))
    write(out/"programs.tsv",PROGS,programs)
    print(len(programs),"recorded translations and",len(seen),"unique validated DXIL containers")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    args=sys.argv[1:]
    if args and args[0]=="--linear":
        args=args[1:]
        VARIANTS=("linear-opt","linear-debug")
    base,out,dxv,*files=map(Path,args)
    capture(base,out,dxv,files)

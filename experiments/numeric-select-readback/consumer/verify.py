#!/usr/bin/env python3
"""Check saved per-thread results against a second oracle and the pinned comparison groups."""
from collections import Counter
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import csv
import sys
import re

from capture import ROOT,DATA,VARIANTS,INPUTS,PROGS,FIELDS,RECEIPTS,series,expected,diff
from stage import PIN,stage
from probe import variants


def table(name,columns):
    with (DATA/(name+".tsv")).open() as f:
        items=csv.reader(f,delimiter="\t")
        assert next(items)==columns.split()
        for row in items:
            assert len(row)==len(columns.split())
            yield row


def matches(d,key,value):
    assert d.setdefault(key,value)==value,key


def control(case):
    return case.split("_",1)[0] in ("plain","compare")


def model(case,width,size,inputs):
    skip,lo,hi=inputs
    name,_,mode=case.partition("_")
    if name=="number":
        low,high=0x80000001,6
    else:
        low,high=lo,hi^(0x01100010 if name=="high" else 0)
    bits=(f"{high:032b}{low:032b}"[::-1][:width])*(size//width)
    if control(case):
        bits="1"*size
    if (control(case) or name in ("combined","tracked")) and skip<size:
        bits=bits[:skip]+"0"+bits[skip+1:]
    if mode:
        bits="".join(bits[i]*width for i in range(0,size,width))
    return bits


def check(repo=None):
    programs=table("programs",PROGS)
    number=0
    signatures={}
    digests=set()
    observations={}
    for v in VARIANTS:
        raw=table(v,FIELDS)
        total=Counter()
        bad=Counter()
        for card,rep,case,pair,size in series(v):
            which="compare" if control(case) else "numeric"
            common=[card,str(rep),case,str(pair),str(size)]
            prog=next(programs)
            number+=1
            assert prog[:6]==[v,*common]
            minimum,maximum,n,digest=prog[6:]
            assert int(n)>1000 and re.fullmatch("[0-9a-f]{64}",digest)
            digests.add(digest)
            width=pair%100
            required=v!="before-opt" and not control(case)
            assert (int(minimum),int(maximum))==((width,width) if required else (0,4294967295))
            matches(signatures,(v,case,pair,size),digest)
            for i,config in enumerate(INPUTS):
                row=next(raw)
                assert row[:6]==[*common,str(i)]
                assert (int(row[6]),int(row[7],16),int(row[8],16))==config
                got=row[9]
                assert len(got)==size and set(got)<={"0","1"}
                want=model(case,pair//100,size,config)
                assert want==expected(case,pair,size,i)
                errors=diff(got,want)
                assert int(row[10])==errors
                total[which]+=size
                bad[which]+=errors
                matches(observations,(v,card,case,pair,size,i),got)
                if control(case):
                    matches(observations,("comparison",card,case,pair,size,i),got)
                if errors:
                    if control(case):
                        assert case.endswith(("_first","_chain"))
                        assert (card,pair)==("nvidia",6432) or (card,pair)==("radeon",3232)
                    elif v=="before-opt":
                        assert card=="nvidia" and pair==6432 and "_" not in case
                        assert got==model(case,32,size,config)
                    else:
                        assert v=="stage1-opt" and pair==6432
                        assert case in ("inline_first","inplace_first")
                        assert got[:32]==want[:32] and errors==size//2
                        assert all((a==b)==(k%64<32) for k,(a,b) in enumerate(zip(got,want,strict=True)))
        assert next(raw,None) is None
        assert total["compare"]==80640 and bad["compare"]==1536
        assert total["numeric"]==(241920 if v=="before-opt" else 322560)
        assert bad["numeric"]=={"before-opt":3966,"stage1-opt":3840,"complete-opt":0,"complete-debug":0}[v]
        print(v,"numeric:",bad["numeric"],"/",total["numeric"],"wrong. Separate comparison broadcasts:",bad["compare"],"/",total["compare"],"wrong.")
    assert next(programs,None) is None and number==2280 and len(digests)==108
    for (v,case,pair,size),digest in signatures.items():
        final=signatures["complete-opt",case,pair,size]
        if v=="complete-debug" or control(case):
            assert digest==final
        if v=="stage1-opt" and digest!=final:
            assert case in ("inline_first","inplace_first") and pair==6432
    receipts=list(table("builds",RECEIPTS))
    assert {r[0] for r in receipts}=={"stage1-debug","stage1-opt","before-opt","complete-debug","complete-opt",
                                     "body-debug","clean-debug","retest-opt","clean-opt"} and len(receipts)==9
    for label,pin,*hashes in receipts:
        assert pin==PIN and all(re.fullmatch("[0-9a-f]{64}",h) for h in hashes)
        if repo:
            with TemporaryDirectory() as tmp:
                assert stage(repo,Path(tmp),label)==[pin,*hashes[:-1]]
    if repo:
        assert variants(sys.argv[2] if len(sys.argv)>2 else "clang-21")+"\n"==(ROOT/"encoded.txt").read_text()
    print(number,"translation records,",len(digests),"distinct DXIL digests and",len(receipts),"build inputs.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    check(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

#!/usr/bin/env python3
"""Check every comparison, expected zero sign, device mode and cache transition from saved tables."""
from pathlib import Path
import csv
from collections import defaultdict
from itertools import product
import re
import sys

from collect import ARMS, CARDS, REAL, OFF, NARROW, PROGRAMS, require

LOC=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent/"results"


EXACT=sys.argv[2:]==["--exact"]
if EXACT:
    ARMS=("original","candidate")
elif len(sys.argv)>2:
    raise ValueError("expected --exact")


def table(name):
    with (LOC/(name+".tsv")).open() as f:
        rows=csv.reader(f,delimiter="\t")
        next(rows)
        return list(rows)


def expected(arm,card,profile):
    if card=="nvidia" or arm not in ("base","original","add","mad"):
        return {}
    return {"signed-signed":{("fffffffd","00000000"),("00000000","fffffffd")},
            "signed-unsigned":{("fffffffd","00000000")}}


def check_physical():
    modes=[(str(n),arm,card,p) for n,arm,card in product(range(1,4),ARMS,CARDS)
           for p in ([REAL,OFF,NARROW] if card=="radeon" else [REAL])]
    profiles=table("profiles")
    require([tuple(r[:4]) for r in profiles]==modes,"wrong profiles")
    for n,arm,card,p,width,bits,on in profiles:
        require(int(width)==(32 if card=="nvidia" or p==NARROW else 64),"width")
        require(int(bits)==(7 if card=="nvidia" else 0),"float bits")
        require(on=="false","gate")
    correct={}
    for key in modes:
        n,arm,card,p=key
        wrong=expected(arm,card,p)
        for program,cases in PROGRAMS.items():
            correct[(*key,program)]=(cases,wrong.get(program,set()))
    detail=table("mismatches")
    found=defaultdict(set)
    for n,arm,card,p,program,a,b,got,want in detail:
        require((got,want)==("80000000","Bits(0)"),"nonzero mismatch")
        found[(n,arm,card,p,program)].add((a,b))
    require(len(detail)==sum(len(x) for x in found.values()),"duplicate mismatch")
    seen=set()
    strict=table("strict")
    sizes={}
    for n,arm,card,p,program,cases,wrong,size in strict:
        key=(n,arm,card,p,program)
        require(key not in seen,key)
        seen.add(key)
        require(correct[key]==(int(cases),found[key]) and int(wrong)==len(found[key]),key)
        require(int(size)>0 and sizes.setdefault(key[1:],size)==size,"unstable DXIL length")
    require(seen==set(correct) and found.keys()<=seen,"strict coverage")
    tasks=set(product(map(str,range(1,4)),ARMS,CARDS,["ss","su","us","uu"],["0","2","7"]))
    integer=table("integer")
    for n,arm,card,kind,bits,cases,minus,other in integer:
        key=(n,arm,card,kind,bits)
        tasks.remove(key)
        negatives=11*kind.count("s") if card=="radeon" and arm in ("base","original","add","mad") else 0
        require((int(cases),int(minus),int(other))==(784,negatives,0),key)
    require(not tasks,"integer coverage")
    print("Physical executions including forced profiles:",sum(int(r[5]) for r in strict),"strict cases and",
          sum(int(r[5]) for r in integer),"converted integer pairs")


def expected_counts(arm,kind,n):
    # One fixed integer comparison, select and UMin belong to address handling.
    if kind=="mul":
        return n,0,n+2,1,n+1,1,0
    if kind=="uu":
        return n,0,0,1,1,1,0
    if arm=="mad":
        return 0,0,0,1,1,1,n
    if arm=="add":
        return n,n,0,1,1,1,0
    fcmp={"base":2*n,"original":2*n,"float":n}.get(arm,0)
    extra=n if arm=="umin" or (arm=="hybrid" and kind=="ss") else 0
    icmp=0 if fcmp else (2*n if arm=="source" else n)
    return n,0,fcmp,1+icmp,n+1,1+extra,0


def check_chains():
    kinds=["mul","ss","su","us","uu"]
    triples=list(product(CARDS,kinds,[16,64,256]))
    cases=set(product(ARMS,triples))
    outputs={}
    for arm,card,name,nb,sha,*values in table("chain"):
        kind,depth=name.split("-")
        case=card,kind,int(depth)
        cases.remove((arm,case))
        require(int(nb)>100 and re.fullmatch("[a-f0-9]{64}",sha),case)
        require(tuple(map(int,values))==expected_counts(arm,kind,int(depth)),(arm,case,values))
        outputs[arm,case]=(nb,sha)
    require(not cases,"missing translation")
    for case in triples:
        if case[1] in ("mul","uu"):
            require(len({outputs[a,case] for a in ARMS})==1,case)
            continue
        if EXACT:
            require(outputs["candidate",case]!=outputs["original",case],case)
            continue
        for name in ("hybrid","mixbits"):
            equivalent=(("umin" if name=="hybrid" else "bits") if case[1]=="ss" else "hybrid")
            require(outputs[name,case]==outputs[equivalent,case],(case,name))
        for name in ARMS[1:]:
            require(outputs[name,case]!=outputs["base",case],(case,name))
    print("Verified",len(outputs),"DXV receipts and their DXIL instruction counts")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    check_physical()
    check_chains()

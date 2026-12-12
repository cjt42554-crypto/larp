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


def table(name):
    with (LOC/(name+".tsv")).open() as f:
        rows=csv.reader(f,delimiter="\t")
        next(rows)
        return list(rows)


def expected(arm,card,profile):
    if card=="nvidia" or arm in ("integer","cross"):
        return {}
    if arm=="guarded" and profile==REAL:
        return {}
    result={"signed-signed":{("fffffffd","00000000"),("00000000","fffffffd")},
            "signed-unsigned":{("fffffffd","00000000")}}
    if arm=="direct" and profile==REAL:
        result["left-negative-constant"]={("00000000","00000000")}
        result["right-positive-constant"]={("80000000","00000000")}
    return result


def check_physical():
    modes=[(str(n),arm,card,p) for n,arm,card in product(range(1,4),ARMS,CARDS)
           for p in ([REAL,OFF,NARROW] if card=="radeon" else [REAL])]
    profiles=table("profiles")
    require([tuple(r[:4]) for r in profiles]==modes,"wrong profiles")
    for n,arm,card,p,width,bits,on in profiles:
        require(int(width)==(32 if card=="nvidia" or p==NARROW else 64),"width")
        require(int(bits)==(7 if card=="nvidia" else 0),"float bits")
        require(on==str(card=="radeon" and arm in ("guarded","direct","cross") and p==REAL).lower(),"gate")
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
        negatives=11*kind.count("s") if card=="radeon" and arm in ("base","direct") else 0
        require((int(cases),int(minus),int(other))==(784,negatives,0),key)
    require(not tasks,"integer coverage")
    print("Physical executions including forced profiles:",sum(int(r[5]) for r in strict),"strict cases and",
          sum(int(r[5]) for r in integer),"converted integer pairs")


def check_binaries():
    items={}
    for arm,mode,name,n,digest in table("dxil"):
        key=arm,mode,name
        require(key not in items and int(n)>100 and re.fullmatch("[0-9a-f]{64}",digest),key)
        items[key]=(n,digest)
    require(len(items)==192,"wrong DXIL count")
    for arm in ARMS:
        for mode in ("amd-wave64-wine","amd-wave64-form-off","amd-wave32","nvidia-wave32"):
            changed={name for name in PROGRAMS if items[arm,mode,name]!=items["base",mode,name]}
            wanted=set()
            if arm in ("guarded","direct","cross") and mode=="amd-wave64-wine":
                wanted=set(list(PROGRAMS)[:5])
            elif arm in ("integer","cross"):
                wanted={"signed-signed","signed-unsigned"}
            require(changed==wanted,(arm,mode,changed))
    for mode in ("amd-wave64-wine","amd-unknown","amd-wave32","nvidia-wave32"):
        for name in PROGRAMS:
            expect="amd-wave64-form-off" if mode=="amd-unknown" else mode
            require(items["keyed",mode,name]==items["guarded",expect,name],(mode,name))
    print(len(items),"validated DXIL receipts checked")


def check_cache():
    actual=table("cache")
    orders=("ABBA","BAAB","ACCA","CBBC","BCAACB","ACBBCA")
    rows=[]
    for arm in ("unkeyed","keyed"):
        for trial,order in enumerate(orders):
            stored={}
            for i,c in enumerate(order):
                w={"A":0,"B":64,"C":32}[c]
                group=0 if arm=="unkeyed" and c=="B" else w
                miss=group not in stored
                wanted="on" if c=="B" else "off"
                served=stored.setdefault(group,wanted)
                rows.append([str(x) for x in (arm,trial,i,w,int(c=="B"),int(miss),served,int(served==wanted),group)])
    require(actual==rows,"cache state transition")
    for arm in ("unkeyed","keyed"):
        selected=[r for r in rows if r[0]==arm]
        print(arm,len(selected),"accesses",sum(int(r[5]) for r in selected),"conversions",sum(r[7]=="0" for r in selected),"wrong results")


if __name__=="__main__":
    check_physical()
    check_binaries()
    check_cache()

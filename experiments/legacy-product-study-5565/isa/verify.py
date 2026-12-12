#!/usr/bin/env python3
"""Recheck the load order, code identity, mnemonic counts and readback groups."""
from collections import Counter
from itertools import product
from pathlib import Path
import csv
import re
import sys

from collect import jobs,DEPTHS,OBS,SHAPE,TARGETS

HERE=Path(__file__).resolve().parent
DIR=Path(sys.argv[1]) if len(sys.argv)>1 else HERE/"results"


def read(file,head):
    with (DIR/(file+".tsv")).open() as f:
        names,*lines=csv.reader(f,delimiter="\t")
    assert names==head.split()
    assert all(len(row)==len(names) for row in lines)
    return lines


def counts(arm,kind,n):
    legacy=kind=="mul"
    guarded=arm in {"guarded","cross"}
    post=(arm in ("bits","candidate") or (arm=="mixbits" and kind=="ss"))
    pre=arm in {"source","umin","integer","guarded","cross"} or (arm=="hybrid" and kind=="ss")
    mixed=arm in {"mixbits","hybrid"} and kind!="ss"
    icmp=(3 if arm=="cross" else int(post or pre or mixed)) if not legacy else 0
    fcmp=int(guarded) if legacy else int(arm=="float")
    return (n*legacy,n*(not legacy),n*icmp,n*fcmp,1+n*(icmp+fcmp),1+n*(pre and not legacy),
            n*(guarded and legacy),n*kind.count("s"),n*(0 if legacy else kind.count("u")),0,0,0)


def check():
    observed=read("observations",OBS)
    desired=[]
    for study,left,right,kinds in jobs():
        desired.extend((study,left,right,k,str(n),str(i),arm) for k,n,i,arm in
                       product(kinds,DEPTHS,range(4),(left,right)))
    assert [tuple(r[:7]) for r in observed]==desired
    seen={}
    readbacks={}
    frequency=Counter()
    for study,a,b,kind,n,root,arm,asm,dxil,sample in observed:
        assert all(re.fullmatch("[0-9a-f]{64}",x) for x in [asm,dxil]) and re.fullmatch("[0-9a-f]{16}",sample)
        key=(study,arm,kind,n)
        assert seen.setdefault(key,(asm,dxil))==(asm,dxil)
        assert readbacks.setdefault((kind,n,root),sample)==sample
        frequency[key]+=1
    streams=read("mnemonics","study arm kind depth assembly_sha256 mnemonics")
    shapes=read("counts",SHAPE)
    for rows in (streams,shapes):
        assert [tuple(r[:4]) for r in rows]==sorted(seen,key=lambda x:(*x[:3],int(x[3])))
    for row,shape in zip(streams,shapes):
        key=tuple(row[:4])
        study,arm,kind,n=key
        digest=row[4]
        assert digest==seen[key][0] and shape[:5]==row[:5]
        ops=row[5].split()
        freq=Counter(ops)
        assert int(shape[5])==frequency[key] and int(shape[6])==len(ops)
        assert ops[-1]=="buffer_store_dword" and freq["v_cmp_gt_u32"]==1
        assert tuple(map(int,shape[7:]))==tuple(freq[k] for k in TARGETS)==counts(arm,kind,int(n)),key
    for n in map(str,DEPTHS):
        for k in ("mul","ss"):
            assert seen["port","base",k,n][0]==seen["port","direct",k,n][0]
        for kind in ("ss","su","us"):
            base=seen["product","base",kind,n][0]
            assert seen["product","bits",kind,n][0]==seen["product","candidate",kind,n][0]
            for name in ("add","mad","original"):
                assert seen["product",name,kind,n][0]==base,(kind,name)
            assert seen["product","source",kind,n][0]==seen["product","umin",kind,n][0]
    print(len(seen),"stable program keys,",len(observed),"pipeline instances,",len(readbacks),"output classes")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    check()

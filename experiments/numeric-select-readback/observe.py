#!/usr/bin/env python3
"""Check the lane of every decoded bit against its guest-width selection."""
from pathlib import Path
from hashlib import sha256
from collections import Counter
import csv
import subprocess as sp
import sys

from probe import ARMS

CARDS={"radeon":(3232,6432,6464),"nvidia":(3232,6432)}
INPUTS=((3,0x80000001,6),(31,0,0xffffffff),(32,0xffffffff,0),(33,0xaaaaaaaa,0x55555555),
        (63,0x01020408,0x80402010),(64,0x30303333,0x30303333),(95,0xe48349a5,0x231c0dda))
TRANS="variant card repeat case wave_pair threads wave_min wave_max bytes sha256"
READS="variant card repeat case wave_pair threads index exclude low high observed wrong"
FIELDS=TRANS.split()[:6]


def expected(name,guest,size,inputs):
    exclude,lo,hi=inputs
    if name=="number":
        lo,hi=0x80000001,6
    if name=="high":
        hi^=0x01100010
    def bit(i):
        if name=="compare":
            return i!=exclude
        if name=="tracked" and i==exclude:
            return False
        return ((lo+(hi<<32))>>((i%guest)))&1
    return "".join("1" if bit(i) else "0" for i in range(size))


def mismatch(a,b):
    return sum(x!=y for x,y in zip(a,b,strict=True))


def write(path,fields,rows):
    with path.open("x") as f:
        writer=csv.writer(f,delimiter="\t",lineterminator="\n")
        writer.writerow(fields.split())
        writer.writerows(rows)


def groups():
    for card,widths in CARDS.items():
        for variant,repeat in [("base",1),("fixed",1),("fixed",2),("base",2),("base",3),("fixed",3),("debug",1)]:
            yield card,widths,variant,repeat


def selections(widths,variant):
    for pair in widths:
        for size in [64,128]:
            for name in ARMS:
                if variant=="base" and name=="tracked":
                    continue
                yield name,pair,size


def collect(base,out,dxv):
    programs,results=[],[]
    out.mkdir()
    stats=Counter()
    wrong=Counter()
    for card,widths,variant,repeat in groups():
        home=base/f"{card}-{variant}-{repeat}"
        log=(home/"test.log").read_text()
        assert ("Found device: AMD" if card=="radeon" else "Found device: NVIDIA") in log
        assert "test result: ok. 1 passed;" in log and (home/"code").read_text().strip()=="0"
        rows=iter(row.split("\t") for row in log.splitlines() if row.startswith(("START\t","PROGRAM\t","READ\t")))
        for name,pair,size in selections(widths,variant):
            key=(variant,card,repeat,name,pair,size)
            tag=f"{name}-{pair}-{size}"
            assert next(rows)==["START",tag]
            mark,got,a,b,count=next(rows)
            assert (mark,got)==("PROGRAM",tag)
            path=home/"captures"/(tag+".dxil")
            data=path.read_bytes()
            assert len(data)==int(count)
            validated=sp.run([dxv,path],capture_output=True,check=True)
            assert b"Validation succeeded." in (validated.stdout+validated.stderr)
            programs.append((*key,a,b,count,sha256(data).hexdigest()))
            for n,inputs in enumerate(INPUTS):
                mark,got,idx,ex,lo,hi,seen=next(rows)
                assert (mark,got,int(idx))==("READ",tag,n)
                assert (int(ex),int(lo,16),int(hi,16))==inputs
                assert len(seen)==size and set(seen)<={"0","1"}
                want=expected(name,pair//100,size,inputs)
                errors=mismatch(seen,want)
                results.append((*key,n,ex,lo,hi,seen,errors))
                stats[card,variant]+=size
                wrong[card,variant]+=errors
        assert next(rows,None) is None
    write(out/"shaders.tsv",TRANS,programs)
    write(out/"reads.tsv",READS,results)
    for k,n in stats.items():
        print(k,n,wrong[k])
    print(len(programs),"validated compiled programs and",len(results),"dispatches")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    collect(*map(Path,sys.argv[1:]))

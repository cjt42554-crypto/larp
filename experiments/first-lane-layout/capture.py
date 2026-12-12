#!/usr/bin/env python3
"""Extract all raw words from the explicit first-lane dispatches and confirm the DXIL receipt."""
from pathlib import Path
import csv
from hashlib import sha256
from math import prod
import re
import subprocess as sp
import sys

from dimension import SHAPES,SEEDS

RUNNERS=("upstream-opt","numeric-opt","prototype-debug","prototype-opt","bounded-debug","bounded-opt")
CARDS={"nvidia":(3232,6432),"radeon":(3232,3264,6432,6464)}
P="card arm repeat pair shape type minimum maximum host_threads bytes sha256"
R="card arm repeat pair shape type seed threads wrong output_hex"
B="arm source lower alike buffer_tests executable"


def write(path,fields,rows):
    with path.open("x") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(fields.split())
        w.writerows(rows)


def schedule():
    for arm in RUNNERS:
        for i in (1,2,3):
            for card in CARDS:
                yield arm,i,card


def cases(card):
    for pair in CARDS[card]:
        for shape in SHAPES:
            for kind in ("uniform","varying"):
                yield pair,shape,kind


def dims(shape):
    return "x".join(map(str,shape))


def collect(src,out,dxv,receipts):
    out.mkdir()
    builds=[]
    for f in receipts:
        for row in csv.reader(f.open(),delimiter="\t"):
            assert len(row)==6 and row[0] in RUNNERS
            assert sha256((src/(row[0]+"-larp-shader.exe")).read_bytes()).hexdigest()==row[-1]
            builds.append(row)
    write(out/"builds.tsv",B,builds)
    programs=[]
    reads=[]
    verified=set()
    for arm,n,card in schedule():
        here=src/f"geo-{card}-{arm}-{n}"
        log=(here/"test.log").read_text()
        assert ("Found device: AMD" if card=="radeon" else "Found device: NVIDIA") in log
        failed=(here/"code").read_text().strip()=="101"
        assert ("test result: FAILED. 0 passed; 1 failed;" if failed else "test result: ok. 1 passed; 0 failed;") in log
        rows=iter(line.split("\t") for line in log.splitlines() if line.startswith(("DIM_PROGRAM\t","DIM_WORDS\t","DIM_READ\t")))
        wrong=0
        for pair,shape,kind in cases(card):
            tag=f"{kind}-{pair}-{dims(shape)}"
            key=(card,arm,n,pair,dims(shape),kind)
            control,name,lo,hi,threads,size=next(rows)
            assert control=="DIM_PROGRAM" and name==tag and re.fullmatch(r"\[\d+, \d+, \d+\]",threads)
            path=here/"captures"/(tag+".dxil")
            raw=path.read_bytes()
            assert raw[:4]==b"DXBC" and len(raw)==int(size)
            sig=sha256(raw).hexdigest()
            assert "Validation succeeded." in path.with_suffix(".dxil.validation").read_text()
            if sig not in verified:
                validated=sp.run([dxv,path],stdout=sp.PIPE,stderr=sp.STDOUT,check=True)
                assert b"Validation succeeded." in validated.stdout
                verified.add(sig)
            programs.append((*key,lo,hi,threads[1:-1].replace(", ","x"),size,sig))
            for seed in SEEDS:
                data=next(rows)
                count=next(rows)
                assert data[:3]==["DIM_WORDS",tag,f"{seed:08x}"] and len(data)==4
                assert count[:4]==["DIM_READ",tag,f"{seed:08x}",str(prod(shape))] and len(count)==5
                assert re.fullmatch("[0-9a-f]{"+str(8*prod(shape))+"}",data[3])
                reads.append((*key,*count[2:],data[3]))
                wrong+=int(count[-1])
        assert failed==bool(wrong) and next(rows,None) is None
    write(out/"programs.tsv",P,programs)
    write(out/"reads.tsv",R,reads)
    print(len(builds),"runner receipts,",len(programs),"container records,",len(verified),"distinct code digests and",len(reads),"readbacks.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use with assertions")
    inp,out,dxv,*records=map(Path,sys.argv[1:])
    collect(inp,out,dxv,records)

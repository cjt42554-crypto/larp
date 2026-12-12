#!/usr/bin/env python3
"""Check the additional first-lane experiment independently from the numeric-mask correction."""
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import re
import sys

from capture import ROOT,DATA,INPUTS,PROGS,FIELDS,RECEIPTS,series,expected,diff
from stage import PIN,stage
from verify import matches,model,control

LINEAR=ROOT/"linear"
TRIALS=("linear-opt","linear-debug")


def table(name,header):
    with (LINEAR/(name+".tsv")).open() as f:
        rows=csv.reader(f,delimiter="\t")
        assert next(rows)==header.split()
        for row in rows:
            assert len(row)==len(header.split())
            yield row


def check(repo=None):
    with (DATA/"programs.tsv").open() as f:
        ref={(r["case"],r["pair"],r["size"]):r["sha256"] for r in csv.DictReader(f,delimiter="\t")
             if r["variant"]=="complete-opt"}
    assert len(ref)==180
    programs=table("programs",PROGS)
    hashes=set()
    keys={}
    for v in TRIALS:
        raw=table(v,FIELDS)
        counted=0
        for card,rep,name,pair,size in series(v):
            common=[card,str(rep),name,str(pair),str(size)]
            data=next(programs)
            assert data[:6]==[v,*common]
            lo,hi,n,sha=data[6:]
            assert re.fullmatch("[0-9a-f]{64}",sha) and int(n)>1000
            needs=not control(name) or "_" in name
            width=pair%100
            assert (int(lo),int(hi))==((width,width) if needs else (0,4294967295))
            k=(name,str(pair),str(size))
            matches(keys,k,sha)
            hashes.add(sha)
            assert (sha!=ref[k])==(control(name) and "_" in name)
            for i,config in enumerate(INPUTS):
                row=next(raw)
                assert row[:6]==[*common,str(i)] and (int(row[6]),int(row[7],16),int(row[8],16))==config
                want=model(name,pair//100,size,config)
                assert row[9]==want==expected(name,pair,size,i) and row[10]=="0"
                counted+=size
        assert next(raw,None) is None and counted==403200
    assert next(programs,None) is None and len(hashes)==84 and len(keys)==180
    logs=list(table("builds",RECEIPTS))
    assert len(logs)==2 and {r[0] for r in logs}==set(TRIALS)
    for name,pin,*digests in logs:
        assert pin==PIN and all(re.fullmatch("[0-9a-f]{64}",d) for d in digests)
        if repo:
            with TemporaryDirectory() as tmp:
                assert stage(repo,Path(tmp),name)==[pin,*digests[:-1]]
    print("First-lane experiment only: 806,400 words, zero misses. 24 of 180 input keys changed, all with a compare and a first-lane read.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    check(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

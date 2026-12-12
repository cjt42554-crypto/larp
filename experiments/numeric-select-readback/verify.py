#!/usr/bin/env python3
"""Validate the direct readbacks, test-only builds and the two subsequent studies."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import csv
import re
import subprocess as sp
import sys

from observe import groups,selections,TRANS,READS,INPUTS,expected,mismatch
from stage import PIN,stage
from probe import variants

HERE=Path(__file__).resolve().parent
FIX="06e8798f3e9c76b8ba8e75fde53cc263900c2fde"
MAIN="83dd1af615c19d35ec785069f89cf1d80f44560e"


def table(filename,header):
    with (HERE/"results"/filename).open() as f:
        data=csv.reader(f,delimiter="\t")
        assert next(data)==header.split()
        yield from data


def check(repo=None):
    programs=table("shaders.tsv",TRANS)
    words=table("reads.tsv",READS)
    totals=Counter()
    errors=Counter()
    values={}
    for card,pairs,v,n in groups():
        for name,pair,size in selections(pairs,v):
            key=[v,card,str(n),name,str(pair),str(size)]
            r=next(programs)
            assert r[:6]==key
            lo,hi,b,digest=r[6:]
            w=pair%100
            assert (int(lo),int(hi))==((0,4294967295) if v=="base" or name=="compare" else (w,w))
            assert int(b)>1000 and re.fullmatch("[0-9a-f]{64}",digest)
            kind="all" if name=="compare" else "direct" if v=="base" else "layout"
            assert values.setdefault((kind,name,pair,size),digest)==digest
            for idx,inputs in enumerate(INPUTS):
                record=next(words)
                assert record[:7]==[*key,str(idx)]
                assert (int(record[7]),int(record[8],16),int(record[9],16))==inputs
                seen,wrong=record[10:]
                assert len(seen)==size and set(seen)<={"0","1"}
                want=expected(name,pair//100,size,inputs)
                assert int(wrong)==mismatch(seen,want)
                if int(wrong):
                    assert (card,pair,v)==("nvidia",6432,"base") and name!="compare"
                    assert seen==expected(name,32,size,inputs)
                totals[v]+=size
                errors[v]+=int(wrong)
    assert next(programs,None) is None and next(words,None) is None
    assert totals=={"base":100800,"fixed":120960,"debug":40320}
    assert errors=={"base":3645,"fixed":0,"debug":0}
    print("Direct study: 262,080 words and 3,645 baseline mismatches. No errors in the sampled direct selects after the layout change.")
    receipts=list(csv.reader((HERE/"results/builds.tsv").open(),delimiter="\t"))
    assert len(receipts)==4 and {r[0] for r in receipts}=={"base-debug","base-opt","fixed-debug","fixed-opt"}
    for label,pin,a,b,binary in receipts:
        assert pin==PIN and all(re.fullmatch("[0-9a-f]{64}",t) for t in (a,b,binary))
        if repo:
            with TemporaryDirectory() as tmp:
                assert stage(repo,Path(tmp),label)==[pin,a,b]
    if repo:
        assert variants("clang-21")+"\n"==(HERE/"encoded.txt").read_text()
        git=lambda *args:sp.check_output(["git","-C",repo,*args],text=True).strip()
        assert git("rev-parse",FIX+"^")==MAIN
        folder="crates/larp-shader/src/emit/"
        names=("lower.rs","buffer_tests.rs","alike.rs","partial_wave_tests.rs")
        assert set(git("diff","--name-only",MAIN,FIX).splitlines())=={folder+k for k in names if k!="buffer_tests.rs"}
        with (HERE/"consumer/results/builds.tsv").open() as f:
            r,=[row for row in csv.reader(f,delimiter="\t") if row[0]=="clean-debug"]
        assert r[2:-1]==[sha256(sp.check_output(["git","-C",repo,"show",FIX+":"+folder+k])).hexdigest() for k in names]
    for script in ("verify.py","suites.py","check_linear.py"):
        args=[repo] if repo and script!="suites.py" else []
        sp.run([sys.executable,"-B",HERE/"consumer"/script,*args],check=True)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    check(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

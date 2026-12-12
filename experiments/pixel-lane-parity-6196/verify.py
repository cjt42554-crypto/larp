#!/usr/bin/env python3
"""Check the published disassembly, test names, per-program receipts and optional Git pins."""
from pathlib import Path
from hashlib import sha256
import csv
import os
import re
import subprocess as sp
import sys
from capture import NAMES,STOCK,FIELDS
from replay import TEST,PINS,harness

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"evidence"
MAIN="8a86de912177b9271b9cd854f6706515b9d57d87"
FIX="49fd172816270c0de100a426fb587221241c870f"
LATER="83dd1af615c19d35ec785069f89cf1d80f44560e"
MERGE="f98b559924ea9e1f4372d2d6bf978d8922ccd25b"


def program(rev,name):
    base=DATA/(rev+"-"+name)
    text=base.with_suffix(".ll").read_text()
    validation=base.with_suffix(".txt").read_text()
    body,=re.findall(r"define void @main\(\) \{\n(.*?)\n\}",text,re.S)
    if rev=="original":
        assert "SV_Coverage" in validation and "Validation failed." in validation
        assert "COVERAGE" in text and body.strip()=="ret void"
        return
    assert "Validation succeeded." in validation and "SV_Coverage" not in text
    assert re.search(r"SV_Target\s+0\s+xyzw\s+0\s+TARGET\s+float\s+xyzw",text)
    dependent=set()
    stores=[]
    for line in body.splitlines():
        found=re.match(r"\s*(%\d+) = (.+)",line)
        if found:
            target,expression=found.groups()
            if "waveGetLaneIndex" in expression or dependent.intersection(re.findall(r"%\d+",expression)):
                dependent.add(target)
        if "storeOutput.f32" in line:
            channel,value=re.search(r"i32 5, i32 0, i32 0, i8 (\d), float (%\d+)\)",line).groups()
            assert value in dependent
            stores.append(int(channel))
    assert stores==[0,1,2,3] and "fmul float" in body and "uitofp" in body


def verify(repo=None):
    with (DATA/"programs.tsv").open() as f:
        items=list(csv.reader(f,delimiter="\t"))
    assert items.pop(0)==FIELDS.split()
    it=iter(items)
    hashes={}
    for rev in ("original","corrected"):
        for compiler in PINS:
            for name in NAMES:
                a,b,c,n,h,sha,status=next(it)
                assert (a,b,c)==(rev,compiler,name)
                assert re.fullmatch("[a-f0-9]{64}",h) and re.fullmatch("[a-f0-9]{64}",sha)
                assert int(n)>1000
                assert hashes.setdefault((rev,name),(int(n),h,sha))==(int(n),h,sha)
                assert status==("coverage-error" if name.startswith("ps_") and rev=="original" else "passed")
        for name in STOCK[-2:]:
            program(rev,name)
    assert next(it,None) is None
    for name in NAMES:
        assert (hashes["original",name]==hashes["corrected",name])==(not name.startswith("ps_"))
    print("44 program records, two matched pairs of invalid original pixel shaders, all 22 corrected outputs valid.")
    print("Verified four lane-dependent stores for each corrected pixel variant.")
    with (DATA/"tests.tsv").open() as f:
        rows=list(csv.DictReader(f,delimiter="\t"))
    for which,n in [("fix",253),("merge",254)]:
        subset=[r for r in rows if r["tree"]==which]
        assert len(subset)==len({(r["suite"],r["test"]) for r in subset})==n+6
        assert sum(r["status"]=="ok" for r in subset)==n
        assert sum(r["status"]=="ignored" for r in subset)==6
        assert not any("repeated_register_operand_parity" in r["test"] for r in subset)
    print("Verified 253 and 254 passing default tests, with 6 ignored per tree.")
    if repo:
        def git(*args):
            return sp.check_output(["git","-C",repo,*args],text=True).strip()
        assert git("rev-parse",FIX+"^")==MAIN and git("diff","--name-only",MAIN,FIX)==TEST
        assert git("diff","--numstat",MAIN,FIX).split()[:2]==["3","3"]
        assert git("rev-parse",PINS["after"]+"^")==PINS["before"]
        assert git("merge-tree","--write-tree",LATER,FIX)==MERGE
        assert git("show",MERGE+":"+TEST)==git("show",FIX+":"+TEST)
        os.environ.pop("PARITY_BODY",None)
        for name,rev in [("original",MAIN),("corrected",FIX)]:
            contents=git("show",rev+":"+TEST)
            fixture=harness(repo,name=="corrected")
            extra=(ROOT/"vcc-diagnostic.rs").read_text()
            assert fixture.endswith(extra)
            left,right=fixture.removesuffix(extra).split("        if let Some(dir)")
            tail=right.split("\n        }\n",1)[1]
            assert (left+tail).strip()==contents
            for case in STOCK:
                n,h,_=hashes[name,case]
                assert f'("{case}", {n}, "{h}")' in contents
            wanted=dict(original="3306d4736e23d2c193667ed8dbe3f8d88d21db26664dc20a703a2ef55f2b70f5",
                        corrected="2b8fad5cb237f46ca0aeaab4982648a8758fd7a4c04e827dd29eb145e9b3c95d")
            assert sha256(harness(repo,name=="corrected").encode()).hexdigest()==wanted[name]
        print("Matched all nine stock lengths and BLAKE3 values per signature, harness hashes, merge and file scope.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use with assertions enabled")
    verify(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

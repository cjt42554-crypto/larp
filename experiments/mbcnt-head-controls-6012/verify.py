#!/usr/bin/env python3
"""Check the named Linux and Wine runs and the two independent lane-index observations."""
import csv
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import subprocess as sp
import sys

from capture import NAME,CARDS
from control_report import classify
from controls import VARIANTS
from stage import PARENT,HEAD,stage

HERE=Path(__file__).resolve().parent
DATA=HERE/"evidence"


def rows(name):
    with (DATA/(name+".tsv")).open() as f:
        return list(csv.DictReader(f,delimiter="\t"))


def verify(repo=None):
    sp.run([sys.executable,"-B",HERE/"check.py"],check=True)
    builds=rows("builds")+rows("control-builds")
    assert len(builds)==10 and {r["arm"] for r in builds}=={"main","head","trace","width","rows","moved",*VARIANTS}
    for r in builds:
        assert r["pin"]==(PARENT if r["arm"]=="main" else HEAD)
        for k in ("buffer_tests_sha256","executable_sha256"):
            assert re.fullmatch("[a-f0-9]{64}",r[k])
        if repo:
            with TemporaryDirectory() as root:
                assert stage(repo,Path(root),r["arm"])==[r["pin"],r["buffer_tests_sha256"]]
    expected=[]
    for card in CARDS:
        for i in range(1,9):
            for j,arm in enumerate(("main","head") if i%2 else ("head","main"),1):
                fail=card=="radeon" and arm=="main"
                expected.append([card,str(i),str(j),arm,"failed" if fail else "passed",
                                 "36" if fail else "NA","5" if fail else "NA","NA","NA"])
        for i in range(1,4):
            expected.append([card,str(i),"NA","trace","passed","NA","NA","5","7"])
    assert [list(r.values()) for r in rows("focus")]==expected
    print("32 unmodified focused runs and 6 tracing runs matched.")
    paths={}
    seen=set()
    for row in rows("controls"):
        card,arm,rec,route,status,lo,hi,dxv,size,sha,irhash=row.values()
        assert (card,arm) not in seen and card in CARDS and arm in VARIANTS
        seen.add((card,arm))
        assert rec==str(arm in ("live","overwritten")).lower()
        assert status==("failed" if arm=="literal" else "passed")
        assert (lo,hi)==(("NA","NA") if arm=="literal" else ("5","7"))
        assert dxv=="passed" and int(size)>200 and re.fullmatch("[0-9a-f]{64}",sha)
        listing=(DATA/"ir"/(arm+".ll")).read_bytes()
        assert sha256(listing).hexdigest()==irhash
        assert classify(listing.decode())==route==("lane-umin32-add5-store" if arm=="live" else "constant-5")
        assert paths.setdefault(arm,(sha,irhash))==(sha,irhash)
    assert len(seen)==8 and len(set(paths.values()))==3 and paths["literal"]==paths["values"]
    print("8 diagnostic runs, 3 validated low-word containers. Checked the lane-to-store path.")
    suites=rows("suites")
    assert len(suites)==len({r["test"] for r in suites})==293
    for which,p,h,ign in [("linux",218,218,5),("radeon",281,282,6),("nvidia",284,284,6)]:
        a,b=which+"_main",which+"_head"
        for key,n in [(a,p),(b,h)]:
            c=Counter(row[key] for row in suites)
            assert c["passed"]==n and c["ignored"]==ign
            assert c["absent"]==(70 if which=="linux" else 2)
            assert set(c)<={"passed","ignored","absent","failed"}
        diff=[(r["test"],r[a],r[b]) for r in suites if r[a]!=r[b]]
        assert diff==([(NAME,"failed","passed")] if which=="radeon" else [])
    print("Six suites matched. Only the Radeon mbcnt outcome changed.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    verify(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

#!/usr/bin/env python3
"""Recompute the expected membership, path, warm work and physical creation matrix."""
from collections import Counter,defaultdict
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import re
import subprocess as sp
import sys

import build,driver_build,recheck
from run import START,KNOBS,COLUMNS,NEG
from capture import PHYS,CALLS

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"results"
TARGETS={"LARP_ALIAS_SHARE","LARP_FG_MIDFRAME","LARP_KEPT_MIPS_MB"}
RETAIN={"LARP_PRELOAD","LARP_SUBRENDER_WORKERS","baseline","reopen","seed"}
ROUTES=("graphics","quad","rectangles","mesh","no-ps","compute")
CONTROLS=("root","places","pixel","order","kind","rtv","compute-alt")
DEVICE=("graphics","pixel","rtv","compute","cs-other")
ARMS=tuple(build.PINS)


def rows(filename,cols):
    with (DATA/(filename+".tsv")).open() as f:
        header,*values=csv.reader(f,delimiter="\t")
    assert header==cols.split()
    assert all(len(row)==len(header) for row in values)
    return [dict(zip(header,v,strict=True)) for v in values]


def key(width,x):
    assert re.fullmatch("[0-9a-f]{%d}"%width,x),x
    return x


def series(repetition):
    steps=list(KNOBS)
    if repetition==2:
        steps.reverse()
    return ["seed","baseline",*steps,"reopen"]


def phases(hardware):
    for arm,rep in product(ARMS[:2] if hardware else ARMS,(1,2)):
        for index,name in enumerate(series(rep)):
            yield arm,str(rep),str(index),name


def same(table,identity,value):
    assert table.setdefault(identity,value)==value,(identity,value,table[identity])


def test(hardware):
    labels={}
    headers=defaultdict(dict)
    translations=defaultdict(dict)
    locations={}
    totals=defaultdict(Counter)
    expected_calls=[]
    raw=rows("driver" if hardware else "paths",PHYS if hardware else COLUMNS)
    view=iter(raw)
    for arm,rep,index,phase in phases(hardware):
        seed=phase=="seed"
        retained=phase in RETAIN or (arm=="alias" and phase=="LARP_ALIAS_SHARE")
        on_list=not seed and retained
        alters_translation=phase=="LARP_SHADER_LOOP_LIMIT" or (hardware and phase=="LARP_HOST_FLOAT")
        for layout,route in product(["device"] if hardware else ["windows","wine"], DEVICE if hardware else ROUTES):
            r=next(view)
            assert list(r.values())[:4]==[arm,rep,index,phase] and r["route"]==route
            same(labels,route,key(32,r["name"]))
            head=headers[arm,layout]
            setting=translations[arm,layout]
            same(head,"seed" if retained else phase,key(64,r["header"]))
            same(setting,phase if alters_translation else "seed",key(64,r["translation"]))
            resident=route in ("compute","cs-other")
            skip=on_list and not resident
            passed=not seed and not resident and not skip
            assert [r[f] for f in ("listed","skip","passed")]==[str(b).lower() for b in (on_list,skip,passed)],r
            if phase in TARGETS:
                totals[arm]["load" if resident else "skip" if skip else "pass"]+=1
            if not hardware:
                assert layout==r["layout"]
                folder,bucket,leaf=r["relative"].split("/")
                same(locations,layout,folder)
                assert bucket==r["name"][:2] and leaf==r["name"][2:]
                assert folder==("blobs-1111111111111111" if layout=="wine" else "blobs-windows-v1-"+"a1"*32+"-000000000000000a-plain")
                assert [r[k] for k in ("present","described")]==[str(b).lower() for b in (not seed,not skip)]
                assert (r["compiled"],r["loaded"])==(str(int(seed)),str(int(not seed and resident)))
            else:
                assert re.fullmatch("blobs-[a-f0-9]{16}",r["folder"])
                same(locations,layout,r["folder"])
                kind="compute" if resident else "graphics"
                assert int(r["bytes"])==(7872 if resident else 15344)
                if seed or resident:
                    expected_calls.append([arm,rep,index,phase,route,"warm",kind,r["name"],"0" if seed else r["bytes"],"true"])
                expected_calls.append([arm,rep,index,phase,route,"resident",kind,r["name"],r["bytes"],"true"])
    assert next(view,None) is None
    assert len({v for h in headers.values() for v in h.values()})==sum(map(len,headers.values()))
    for table in translations.values():
        assert len(set(table.values()))==(3 if hardware else 2)
    if hardware:
        calls=rows("callbacks",CALLS)
        assert [list(r.values()) for r in calls]==expected_calls
        assert len(raw)==220 and len(calls)==320
        assert sum(r["bytes"]=="0" for r in calls)==20
        assert sum(r["bytes"]!="0" and r["phase"]=="seed" for r in calls)==20
        assert sum(r["phase"]!="seed" for r in calls)==280
        assert sum(r["phase"] in TARGETS for r in calls)==84
        print("220 cases, 320 successful creation callbacks including 280 cross-process cached calls, 84 for target switches.")
    else:
        controls=rows("controls",NEG)
        expected=[(*p,c) for p in phases(False) for c in CONTROLS]
        assert len(raw)==792 and len(controls)==462
        for r,want in zip(controls,expected,strict=True):
            assert tuple(r.values())[:-1]==want
            same(labels,r["control"],key(32,r["name"]))
        print("792 derived paths, 462 negative naming controls and 2 simulated driver layouts.")
    assert len(set(labels.values()))==len(labels)==(5 if hardware else 13)
    for arm,n in totals.items():
        size=6 if hardware else 20
        saved=size if arm=="alias" else 0
        assert n==Counter(load=12,skip=saved,**{"pass":size*3-saved})
        print(arm,dict(n))


def sources(repo):
    for prefix,install,count,arms in (("",build.install,3,ARMS),("device-",driver_build.install,4,ARMS[:2])):
        with (DATA/(prefix+"inputs.tsv")).open() as f:
            entries=list(csv.reader(f,delimiter="\t"))
        assert tuple(r[0] for r in entries)==arms
        for arm,pin,*hashes in entries:
            assert pin==build.PINS[arm] and len(hashes)==count+1
            for h in hashes:
                key(64,h)
            if repo:
                if arm!="main":
                    branch=build.ALIAS if arm=="alias" else build.SCOPES
                    assert git(repo,"merge-tree","--write-tree",build.BASE,branch)==pin
                with TemporaryDirectory() as tmp:
                    p=Path(tmp)
                    with sp.Popen(["git","-C",repo,"archive",pin,"crates/larp-gpu/src"],stdout=sp.PIPE) as proc:
                        sp.run(["tar","-C",p,"-xf","-"],stdin=proc.stdout,check=True)
                        assert proc.wait()==0
                    assert install(p)==hashes[:-1]
    logs=(DATA/"merges.txt").read_text().splitlines()
    assert len(logs)==6
    for pos,(label,(pin,tree)) in enumerate(recheck.EXPECTED.items()):
        n=22 if label=="scope" else 16
        lines=(DATA/(label+"-names.txt")).read_text().splitlines()
        assert len(lines)==len(set(lines))==n+4
        assert sum(s.startswith("pipeline::manifest::tests::") for s in lines)==n
        for suffix in recheck.REGRESSIONS:
            assert sum(s.endswith("::"+suffix) for s in lines)==1
        identity,exe,summary=logs[3*pos:3*pos+3]
        name,merge,blob=identity.split()
        assert (name,merge)==(label,tree)
        key(40,blob)
        assert exe.startswith("executable ")
        key(64,exe.split()[1])
        assert summary==f"passed {n} manifest tests and 4 rectangle regressions"
        if repo:
            assert git(repo,"merge-tree","--write-tree",pin,recheck.RECT)==tree
            for obj in (pin,tree):
                assert git(repo,"rev-parse",obj+":"+recheck.FILE)==blob
    print("Two independent #6194 trial merges, 26 and 20 passing names. Five fixture source receipts checked.")


def git(repo,*args):
    return sp.check_output(["git","-C",repo,*args],text=True).strip()


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    assert list(START)==list(KNOBS) and all(START[x]!=KNOBS[x] for x in KNOBS)
    test(False)
    test(True)
    sources(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

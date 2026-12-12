#!/usr/bin/env python3
"""Validate a saved 48-block schedule, compiler outputs and paired translation times."""
from pathlib import Path
from statistics import median
from collections import Counter
import re
import sys

from capture import write
from cost_run import ARMS,TITLES,BLOCKS,COLUMNS,CODE,schedule
from suites import table,DATA

HEADER="title comparison blocks baseline_us candidate_us delta_us paired_pct faster equal slower first_pct last_pct forward_pct reverse_pct"


def calculate(dest):
    programs=table(dest/"cost-code.tsv",CODE)
    raw=table(dest/"cost-runs.tsv",COLUMNS)
    assert len(programs)==len(ARMS)*len(TITLES)==108
    assert [(x[0],x[1]) for x in programs]==[(arm,k) for arm in ARMS for k in TITLES]
    info={(x[0],x[1]):x[2:] for x in programs}
    seen={}
    for arm,title,size,sig,bound,barriers,first in programs:
        assert re.fullmatch("[0-9a-f]{64}",sig) and int(size)>0
        kind,n,g,h=title.split("-")
        n=int(n)
        varies=kind in ("varying","mixed")
        pinned=arm!="prior" and varies
        split=pinned and (g,h)==("64","32")
        live=n if kind=="varying" else 1
        assert int(bound)==(min(int(g),int(h)) if pinned else 0)
        assert int(barriers)==(1+2*live if split else 0)
        calls={"plain":0,"constant":min(n,4),"varying":n,"mixed":min(n-1,4)+1}
        assert int(first)==calls[kind]+int(pinned)
        assert (info[arm,title]==info["prior",title])==(not pinned)
        if arm=="cached":
            assert info[arm,title]==info["trial",title]
    assert len(raw)==5184
    results={}
    orders={}
    records=iter(raw)
    for b,seq,pos,rev,arm in schedule():
        assert orders.setdefault(b,(seq.split("-"),rev))==(seq.split("-"),rev)
        for title in TITLES[::(-1 if rev else 1)]:
            x=next(records)
            assert x[:6]==[str(b),seq,str(pos),str(rev),arm,title]
            count,elapsed,size,digest=x[6:]
            assert int(count)=={"1":96,"16":32,"64":12}[title.split("-")[1]]
            assert int(elapsed)>0 and size==info[arm,title][0] and re.fullmatch("[0-9a-f]{64}",digest)
            assert seen.setdefault((arm,title),digest)==digest
            assert (b,arm,title) not in results
            results[b,arm,title]=int(elapsed)/int(count)/1000
    assert next(records,None) is None and sum(int(r[6]) for r in raw)==241920
    assert len(orders)==BLOCKS==48
    counts=Counter(("-".join(o),d) for o,d in orders.values())
    assert len(counts)==12 and set(counts.values())=={4}
    for title in TITLES:
        assert seen["trial",title]==seen["cached",title]
        assert (seen["prior",title]==seen["cached",title])==(title.split("-")[0] in ("plain","constant"))
        for before,after in (("prior","cached"),("trial","cached"),("prior","trial")):
            first=[]; last=[]; forward=[]; reverse=[]
            base=[]; candidate=[]; differences=[]; changes=[]
            for b,(order,rev) in orders.items():
                x,y=results[b,before,title],results[b,after,title]
                pct=100*(y/x-1)
                base.append(x)
                candidate.append(y)
                differences.append(y-x)
                changes.append(pct)
                (first if order.index(after)<order.index(before) else last).append(pct)
                (reverse if rev else forward).append(pct)
            assert all(len(q)==BLOCKS//2 for q in (first,last,forward,reverse))
            data=lambda *groups:[f"{median(values):.6f}" for values in groups]
            yield [title,f"{after}_vs_{before}",str(BLOCKS),*data(base,candidate,differences,changes),
                   str(sum(v<0 for v in differences)),str(differences.count(0)),str(sum(v>0 for v in differences)),
                   *data(first,last,forward,reverse)]


def check(dest=DATA):
    expected=list(calculate(dest))
    assert table(dest/"cost-summary.tsv",HEADER)==expected
    print("Validated 108 containers' recorded properties, 144 processes, 5,184 timed batches and 241,920 translations.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use with assertions")
    if len(sys.argv)==2:
        folder=Path(sys.argv[1])
        write(folder/"cost-summary.tsv",HEADER,calculate(folder))
        check(folder)
    else:
        check()

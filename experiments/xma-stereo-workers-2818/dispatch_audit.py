#!/usr/bin/env python3
"""Read the standalone dispatch counter probes or check the shipped observations."""
import csv
from itertools import product
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"kit"))
import matrix

HEADER="platform arm mode scenario voices ring batch ticks workers demand delivered overlap mono stereo".split()
CASES=list(product(["linux","wine"],["base","head"],["auto","scalar"],
                   ["idle","balanced","even","odd"],["16","96"]))


def collect(path,output):
    names={"-".join(k)+".txt" for k in CASES}
    assert names=={p.name for p in path.glob("*.txt")}
    with output.open("x") as f:
        writer=csv.writer(f,delimiter="\t",lineterminator="\n")
        writer.writerow(HEADER)
        for key in CASES:
            host,arm,mode,case,voices=key
            lines=(path/("-".join(key)+".txt")).read_text().splitlines()
            data=matrix.verify("\n".join(t for t in lines if t.startswith(("RUN ","PHASE ","VOICE "))),arm,False)
            assert data["target"]==("host" if host=="linux" else "x86_64-pc-windows-gnu")
            assert data["scenario"]==case and data["voices"]==voices
            calls,=[s for s in lines if s.startswith("CALLS ")]
            scalar,*counts=re.fullmatch(r"CALLS scalar=(true|false) overlap=(\d+) mono=(\d+) stereo=(\d+)",calls).groups()
            assert scalar==str(mode=="scalar").lower()
            writer.writerow([*key,*[data[k] for k in HEADER[5:11]],*counts])


def verify(path):
    with path.open() as f:
        header,*rows=csv.reader(f,delimiter="\t")
    assert header==HEADER and [tuple(r[:5]) for r in rows]==CASES
    calls=0
    for row in rows:
        host,arm,mode,case,voices=row[:5]
        ring,batch,ticks,workers,demand,delivered,overlap,mono,stereo=map(int,row[5:])
        assert (ring,batch,ticks,workers)==(12 if voices=="16" else 4,4,20,1 if arm=="base" else 2)
        assert demand==delivered==(0 if case=="idle" else int(voices)*ticks*batch)
        assert overlap==2*stereo==(demand//4 if mode=="auto" else 0)
        assert mono==0
        calls+=stereo
    print(len(rows),"independent counter processes,",2*calls,"window calls and",calls,"stereo calls")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    path=HERE/"results"/"dispatch.tsv"
    if len(sys.argv)>1:
        path=Path(sys.argv[2])
        collect(Path(sys.argv[1]),path)
    verify(path)

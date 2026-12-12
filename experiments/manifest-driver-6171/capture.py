#!/usr/bin/env python3
"""Keep only numerical PSO observations and synthetic path components."""
from itertools import product
from pathlib import Path
import csv
import sys
from run import COLUMNS,NEG,write

PHYS="arm repetition sequence phase route header translation folder name bytes listed skip passed"
CALLS="arm repetition sequence phase route request kind name bytes accepted"


def take(base,result):
    result.mkdir(exist_ok=False)
    for file,header in [("paths.tsv",COLUMNS),("controls.tsv",NEG)]:
        combined=[]
        for arm,rep in product(("main","alias","scopes"),(1,2)):
            with (base/f"{arm}-series{rep}"/file).open() as f:
                columns,*rows=csv.reader(f,delimiter="\t")
            assert columns==header.split()
            combined.extend(rows)
        write(result/file,header,combined)
    observations=[]
    calls=[]
    for arm,rep,idx in product(("main","alias"),(1,2),range(11)):
        path=base/f"device-{arm}"/f"run{rep}"/f"{idx:02d}.txt"
        text=path.read_text()
        assert "Found device: NVIDIA" in text and "test result: ok. 1 passed; 0 failed;" in text
        key=(arm,rep,idx)
        scope=None
        case=None
        count=0
        for line in text.splitlines():
            tag,*row=line.split("\t")
            if tag=="DEVICE":
                card,scope=row
                assert card=="10de:2d59"
            if tag=="BEGIN":
                phase,route,request=row
                assert (request=="warm" and case is None) or (request=="resident" and case==(phase,route))
                case=phase,route
            if tag=="CREATE":
                assert case is not None
                calls.append((*key,*case,request,*row))
            if tag=="DRIVER":
                assert tuple(row[:2])==case and row[4]==scope and request=="resident"
                observations.append((*key,*row))
                case=None
                count+=1
        assert case is None and count==5
    write(result/"driver.tsv",PHYS,observations)
    write(result/"callbacks.tsv",CALLS,calls)
    print(len(observations),"device scenarios,",len(calls),"creation calls")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    take(*map(Path,sys.argv[1:]))

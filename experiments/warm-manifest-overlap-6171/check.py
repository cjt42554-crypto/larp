#!/usr/bin/env python3
"""Check all cells explicitly, including negative controls and both layout names."""
from pathlib import Path
import csv
import re
import sys
from prepare import PINS

HERE=Path(__file__).resolve().parent
EXPECTED={"main":17,"6192":17,"6194":18,"5928":22,"5926":25,"5983":23,"combined-v1":18,"combined-v2":24}
KEYS=("LARP_ALIAS_SHARE","LARP_ARENA_KEEP","LARP_FG_MIDFRAME","LARP_KEPT_MIPS_MB")
UNCHANGED=("LARP_PRELOAD","LARP_LOG_EXAMPLE","LARP_DATA_DIR")
CONTROL="LARP_UNCLASSIFIED_CONTROL"


def check(data):
    def rows(name):
        with (data/(name+".tsv")).open() as f:
            r=csv.reader(f,delimiter="\t")
            next(r)
            return list(r)
    def require(test,key):
        if not test:
            raise ValueError(key)
    def equal(name,expected):
        values=rows(name)
        require(len(values)==len(expected),f"wrong number of {name} rows")
        for got,want in zip(values,expected,strict=True):
            require(got==list(map(str,want)),f"{name} received {got} expected {want}")
    def retained(arm,key):
        if key in UNCHANGED:
            return True
        if key==KEYS[0]:
            return arm in ("6192","combined-v1","combined-v2")
        if key==KEYS[1]:
            return arm in ("6194","combined-v1","combined-v2")
        return False
    def flag(v):
        return "true" if v else "false"
    all_keys=KEYS+UNCHANGED+tuple(k+"_EXTRA" for k in KEYS)+(CONTROL,"VKD3D_CONFIG")
    entries,disks,tests=[],[],[]
    for arm,number in EXPECTED.items():
        for key in all_keys:
            hit=retained(arm,key)
            for spelling in (key,key.lower(),key.replace("LARP","LaRp").replace("VKD3D","VkD3D")):
                entries.append((arm,spelling,flag(hit),flag(hit),"Skip" if hit else "Normal"))
        for layout in ("native-layout","wine-layout"):
            for key in KEYS+("LARP_PRELOAD",CONTROL):
                hit=retained(arm,key)
                disks.append((arm,layout,key,flag(hit),flag(not hit),0,1))
        for kind,extra in (("entry",0),("disk",1)):
            tests.append((kind,arm,number+extra,int(arm=="5926")))
    tests.extend([("trial","alias",22,0),("trial","patched",23,0)])
    equal("entries",entries)
    equal("disk",disks)
    equal("errors",[("E0308",f"crates/larp-gpu/src/pipeline/manifest.rs:{line}:51") for line in (1019,1028)])
    suites=rows("tests")
    require([r[:4] for r in suites]==[list(map(str,test)) for test in tests],"unexpected test suite totals")
    require(all(len(r)==5 and int(r[-1])>0 for r in suites),"expected a filtered run")
    base=dict(PINS,**{"combined-v1":PINS["6194"],"combined-v2":"3b8a04264071e81ca1fa620640e050b0d46097e1"})
    for table,k in (("inputs",3),("probes",1)):
        recorded=rows(table)
        require([row[0] for row in recorded]==list(EXPECTED),table)
        for row in recorded:
            arm=row[0]
            if k==3:
                version="v2" if arm in ("5983","combined-v2") else "v1"
                require(row[1:3]==[base[arm],version],arm)
            require(len(row)==(5 if k==3 else 4) and all(re.fullmatch(r"[0-9a-f]{64}",h) for h in row[k:]),arm)
    print(f"{len(entries)} classifications checked in both suites, {len(disks)} disk cases, {len(tests)} test runs, 2 expected type errors")
    print("Warm description closure entered:",sum(row[4]=="true" for row in disks))
    print("Warm creation callbacks: 0. Resident payloads accepted:",len(disks))


if __name__=="__main__":
    check(Path(sys.argv[1]) if len(sys.argv)>1 else HERE/"results")

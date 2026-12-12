#!/usr/bin/env python3
"""Extract numerical receipts, respecting libtest failures and actual device selections."""
import csv
import re
from hashlib import sha256
from pathlib import Path
import sys

ARMS=("base","guarded","direct","integer","cross")
CARDS={"radeon":("1002","13c0",64),"nvidia":("10de","2d59",32)}
REAL="real-host-configuration"
OFF="forced-operand-form-off"
NARROW="forced-translator-wave32"
PROGRAMS={"signed-signed":4,"signed-unsigned":3,"dynamic":14,"left-negative-constant":4,
          "right-positive-constant":4,"left-literal-zero":6,"right-literal-zero":6,"right-literal-negzero":6}


def require(test, note):
    if not test:
        raise ValueError(note)


def write(loc,name,fields,items):
    with (loc/(name+".tsv")).open("w") as f:
        out=csv.writer(f,delimiter="\t",lineterminator="\n")
        out.writerow(fields.split())
        out.writerows(items)


def grab(root,dest):
    dest.mkdir(exist_ok=True)
    strict,pairs,errors,profiles=[],[],[],[]
    expected_keys={(a,c,k) for a in ARMS for c in CARDS for k in ("strict","pairs")}
    for index,folder in enumerate(("readback","readback2","readback3"),1):
        location=root/folder
        with (location/"exits.tsv").open() as f:
            lines=list(csv.reader(f,delimiter="\t"))
        require(len(lines)==20 and {tuple(row[:3]) for row in lines}==expected_keys,"incomplete process log")
        exits={tuple(row[:3]):row[3] for row in lines}
        for arm in ARMS:
            for card,(vendor,device,maximum) in CARDS.items():
                key=(index,arm,card)
                def read(kind):
                    text=(location/f"{card}-{arm}-{kind}.log").read_text()
                    require(text.count("running 1 test")==1 and "SKIP " not in text,key)
                    state=exits[(arm,card,kind)]
                    require(state in ("0","101"),state)
                    phrase="ok. 1 passed; 0 failed;" if state=="0" else "FAILED. 0 passed; 1 failed;"
                    require(f"test result: {phrase}" in text,(key,kind))
                    return text,int(state)
                text,rc=read("strict")
                require(f"DEVICE revision={arm} vendor={vendor} device={device} wave_min=32 wave_max={maximum} wine=true" in text,key)
                totals=0
                for profile in ([REAL,OFF,NARROW] if card=="radeon" else [REAL]):
                    marker,=[s for s in text.splitlines() if "PROFILE revision=" in s and f"name={profile} " in s]
                    tags=dict(re.findall(r"(\w+)=([^ ]+)",marker))
                    require(tags["revision"]==arm and tags["nvidia"]==str(card=="nvidia").lower(),key)
                    actual=profile==REAL
                    require(tags["mode"]==("physical-actual" if actual else "physical-forced-translation"),profile)
                    prefix=(*key,profile)
                    profiles.append((*prefix,tags["declared_wave_max"],tags["host_float"],tags["enabled"]))
                    rows=re.findall(rf"READBACK profile={profile} program=(\S+) cases=(\d+) failures=(\d+) dxil_bytes=(\d+)",text)
                    require(len(rows)==8 and {name:int(n) for name,n,_,_ in rows}==PROGRAMS,prefix)
                    local=0
                    for name,n,failures,size in rows:
                        fail=re.findall(rf"MISMATCH profile={profile} program={name} a=(\w+) b=(\w+) got=(\w+) expected=(\S+)",text)
                        require(len(fail)==int(failures) and int(size)>0,prefix)
                        strict.append((*prefix,name,n,failures,size))
                        errors.extend((*prefix,name,*entry) for entry in fail)
                        local+=len(fail)
                    require(f"profile={profile} checked=47 failures={local}" in text,prefix)
                    totals+=local
                require(rc==(101 if totals else 0),key)
                text,rc=read("pairs")
                require(f"ADAPTER {vendor}:{device} {maximum}" in text,key)
                rows=re.findall(r"READBACK (ss|su|us|uu) ([027]) (\d+) (\d+) (\d+)",text)
                require(len(rows)==12,key)
                pairs.extend((*key,*row) for row in rows)
                total=sum(int(n) for _,_,n,_,_ in rows)
                bad=sum(int(s)+int(o) for _,_,_,s,o in rows)
                require(total==9408 and f"RESULT 9408 {bad}" in text and rc==(101 if bad else 0),key)
    write(dest,"profiles","run arm card profile max_width float_bits selected",profiles)
    write(dest,"strict","run arm card profile program cases wrong bytes",strict)
    write(dest,"mismatches","run arm card profile program a b got expected",errors)
    write(dest,"integer","run arm card conversions float_bits cases minus_zero other_wrong",pairs)
    dxil=[]
    for arm in (*ARMS,"keyed"):
        source=root/("profile-export" if arm=="keyed" else "dumps")/arm
        for f in sorted(source.glob("*.dxil")):
            receipt=f.with_suffix(".dxil.validation")
            require("Validation succeeded." in receipt.read_text(),f.name)
            label=f.stem.removeprefix(arm+"-")
            profile,=[k for k in ("amd-wave64-wine","amd-wave64-form-off","amd-unknown","amd-wave32","nvidia-wave32") if label.startswith(k+"-")]
            dxil.append((arm,profile,label.removeprefix(profile+"-"),f.stat().st_size,sha256(f.read_bytes()).hexdigest()))
    write(dest,"dxil","arm profile program bytes sha256",dxil)
    (dest/"cache.tsv").write_bytes((root/"key-replay/results.tsv").read_bytes())


if __name__=="__main__":
    grab(*map(Path,sys.argv[1:]))

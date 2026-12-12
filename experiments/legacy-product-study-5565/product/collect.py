#!/usr/bin/env python3
"""Extract numerical receipts, respecting libtest failures and actual device selections."""
import csv
import re
from hashlib import sha256
from pathlib import Path
import sys

FIRST=("base","source","bits","float","add","mad")
SECOND=("umin","hybrid","mixbits")
ARMS=FIRST+SECOND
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


def grab(root,dest,exact=False):
    groups=[(("original","candidate"),"exact")] if exact else [(FIRST,"answer"),(SECOND,"extra")]
    series_names={arm:tag for arms,tag in groups for arm in arms}
    dest.mkdir(exist_ok=True)
    strict,pairs,errors,profiles=[],[],[],[]
    for index in range(1,4):
        exits={}
        for arms,tag in groups:
            expected={(a,c,k) for a in arms for c in CARDS for k in ("strict","pairs")}
            with (root/(tag+str(index))/"exits.tsv").open() as f:
                lines=list(csv.reader(f,delimiter="\t"))
            require(len(lines)==len(expected) and {tuple(row[:3]) for row in lines}==expected,"incomplete process log")
            exits.update({tuple(row[:3]):row[3] for row in lines})
        for arm in series_names:
            location=root/(series_names[arm]+str(index))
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
    for arm in series_names:
        for card in CARDS:
            path=root/"container"/arm/card
            for file in sorted(path.glob("*.dxil")):
                require("Validation succeeded." in Path(str(file)+".validation").read_text(),file.name)
                ir=Path(str(file)+".ll").read_text()
                counts=[len(re.findall(pattern,ir,re.MULTILINE)) for pattern in (
                    r" = fmul ",r" = fadd ",r" = fcmp ",r" = icmp ",r" = select ",
                    r" = call .+ @dx\.op\.binary\.i32\(i32 40,",
                    r" = call .+ @dx\.op\.tertiary\.f32\(i32 46,")]
                dxil.append((arm,card,file.stem,file.stat().st_size,sha256(file.read_bytes()).hexdigest(),*counts))
    write(dest,"chain","arm card program bytes sha256 fmul fadd fcmp icmp select umin fmad",dxil)


if __name__=="__main__":
    if len(sys.argv)>3 and sys.argv[3:]!=["--exact"]:
        raise ValueError("expected --exact")
    grab(Path(sys.argv[1]),Path(sys.argv[2]),exact=len(sys.argv)==4)

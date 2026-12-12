#!/usr/bin/env python3
"""Collect the recording-side marker, actual DXIL operation path and physical observations."""
from pathlib import Path
import csv
import re
import sys
from hashlib import sha256
from capture import CARDS,NAME,test,write
from controls import VARIANTS


def classify(text):
    calls=re.findall(r"^\s*(%\d+) = call i32 @dx\.op\.waveGetLaneIndex\(i32 111\)",text,re.M)
    line,=[s.strip() for s in text.splitlines() if "call void @dx.op.rawBufferStore.i32(" in s]
    args=line.split("(",1)[1].split(")",1)[0].split(", ")
    assert args[0]=="i32 140" and args[4].startswith("i32 ")
    value=args[4][4:]
    if not calls:
        assert value=="5"
        return "constant-5"
    lane,=calls
    minimum,=re.findall(r"^\s*(%\d+) = call i32 @dx\.op\.binary\.i32\(i32 40, i32 "+lane+r", i32 32\)",text,re.M)
    total,=re.findall(r"^\s*(%\d+) = add i32 "+minimum+r", 5\s*$",text,re.M)
    assert total==value
    return "lane-umin32-add5-store"


def collect(logs,receipts,out):
    builds={}
    with receipts.open() as f:
        for row in csv.reader(f,delimiter="\t"):
            arm,commit,source,binary=row
            assert sha256((logs.parent/f"{arm}-larp-shader.exe").read_bytes()).hexdigest()==binary
            builds[arm]=row
    write(out/"control-builds.tsv","arm pin buffer_tests_sha256 executable_sha256",builds.values())
    listings=out/"ir"
    listings.mkdir()
    rows=[]
    for card,marker in CARDS.items():
        for arm in VARIANTS:
            path=logs/f"{card}-{arm}"
            data=path.with_suffix(".log").read_text()
            assert marker in data
            result,n=test(data)
            assert list(result)==[NAME] and n==290
            rec,=re.findall(r"^CONTROL recorded=(true|false)$",data,re.M)
            raw=path.with_suffix(".dxil").read_bytes()
            dxc=path.with_suffix(".ll").read_text()
            listing=("\n".join(s.rstrip() for s in dxc.splitlines()).rstrip()+"\n").encode()
            name=arm+".ll"
            if not (listings/name).exists():
                (listings/name).write_bytes(listing)
            assert (listings/name).read_bytes()==listing
            route=classify(listing.decode())
            assert "Validation succeeded." in path.with_suffix(".dxv.log").read_text()
            values=re.findall(r"^MBCNT_(LO|HI) (\d+)$",data,re.M)
            if result[NAME]=="failed":
                assert "single-thread v_mbcnt_lo must retain the lane-index operation" in data and not values
                lo=hi="NA"
            else:
                assert len(values)==2
                lo,hi=dict(values)["LO"],dict(values)["HI"]
            rows.append((card,arm,rec,route,result[NAME],lo,hi,"passed",len(raw),sha256(raw).hexdigest(),sha256(listing).hexdigest()))
    write(out/"controls.tsv","card arm recorded path outcome lo hi dxv bytes dxil_sha256 dxc_sha256",rows)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    collect(*map(Path,sys.argv[1:]))

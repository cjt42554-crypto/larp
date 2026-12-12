#!/usr/bin/env python3
"""Verify the trial merge on top of the native metadata change."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import csv
import sys
import re

from stage import MAIN,TREE,stage

HERE=Path(__file__).resolve().parent
NAME="emit::buffer_tests::gpu::legacy_mul_of_zero_is_plus_zero_whatever_the_signs"
HEADER="adapter repeat position arm result actual wanted".split()
BUILD="arm pin bitcode buffer_tests lower executable".split()


def order():
    for card in ("radeon","nvidia"):
        for n in range(1,5):
            for position,arm in enumerate(("mainline","signed") if n%2 else ("signed","mainline"),1):
                yield card,str(n),str(position),arm


def collect(out,sources,folder):
    builds=list(csv.reader(sources.open(),delimiter="\t"))
    for arm,*_,exe in builds:
        assert sha256((out/(arm+"-larp-shader.exe")).read_bytes()).hexdigest()==exe
    observations=[]
    for card,n,pos,arm in order():
        log=(out/f"sign-{card}-{n}"/(arm+".log")).read_text()
        assert ("Found device: AMD" if card=="radeon" else "Found device: NVIDIA") in log
        assert re.findall(r"^test ([\w:]+) \.\.\.",log,re.M)==[NAME]
        status,passed,failed=re.findall(r"^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; 0 ignored; 0 measured; 293 filtered out;",log,re.M)[0]
        assert (status,passed,failed) in (("ok","1","0"),("FAILED","0","1"))
        values=("NA","NA")
        if status=="FAILED":
            values,=re.findall(r"hardware LARP_HOST_FLOAT=0 finite \* finite \[fffffffd, 0, 0, 0\]: got 0x([a-f0-9]+), want 0x([a-f0-9]+)",log)
        observations.append([card,n,pos,arm,status,*values])
    for name,header,rows in [("builds",BUILD,builds),("focus",HEADER,observations)]:
        with (folder/(name+".tsv")).open("x") as f:
            writer=csv.writer(f,delimiter="\t",lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)


def verify(folder,repo=None):
    rows=list(csv.reader((folder/"builds.tsv").open(),delimiter="\t"))
    assert rows.pop(0)==BUILD
    for r,(label,pin) in zip(rows,[("mainline",MAIN),("signed",TREE)],strict=True):
        assert r[:2]==[label,pin] and len(r)==6
        assert all(re.fullmatch("[a-f0-9]{64}",h) for h in r[2:])
        if repo:
            with TemporaryDirectory() as tmp:
                assert stage(repo,Path(tmp),label)==r[1:-1]
    records=list(csv.reader((folder/"focus.tsv").open(),delimiter="\t"))
    assert records.pop(0)==HEADER
    for r,want in zip(records,order(),strict=True):
        assert r[:4]==list(want)
        expected=["FAILED","80000000","00000000"] if r[0]=="radeon" and r[3]=="mainline" else ["ok","NA","NA"]
        assert r[4:]==expected
    print("Validated 16 focused runs on 83dd1af6 and trial tree 05329f8a.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    if len(sys.argv)>1 and sys.argv[1]=="collect":
        source,receipts,folder=map(Path,sys.argv[2:])
        collect(source,receipts,folder)
        verify(folder)
    else:
        verify(HERE,Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

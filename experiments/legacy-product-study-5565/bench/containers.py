#!/usr/bin/env python3
"""Record the validated chain binaries and independent DXC listings without publishing either."""
import csv
from hashlib import sha256
from pathlib import Path
import sys

ARMS={
    "port":("base","integer","guarded","direct","cross"),
    "product":("base","source","bits","float","add","mad","umin","hybrid","mixbits","original","candidate"),
}


def digest(f):
    return sha256(f.read_bytes()).hexdigest()


def record(b,p,out):
    with out.open("x") as f:
        rows=csv.writer(f,delimiter="\t",lineterminator="\n")
        rows.writerow("study arm card program bytes dxil_sha256 ir_sha256 validation".split())
        for name,path in [("port",b),("product",p)]:
            for arm in ARMS[name]:
                for adapter in ("radeon","nvidia"):
                    where=path/"container"/arm/adapter
                    files=sorted(where.glob("*.dxil"))
                    if len(files)!=15:
                        raise ValueError((name,arm,adapter))
                    for binary in files:
                        listing=binary.with_suffix(".dxil.ll")
                        receipt=binary.with_suffix(".dxil.validation").read_text()
                        if "Validation succeeded." not in receipt or "define void" not in listing.read_text():
                            raise ValueError(binary.name)
                        rows.writerow((name,arm,adapter,binary.stem,binary.stat().st_size,
                                       digest(binary),digest(listing),"passed"))


if __name__=="__main__":
    record(*map(Path,sys.argv[1:]))

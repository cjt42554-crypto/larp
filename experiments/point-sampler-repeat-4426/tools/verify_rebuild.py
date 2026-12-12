#!/usr/bin/env python3
"""Verify two real GPU captures, then match inputs and compare all cells."""
from pathlib import Path
import subprocess as sp
import tempfile
import csv
from decimal import Decimal
from hashlib import sha256
from statistics import median
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
REPEAT=ROOT/"repeat"


def rows(path):
    with path.open() as f:
        return list(csv.DictReader(f,delimiter="\t"))


def verify(root,scratch):
    scratch.mkdir()
    sp.run([sys.executable,"-B",HERE/"verify_timing.py",root/"evidence",scratch],check=True)
    sp.run([sys.executable,"-B",HERE/"verify_address.py",ROOT/"evidence",scratch/"address.tsv"],check=True)
    checks={p.name:p.read_bytes() for p in scratch.iterdir()}
    assert len(checks)==8 and checks=={p.name:p.read_bytes() for p in (root/"results").iterdir()}


def cells(root):
    data=rows(root/"results"/"cells.tsv")
    records={tuple(row[x] for x in ("device","groups","pair","width","height","taps")):Decimal(row["paired_percent"])
             for row in data}
    assert len(data)==len(records)==224
    return records


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    with tempfile.TemporaryDirectory() as t:
        verify(ROOT,Path(t)/"initial")
        verify(REPEAT,Path(t)/"repeat")
    for file in ("timing-adapters.tsv","timing-readbacks.tsv","timing-containers.tsv","address-containers.tsv"):
        assert (ROOT/"evidence"/file).read_bytes()==(REPEAT/"evidence"/file).read_bytes(),file
    records=rows(REPEAT/"evidence/address-digests.tsv")
    paths={s.relative_to(ROOT/"evidence").as_posix() for s in (ROOT/"evidence/address").rglob("*.tsv")}
    assert len(records)==len(paths)==20
    for row in records:
        paths.remove(row["table"])
        data=(ROOT/"evidence"/row["table"]).read_bytes()
        assert len(data)==int(row["bytes"]) and sha256(data).hexdigest()==row["sha256"]
    a,b=cells(ROOT),cells(REPEAT)
    assert a.keys()==b.keys()
    for card in ("radeon","nvidia"):
        for size in ("4096","16384"):
            keys=[k for k in a if k[:2]==(card,size)]
            assert len(keys)==56
            delta=[abs(b[k]-a[k]) for k in keys]
            print(card,size,"median and max absolute shift in percentage points",median(delta),max(delta),
                  "opposite signs",sum(a[k]*b[k]<0 for k in keys))


if __name__=="__main__":
    main()

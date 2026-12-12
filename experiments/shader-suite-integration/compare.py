#!/usr/bin/env python3
"""Verify 544 emitted containers, their bindings and the exact footprint of both changes."""
from pathlib import Path
from hashlib import sha256
from itertools import product
from collections import Counter
import csv
import sys

root=Path(sys.argv[1])
names=("old-main","main","old-trial","trial")
digest=lambda data: sha256(data).hexdigest()
all_names=set()
for card in ("amd","nvidia"):
    for mode,off,trunc,on in product((0,1,2,3,6),(-8,0,7),(0,1),(0,1)):
        all_names.add(f"{card}-point-{mode}-{off}-{trunc}-{on}")
    for role in ("ss","su","us","uu","chain-1","chain-16","chain-64","chain-256"):
        all_names.add(f"{card}-{role}")


def read(tag):
    folder=root/("data-emit-"+tag)
    if {p.stem for p in folder.glob("*.dxil")}!=all_names:
        raise ValueError("unexpected corpus for "+tag)
    records={}
    for key in sorted(all_names):
        if "Validation succeeded." not in (folder/(key+".dxil.validation")).read_text():
            raise ValueError(key)
        value=(folder/(key+".dxil")).read_bytes()
        if not value.startswith(b"DXBC"):
            raise ValueError(key)
        bindings=(folder/(key+".bindings")).read_bytes()
        records[key]=(digest(value),digest(bindings),len(value))
    return records


raw={tag:read(tag) for tag in names}
for baseline in ("main","trial"):
    before=raw["old-"+baseline]
    after=raw[baseline]
    unequal=[key for key in before if before[key]!=after[key]]
    if unequal:
        raise ValueError((baseline,len(unequal),unequal[:5]))
    print(baseline,"136 byte-identical containers and binding records across the writer change")
changes=Counter()
with Path(sys.argv[2]).open("w") as f:
    writer=csv.writer(f,delimiter="\t",lineterminator="\n")
    writer.writerow("program main_sha256 trial_sha256 main_binding_sha256 trial_binding_sha256 main_bytes trial_bytes".split())
    for key in sorted(all_names):
        a,b=raw["main"][key],raw["trial"][key]
        if a[1]!=b[1]:
            raise ValueError(("binding change",key))
        if a[0]!=b[0]:
            if "-point-" in key:
                if not key.endswith("-0-1"):
                    raise ValueError(("ineligible point change",key))
                changes["point"]+=1
            elif key.split("-",1)[1] in ("ss","su","us","uu"):
                changes["integer"]+=1
            else:
                raise ValueError(("unrelated change",key))
        writer.writerow((key,a[0],b[0],a[1],b[1],a[2],b[2]))
print("Per writer",dict(changes))

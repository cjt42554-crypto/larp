#!/usr/bin/env python3
"""Rebuild the second capture from the original schedule and all second-run tick pairs."""
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
import argparse
import csv
import sys
from audit import load_bundle,load_capture,manifest,summary,ROWS

ROOT=Path(__file__).resolve().parent
STUDIES=["legacy-bench","legacy-product","specialized","final"]
PREFIX="a_ticks\tb_ticks\n"


def rates(runs,captures):
    f=StringIO()
    with redirect_stdout(f):
        summary(runs,captures,"program")
    return f.getvalue().encode("ascii")


def crosscheck(study,destination,rebuild=None):
    runs,old=load_bundle(ROOT/"reference"/study)
    if rebuild:
        source="isolated" if study=="final" else study
        plan,new=load_bundle(rebuild/("records-"+source))
        assert runs==plan
        destination.mkdir()
        (destination/"runs.tsv").write_bytes((rebuild/("records-"+source)/"runs.tsv").read_bytes())
        (destination/"programs.tsv").write_bytes((rebuild/(source+"-program.tsv")).read_bytes())
        for r,first,second in zip(runs,old,new,strict=True):
            assert first.readback==second.readback
            with (destination/(r.name+".tsv")).open("x") as out:
                out.write(PREFIX)
                for a,b in second.pairs:
                    out.write(f"{a}\t{b}\n")
    assert {x.name for x in destination.iterdir()}=={"runs.tsv","programs.tsv",*[r.name+".tsv" for r in runs]}
    fresh=[]
    for run,prior in zip(runs,old,strict=True):
        pair_bytes=(destination/(run.name+".tsv")).read_bytes()
        assert pair_bytes.startswith(PREFIX.encode("ascii")) and pair_bytes.endswith(b"\n")
        samples=pair_bytes.splitlines()[1:]
        assert len(samples)==ROWS
        original=prior.timing.splitlines()
        rows=[original[0]]
        for row,pair in zip(original[1:],samples,strict=True):
            assert len(pair.split(b"\t"))==2
            rows.append(row.rsplit(b"\t",2)[0]+b"\t"+pair)
        data=b"\n".join(rows)+b"\n"
        assert data!=prior.timing
        fresh.append(load_capture(run,data,prior.readback))
        if rebuild:
            assert data==new[len(fresh)-1].timing
    assert manifest(runs,fresh).encode("ascii")== (destination/"runs.tsv").read_bytes()
    assert rates(runs,fresh)==(destination/"programs.tsv").read_bytes()
    print(study,len(runs),"runs,",ROWS*len(runs),"independent tick pairs. Reconstructed digests matched.")
    return len(runs)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--capture",type=Path,help="new local export root with records-isolated plus the three earlier rebuilt studies")
    args=parser.parse_args()
    folder=ROOT/"repeat"
    if args.capture:
        folder.mkdir(exist_ok=False)
    count=sum(crosscheck(s,folder/s,args.capture) for s in STUDIES)
    assert count==112
    print("Verified the second acquisition independently of the initial timing values.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    main()

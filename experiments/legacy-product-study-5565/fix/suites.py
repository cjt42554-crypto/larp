#!/usr/bin/env python3
"""Collect the default library test run for the exact patch and both controls."""
import csv
import re
from hashlib import sha256
from pathlib import Path
import sys

CARDS={"radeon":"RADV RAPHAEL_MENDOCINO","nvidia":"NVIDIA GeForce RTX 5060 Laptop GPU"}
ARMS=("fresh","tests","corrected")
PREFIX="emit::buffer_tests::gpu::"
A6=PREFIX+"a6_norm_quotient_nvidia_fma_and_w10_shift_exact"
A7=PREFIX+"a7_mbcnt_all_ones_fast_path_eliminates_countbits"
LEGACY=PREFIX+"legacy_mul_of_zero_is_plus_zero_whatever_the_signs"
EDGE=PREFIX+"point_samples_on_a_texel_edge_read_the_texel_after_it"


def require(ok,note):
    if not ok:
        raise ValueError(note)


def digest(f):
    return sha256(f.read_bytes()).hexdigest()


def write(path,title,rows):
    with path.open("w") as f:
        table=csv.writer(f,delimiter="\t",lineterminator="\n")
        table.writerow(title.split())
        table.writerows(rows)


def parse(log):
    data=log.read_text()
    result,=re.findall(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; 0 measured; (\d+) filtered out;",data,re.M)
    passed,failed,ignored,filtered=map(int,result)
    cases=re.findall(r"^test ([\w:]+) \.\.\.",data,re.M)
    skipped=set(re.findall(r"^test ([\w:]+) \.\.\. ignored",data,re.M))
    bad=set(re.findall(r"^    ([\w:]+::\w+)$",data,re.M)) if failed else set()
    require(len(cases)==len(set(cases))==passed+failed+ignored==291-filtered,log.name)
    require(len(skipped)==ignored and len(bad)==failed and skipped.isdisjoint(bad),log.name)
    require((skipped|bad)<=set(cases),log.name)
    return data,{q:"ignored" if q in skipped else "failed" if q in bad else "passed" for q in cases}


def harvest(run,out):
    suites={}
    binaries=[]
    expected=None
    for card,marker in CARDS.items():
        for arm in ARMS:
            file=run/("solo-amd" if card=="radeon" else "solo-nvidia")/(arm+".log")
            s,states=parse(file)
            require("WARP unavailable" in s and marker in s,card)
            failures={name for name,state in states.items() if state=="failed"}
            ignored={name for name,state in states.items() if state=="ignored"}
            if expected is None:
                expected=ignored
            require(len(ignored)==6 and ignored==expected,card)
            needed={A6} if card=="nvidia" else {A6,A7,EDGE}
            if card=="radeon" and arm!="corrected":
                needed.add(LEGACY)
                label="finite * finite" if arm=="fresh" else "signed * unsigned"
                require(f"LARP_HOST_FLOAT=0 {label} [fffffffd, 0, 0, 0]: got 0x80000000, want 0x00000000" in s,label)
            require(failures==needed,(card,arm,failures))
            suites[f"{card}_{arm}"]=states
            binaries.append((card,arm,digest(run/(arm+"-larp-shader.exe")),291-6-len(failures),len(failures),len(ignored)))
    names=sorted(set().union(*[set(result) for result in suites.values()]))
    require(len(names)==291,"different case inventory")
    rows=[(n,*[v[n] for v in suites.values()]) for n in names]
    write(out/"tests.tsv","name "+" ".join(suites),rows)
    write(out/"suites.tsv","adapter arm binary_sha256 passed failed ignored",binaries)
    print(len(names),"matching test names on",len(suites),"default runs")


if __name__=="__main__":
    run,out=map(Path,sys.argv[1:])
    out.mkdir(exist_ok=True)
    harvest(run,out)

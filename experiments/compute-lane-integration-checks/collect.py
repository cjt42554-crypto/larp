#!/usr/bin/env python3
"""Pair every named runtime result, optional hardware run and validated DXIL observer."""
from pathlib import Path
from hashlib import sha256
from itertools import product
import csv
import re
import sys

NAMES=("upstream","combined","broadcast")
CARDS=("radeon","nvidia")
LARGE="emit::tail_tests::partial_wave_covers_a_6_by_6_group_without_writing_past_it"
SELECT="emit::partial_wave_tests::a_select_in_the_second_half_of_a_wave64_reads_the_high_mask_word"
CUBE="emit::lower::cube_least_level_tests::cube_sample_level_uses_the_maximum_of_log_lod_and_the_selected_clamp"
ROOT=Path(__file__).resolve().parent
H=lambda data:sha256(data).hexdigest()


def write(file,heading,values):
    with file.open("x") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(heading.split())
        w.writerows(values)


def parse(text):
    names=re.findall(r"^test ([\w:]+) \.\.\.",text,re.M)
    ignored=set(re.findall(r"^test ([\w:]+) \.\.\. ignored",text,re.M))
    failed=set(re.findall(r"^    ([\w:]+::\w+)$",text,re.M))
    counts,=re.findall(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; 0 measured; (\d+) filtered out;",text,re.M)
    p,f,i,left=map(int,counts)
    assert len(names)==len(set(names))==p+i+f and f==len(failed) and i==len(ignored)
    assert failed|ignored<=set(names) and not failed&ignored
    return {n:"failed" if n in failed else "ignored" if n in ignored else "passed" for n in names},left


def linux(log):
    tests={}
    for portion in re.split(r"^     Running ",log,flags=re.M)[1:]:
        suite=portion.splitlines()[0].split(" (")[0].split()[-1]
        assert suite.endswith(".rs")
        passed,skip,total=re.findall(r"test result: ok. (\d+) passed; 0 failed; (\d+) ignored; 0 measured; (\d+) filtered out;",portion)[0]
        assert int(total)==0
        matches=re.findall(r"^test ([\w:]+) \.\.\. (ok|ignored)",portion,re.M)
        assert len(matches)==int(passed)+int(skip)
        for name,status in matches:
            assert (suite,name) not in tests
            tests[suite,name]=status
    return tests


def export(run,native,out):
    out.mkdir(exist_ok=True)
    tests=[linux((native/f"{name}-linux.log").read_text()) for name in NAMES]
    all_names=sorted(set().union(*(set(r) for r in tests)))
    write(out/"linux.tsv","file test "+" ".join(NAMES),
          [(*k,*(r.get(k,"absent") for r in tests)) for k in all_names])
    full={}
    extras=[]
    checks={}
    for role in (*NAMES,*("write-"+name for name in NAMES)):
        checks[role]=H((run/(role+"-larp-shader.exe")).read_bytes())
    for filename in ("builds","observers"):
        with (out/(filename+".tsv")).open() as f:
            for row in csv.reader(f,delimiter="\t"):
                assert checks.pop(row[0])==row[-1]
    assert not checks
    for card in ("tools",*CARDS):
        for arm in NAMES:
            total=294 if arm=="upstream" else 297
            if card!="tools":
                marker="Found device: AMD" if card=="radeon" else "Found device: NVIDIA"
                s=(run/("integration-"+card)/(arm+".log")).read_text()
                states,n=parse(s)
                assert n==0 and marker in s and len(states)==total
                full[card+"_"+arm]=states
            cases=[("extra-"+card,CUBE if card=="tools" else LARGE)]
            if card!="tools" and arm!="upstream":
                cases.append(("integrated-"+card+"-read",SELECT))
            for directory,name in cases:
                raw=(run/directory/(arm+".log")).read_text()
                values,n=parse(raw)
                assert values=={name:"passed"} and n==total-1
                if name==SELECT:
                    assert marker in raw and "both halves matched both select masks and first-lane broadcasts" in raw
                if name==LARGE:
                    assert marker in raw and "all 36 values and 28 padding words matched" in raw
                extras.append([card,arm,name,"passed"])
    write(out/"opt-in.tsv","runtime arm test status",extras)
    names=sorted(set().union(*(set(r) for r in full.values())))
    write(out/"windows.tsv","test "+" ".join(full),
          [[n,*(r.get(n,"absent") for r in full.values())] for n in names])
    captures={}
    for arm in NAMES:
        folder=run/("data-write-"+arm)
        paths=sorted(folder.glob("*.dxil"))
        assert len(paths)==136
        for f in paths:
            dxil=f.read_bytes()
            assert dxil.startswith(b"DXBC") and "Validation succeeded." in f.with_suffix(".dxil.validation").read_text()
            captures.setdefault(f.name,[]).append((dxil,f.with_suffix(".bindings").read_bytes()))
    rows=[]
    for name,triples in captures.items():
        a,b,c=triples
        assert b==c and a[1]==b[1]
        rows.append([name,H(a[0]),H(b[0]),H(c[0]),len(a[0]),len(b[0]),H(a[1])])
    write(out/"containers.tsv","file upstream combined broadcast initial_bytes combined_bytes binding_sha256",rows)
    print(len(tests),"Linux suites,",len(full),"Windows GNU suites,",len(extras),"opt-in runs and",3*len(rows),"containers.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use with assertions")
    export(*map(Path,sys.argv[1:]))

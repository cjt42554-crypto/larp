#!/usr/bin/env python3
"""Check named suite deltas, optional executions, DXIL footprint and each source receipt."""
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path
import csv
import re
import subprocess as sp
import sys
import tempfile

from stage import MAIN,TOPIC,MERGED,HERE,ORDER,FILES,stage
from collect import CARDS,NAMES,LARGE,SELECT,CUBE

PREFIX="emit::buffer_tests::gpu::"
ADDED={"emit::partial_wave_tests::a_select_on_a_numeric_mask_needs_console_lanes_but_a_compare_alone_does_not",
       "emit::partial_wave_tests::a_shared_mask_can_select_different_values_in_each_lane"}
TIP="4dacbf7fa0b093cc291e0e4d0b92b4d2f94923da"


def read(name,raw=False):
    with (HERE/"results"/(name+".tsv")).open() as f:
        return list((csv.reader if raw else csv.DictReader)(f,delimiter="\t"))


def suites():
    native=read("linux")
    assert len(native)==len({(r["file"],r["test"]) for r in native})==262
    for k in NAMES:
        expected=Counter(ok=254,ignored=6,absent=2) if k=="upstream" else Counter(ok=256,ignored=6)
        assert Counter(r[k] for r in native)==expected
    assert {r["test"] for r in native if r["upstream"]!=r["combined"]}==ADDED
    assert all(r["combined"]==r["broadcast"] for r in native)
    rows=read("windows")
    assert len(rows)==len({r["test"] for r in rows})==297
    for card in CARDS:
        failures={"a6_norm_quotient_nvidia_fma_and_w10_shift_exact"}
        if card=="radeon":
            failures.update({"legacy_mul_of_zero_is_plus_zero_whatever_the_signs",
                             "point_samples_on_a_texel_edge_read_the_texel_after_it",
                             "a7_mbcnt_all_ones_fast_path_eliminates_countbits"})
        a,b,c=[card+"_"+n for n in NAMES]
        assert Counter(r[a] for r in rows)==Counter(passed=288-len(failures),failed=len(failures),ignored=6,absent=3)
        assert {r["test"] for r in rows if r[a]=="failed"}=={PREFIX+x for x in failures}
        assert Counter(r[b] for r in rows)==Counter(passed=290,ignored=7)
        assert all(r[b]==r[c] for r in rows)
        changed={r["test"] for r in rows if r[a]!=r[b]}
        assert changed=={PREFIX+x for x in failures}|ADDED|{SELECT}
        for r in rows:
            if r[a]=="ignored":
                assert r[b]=="ignored"
            if r["test"]==SELECT:
                assert (r[a],r[b])==("absent","ignored")
            if r["test"] in ADDED:
                assert (r[a],r[b])==("absent","passed")
    extra=read("opt-in")
    needed={("tools",case,CUBE,"passed") for case in NAMES}
    needed.update((card,case,LARGE,"passed") for card,case in product(CARDS,NAMES))
    needed.update((card,case,SELECT,"passed") for card,case in product(CARDS,NAMES[1:]))
    assert len(extra)==len(needed)==13 and {tuple(r.values()) for r in extra}==needed
    print("Checked three Linux and six Wine suites by name, including all 13 extra executions.")


def corpus():
    keys=set()
    changes=set()
    for profile in ("amd","nvidia"):
        for mode,offset,trunc,listed in product((0,1,2,3,6),(-8,0,7),(0,1),(0,1)):
            key=f"{profile}-point-{mode}-{offset}-{trunc}-{listed}.dxil"
            keys.add(key)
            if listed and not trunc:
                changes.add(key)
        for label in ("ss","su","us","uu","chain-1","chain-16","chain-64","chain-256"):
            key=profile+"-"+label+".dxil"
            keys.add(key)
            if label in ("ss","su","us"):
                changes.add(key)
    data=read("containers")
    assert len(data)==len(keys)==136 and len(changes)==36
    for row in data:
        name=row["file"]
        keys.remove(name)
        for k in (*NAMES,"binding_sha256"):
            assert re.fullmatch("[a-f0-9]{64}",row[k])
        assert row["combined"]==row["broadcast"]
        assert (row["upstream"]!=row["combined"])==(name in changes)
        for n in ("initial_bytes","combined_bytes"):
            assert int(row[n])>1000
        if name not in changes:
            assert row["initial_bytes"]==row["combined_bytes"]
    assert not keys
    print("136 keys × 3 validated programs. Only 30 point and 6 multiply cases changed, all binding records matched.")


def history(repo):
    links=read("tested-history",True)
    assert [v[0] for v in links]==["thread",*ORDER] and links[-1][1]==TIP
    assert links[0][2]==MERGED
    git=lambda *args:sp.check_output(["git","-C",repo,*args],text=True).strip()
    if repo:
        assert set(git("diff","--name-only",MAIN,TIP).splitlines())==set(FILES)
        for i,(_,sha,tree) in enumerate(links):
            assert git("rev-parse",sha+"^{tree}")==tree
            assert git("show","-s","--format=%P",sha)==(MAIN+" "+TOPIC if i==0 else links[i-1][1])
        git("diff","--check",MAIN,TIP)
    for group,prefix in (("builds",""),("observers","write-")):
        for r,case in zip(read(group,True),NAMES,strict=True):
            assert len(r)==len(FILES)+3 and r[:2]==[prefix+case,MAIN if case=="upstream" else MERGED]
            assert all(re.fullmatch("[a-f0-9]{64}",h) for h in r[2:])
            if repo:
                with tempfile.TemporaryDirectory() as temp:
                    root=Path(temp)
                    assert stage(repo,root,r[0])==r[1:-1]
                    if not prefix and case=="combined":
                        for file in FILES:
                            assert git("hash-object",root/file)==git("rev-parse",TIP+":"+file)
    print("Six build receipts and six integration commits matched.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    suites()
    corpus()
    history(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

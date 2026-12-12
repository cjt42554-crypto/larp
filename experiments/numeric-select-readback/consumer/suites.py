#!/usr/bin/env python3
"""Compare each named test result and check where a physical dispatch actually ran."""
from collections import Counter
from pathlib import Path
import csv
import re
import sys

from capture import DATA,CARDS,write

PREFIX="emit::partial_wave_tests::"
WIDTH=PREFIX+"a_select_on_a_numeric_mask_needs_console_lanes_but_a_compare_alone_does_not"
SAME=PREFIX+"a_shared_mask_can_select_different_values_in_each_lane"
HARDWARE=PREFIX+"a_select_in_the_second_half_of_a_wave64_reads_the_high_mask_word"
COLUMNS="test nvidia_main nvidia_fix radeon_main radeon_fix"
READ="card variant result lane got expected"
VARIANTS=("retest-opt","clean-opt","clean-debug")


def parse(text):
    name_list=re.findall(r"^test ([\w:]+) \.\.\.",text,re.M)
    ignored=set(re.findall(r"^test ([\w:]+) \.\.\. ignored",text,re.M))
    failed=set(re.findall(r"^    ([\w:]+::\w+)$",text,re.M))
    counts,=re.findall(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; 0 measured; (\d+) filtered out;",text,re.M)
    p,f,i,left=map(int,counts)
    assert len(name_list)==len(set(name_list))==p+f+i and f==len(failed) and i==len(ignored)
    assert not ignored & failed and ignored|failed<=set(name_list)
    return {k:"failed" if k in failed else "ignored" if k in ignored else "passed" for k in name_list},left


def collect(folder,dest):
    combined=[]
    probes=[]
    for card in CARDS:
        def read(tag,arm):
            log=(folder/(card+"-"+tag)/(arm+".log")).read_text()
            assert ("Found device: NVIDIA" if card=="nvidia" else "Found device: AMD") in log
            return log
        for variant in ("body-debug","clean-debug"):
            values,left=parse(read("finish",variant))
            assert left==0
            combined.append(values)
        for v in VARIANTS:
            text=read("final-read",v)
            values,left=parse(text)
            assert left==296 and list(values)==[HARDWARE]
            if values[HARDWARE]=="passed":
                assert "both halves matched both select masks and first-lane broadcasts" in text
                probes.append((card,v,"passed","NA","NA","NA"))
            else:
                detail,=re.findall(r"lane (\d+), mask 0x0000000680000001, broadcast false\s+left: (\d+)\s+right: (\d+)",text)
                probes.append((card,v,"failed",*detail))
    names=sorted(set().union(*[set(m) for m in combined]))
    write(dest/"windows.tsv",COLUMNS,[(n,*(m.get(n,"absent") for m in combined)) for n in names])
    write(dest/"gpu-test.tsv",READ,probes)


def table(path,columns):
    with path.open() as f:
        header,*rows=csv.reader(f,delimiter="\t")
    assert header==columns.split()
    return rows


def check(dest):
    rows=table(dest/"windows.tsv",COLUMNS)
    assert len(rows)==len({r[0] for r in rows})==297
    for cols,fail in (([1,2],1),([3,4],4)):
        a,b=cols
        assert {r[0]:(r[a],r[b]) for r in rows if r[a]!=r[b]}=={
            WIDTH:("absent","passed"),SAME:("absent","passed"),HARDWARE:("absent","ignored")}
        assert Counter(r[a] for r in rows)==Counter(passed=288-fail,failed=fail,ignored=6,absent=3)
        assert Counter(r[b] for r in rows)==Counter(passed=290-fail,failed=fail,ignored=7)
    expected=[]
    for card in CARDS:
        for v in VARIANTS:
            bad=card=="nvidia" and v=="retest-opt"
            expected.append([card,v,*(["failed","32","29","13"] if bad else ["passed","NA","NA","NA"])])
    assert table(dest/"gpu-test.tsv",READ)==expected
    print("294 existing tests retained their status per card. Two new default passes and one opt-in readback. All four patched physical runs passed.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    dest=Path(sys.argv[2]) if len(sys.argv)>2 else DATA
    if len(sys.argv)>1:
        collect(Path(sys.argv[1]),dest)
    check(dest)

#!/usr/bin/env python3
"""Convert structured test output to portable named outcomes for the layout patch."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import csv
import re
import sys
from capture import CARDS,write
from stage import HERE,PREVIOUS

DATA=HERE/"results"
PREFIX="emit::partial_wave_tests::"
NEW=PREFIX+"first_lane_reads_need_a_layout_only_for_varying_values"
HARDWARE=PREFIX+"a_select_in_the_second_half_of_a_wave64_reads_the_high_mask_word"
COLUMNS="test nvidia_numeric nvidia_fix radeon_numeric radeon_fix"
READ="card variant result lane got expected"
VARIANTS=tuple(f"wave-{arm}-{mode}" for mode in ("debug","opt") for arm in ("red","green"))
BUILDS="arm source lower partial_wave_tests alike buffer_tests executable"
LINUX="suite pass fail ignored"
FOCUS="variant status minimum maximum filtered"


def parse(text):
    names=re.findall(r"^test ([\w:]+) \.\.\.",text,re.M)
    ignored=set(re.findall(r"^test ([\w:]+) \.\.\. ignored",text,re.M))
    failed=set(re.findall(r"^    ([\w:]+::\w+)$",text,re.M))
    counts,=re.findall(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; 0 measured; (\d+) filtered out;",text,re.M)
    p,f,i,left=map(int,counts)
    assert len(names)==len(set(names))==p+f+i and f==len(failed) and i==len(ignored)
    assert not ignored & failed and ignored|failed<=set(names)
    return {k:"failed" if k in failed else "ignored" if k in ignored else "passed" for k in names},left


def collect(folder,pins,linux,dest):
    combined=[]
    probes=[]
    builds=list(csv.reader(pins.open(),delimiter="\t"))
    for row in builds:
        assert row[0] in VARIANTS and row[-1]==sha256((folder/(row[0]+"-larp-shader.exe")).read_bytes()).hexdigest()
    write(dest/"wave-builds.tsv",BUILDS,builds)
    for card in CARDS:
        def read(tag,arm):
            log=(folder/tag/(arm+".log")).read_text()
            assert ("Found device: NVIDIA" if card=="nvidia" else "Found device: AMD") in log
            return log
        for tag,arm in ((card+"-finish","clean-debug"),("waves-"+card+"-full","wave-green-debug")):
            values,left=parse(read(tag,arm))
            assert left==0
            combined.append(values)
        for v in VARIANTS:
            text=read("waves-"+card+"-"+v.split("-")[-1]+"-read",v)
            values,left=parse(text)
            assert left==297 and list(values)==[HARDWARE]
            if values[HARDWARE]=="passed":
                assert "both halves matched both select masks and first-lane broadcasts" in text
                probes.append((card,v,"passed","NA","NA","NA"))
            else:
                detail,=re.findall(r"lane (\d+) read its own half\s+left: (\d+)\s+right: (\d+)",text)
                probes.append((card,v,"failed",*detail))
    names=sorted(set().union(*[set(m) for m in combined]))
    write(dest/"windows.tsv",COLUMNS,[(n,*(m.get(n,"absent") for m in combined)) for n in names])
    write(dest/"gpu-test.tsv",READ,probes)
    linux_log=(linux/"green-full.log").read_text()
    assert "test "+NEW+" ... ok" in linux_log
    suites=re.findall(r"^ +Running (?:unittests )?([\w/]+\.rs) \(",linux_log,re.M)
    counts=re.findall(r"^test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored; 0 measured; 0 filtered out;",linux_log,re.M)
    write(dest/"linux.tsv",LINUX,[(name,*row) for name,row in zip(suites,counts,strict=True)])
    focused=[]
    for side in ("red","green"):
        text=(linux/(side+".log")).read_text()
        verdict,remain=parse(text)
        assert list(verdict)==[NEW]
        if side=="red":
            bounds,=re.findall(r"left: \((\d+), (\d+)\)\s+right: \(32, 32\)",text)
        else:
            bounds=("NA","NA")
        focused.append([side,verdict[NEW],*bounds,remain])
    write(dest/"linux-test.tsv",FOCUS,focused)


def table(path,columns):
    with path.open() as f:
        header,*rows=csv.reader(f,delimiter="\t")
    assert header==columns.split() and all(len(r)==len(header) for r in rows)
    return rows


def check(dest=DATA):
    builds=table(dest/"wave-builds.tsv",BUILDS)
    assert len(builds)==4 and {r[0] for r in builds}==set(VARIANTS)
    for arm,base,*hashes in builds:
        assert base==PREVIOUS and all(re.fullmatch("[0-9a-f]{64}",v) for v in hashes)
        assert all(r[2:-1]==hashes[:-1] for r in builds if r[0].split("-")[1]==arm.split("-")[1])
    assert len({r[2] for r in builds})==2 and len({tuple(r[3:6]) for r in builds})==1
    rows=table(dest/"windows.tsv",COLUMNS)
    assert len(rows)==len({r[0] for r in rows})==298
    for a,b,fail in ((1,2,1),(3,4,4)):
        assert {r[0]:(r[a],r[b]) for r in rows if r[a]!=r[b]}=={NEW:("absent","passed")}
        assert Counter(r[a] for r in rows)==Counter(passed=290-fail,failed=fail,ignored=7,absent=1)
        assert Counter(r[b] for r in rows)==Counter(passed=291-fail,failed=fail,ignored=7)
        assert any(r[0]==HARDWARE and r[b]=="ignored" for r in rows)
    expected=[]
    for card in CARDS:
        for v in VARIANTS:
            bad=card=="nvidia" and v.startswith("wave-red-")
            expected.append([card,v,*(["failed","32","45","13"] if bad else ["passed","NA","NA","NA"])])
    assert table(dest/"gpu-test.tsv",READ)==expected
    assert table(dest/"linux-test.tsv",FOCUS)==[["red","failed","0","4294967295","228"],["green","passed","NA","NA","228"]]
    native=table(dest/"linux.tsv",LINUX)
    assert len(native)==len({r[0] for r in native})==12
    assert [sum(int(r[i]) for r in native) for i in (1,2,3)]==[257,0,6]
    print("All 297 existing statuses per adapter matched. One new default pass. Four candidate GPU passes. Linux 257/0/6.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    if len(sys.argv)>1:
        collect(*map(Path,sys.argv[1:]))
    else:
        check()

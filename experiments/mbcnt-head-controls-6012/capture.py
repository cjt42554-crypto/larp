#!/usr/bin/env python3
"""Collect the targeted and complete test runs. Keep machine-local logs out of the tables."""
from pathlib import Path
from hashlib import sha256
import csv
import re
import sys

CARDS={"radeon":"RADV RAPHAEL_MENDOCINO","nvidia":"NVIDIA GeForce RTX 5060 Laptop GPU"}
NAME="emit::buffer_tests::gpu::a7_mbcnt_all_ones_fast_path_eliminates_countbits"
DIAG="emit::buffer_tests::gpu::mbcnt_readback_distinguishes_host_and_guest_wave_widths"


def write(path,fields,rows):
    with path.open("x",encoding="utf-8") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(fields.split())
        w.writerows(rows)


def test(data):
    match,=re.findall(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; 0 measured; (\d+) filtered out;",data,re.M)
    passed,failed,ignored,filtered=map(int,match)
    names=re.findall(r"^test ([\w:]+) \.\.\.",data,re.M)
    skipped=set(re.findall(r"^test ([\w:]+) \.\.\. ignored",data,re.M))
    wrong=set(re.findall(r"^    ([\w:]+::\w+)$",data,re.M)) if failed else set()
    assert len(names)==len(set(names))==passed+failed+ignored
    assert len(skipped)==ignored and len(wrong)==failed and skipped.isdisjoint(wrong)
    assert skipped|wrong<=set(names)
    return {k:"ignored" if k in skipped else "failed" if k in wrong else "passed" for k in names},filtered


def collect(out,linux,receipt,data):
    data.mkdir(exist_ok=True)
    builds={}
    with receipt.open() as f:
        for line in csv.reader(f,delimiter="\t"):
            name,pin,shader,exe=line
            assert name not in builds
            assert sha256((out/(name+"-larp-shader.exe")).read_bytes()).hexdigest()==exe
            builds[name]=line
    write(data/"builds.tsv","arm pin buffer_tests_sha256 executable_sha256",builds.values())
    focused=[]
    inventory={}
    for adapter,marker in CARDS.items():
        def log(tag):
            s=(out/"checks"/f"{adapter}-{tag}.log").read_text()
            assert marker in s and "Found device:" in s and "skipping mbcnt wave-width" not in s
            return s
        for i in range(1,9):
            for pos,arm in enumerate(("main","head") if i%2 else ("head","main"),1):
                s=log(f"{arm}-{i}")
                states,filtered=test(s)
                assert list(states)==[NAME] and filtered==290
                left=right="NA"
                if states[NAME]=="failed":
                    assert "hardware v_mbcnt_lo" in s
                    left,right=re.findall(r"left: (\d+)\s+right: (\d+)",s)[-1]
                focused.append((adapter,i,pos,arm,states[NAME],left,right,"NA","NA"))
        for i in (1,2,3):
            s=log(f"trace-{i}")
            states,filtered=test(s)
            assert list(states)==[NAME] and filtered==290
            lo,=re.findall(r"^MBCNT_LO (\d+)$",s,re.M)
            hi,=re.findall(r"^MBCNT_HI (\d+)$",s,re.M)
            focused.append((adapter,i,"NA","trace",states[NAME],"NA","NA",lo,hi))
        raw=log("width")
        states,filtered=test(raw)
        assert states=={DIAG:"passed"} and filtered==291
        expected={("32","32"),("32","64")}
        if adapter=="radeon":
            expected.add(("64","64"))
        assert set(re.findall("host wave(32|64), guest wave(32|64): 64 lanes matched in both dispatches",raw))==expected
        for tag in ("parent","full"):
            s=log(tag)
            states,filtered=test(s)
            assert filtered==0 and len(states)==291
            inventory[adapter+("_head" if tag=="full" else "_main")]=states
    write(data/"focus.tsv","card round position arm status got want traced_lo traced_hi",focused)
    for label in ("main","head"):
        s=(linux/(label+".txt")).read_text()
        assert "Compiling larp-shader" in s
        states,filtered=test(s)
        assert filtered==0 and len(states)==223
        inventory["linux_"+label]=states
    for k in ("radeon","nvidia","linux"):
        assert inventory[k+"_main"].keys()==inventory[k+"_head"].keys()
    all_tests=sorted(set().union(*[set(r) for r in inventory.values()]))
    write(data/"suites.tsv","test "+" ".join(inventory),
          [(name,*[results.get(name,"absent") for results in inventory.values()]) for name in all_tests])


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    collect(*map(Path,sys.argv[1:]))

#!/usr/bin/env python3
"""Record libtest outcomes and the explicit runs of every opt-in case."""
import csv
import re
from hashlib import sha256
from pathlib import Path
import sys

CARDS={"radeon":"RADV RAPHAEL_MENDOCINO","nvidia":"NVIDIA GeForce RTX 5060 Laptop GPU"}
ARMS=("main","trial")
PACK=Path(__file__).resolve().parent
PARTIAL="emit::tail_tests::partial_wave_covers_a_6_by_6_group_without_writing_past_it"
CUBE="emit::lower::cube_least_level_tests::cube_sample_level_uses_the_maximum_of_log_lod_and_the_selected_clamp"
PREFIX="emit::buffer_tests::gpu::"
A6=PREFIX+"a6_norm_quotient_nvidia_fma_and_w10_shift_exact"
A7=PREFIX+"a7_mbcnt_all_ones_fast_path_eliminates_countbits"
LEGACY=PREFIX+"legacy_mul_of_zero_is_plus_zero_whatever_the_signs"
EDGE=PREFIX+"point_samples_on_a_texel_edge_read_the_texel_after_it"
WRITER="emit::bitcode::tests::writer_preserves_nested_block_lengths_and_tail_padding"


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
    out.mkdir(exist_ok=True)
    cases={}
    expected_ignored=None
    records,checks,inputs=[],[],[]
    default={}
    for arm in ARMS:
        files=run/arm/"crates/larp-shader/src/emit"
        for file in ("buffer_tests.rs","bitcode.rs","lower.rs"):
            inputs.append((arm,file,digest(files/file)))
        for card,marker in CARDS.items():
            log=run/card/(arm+".log")
            data,states=parse(log)
            require(marker in data and "WARP unavailable" in data,card)
            require(len(states)==291 and states.get(WRITER)=="passed",card)
            failed={k for k,v in states.items() if v=="failed"}
            expected=({A6,A7,LEGACY,EDGE} if card=="radeon" else {A6}) if arm=="main" else set()
            require(failed==expected,(card,arm,failed))
            if failed:
                require("0x3edb6db6, want 0x3edb6db7" in data,card)
                if card=="radeon":
                    require("got 0x80000000, want 0x00000000" in data,card)
                    require("v_mbcnt_lo(-1, 5)" in data and "hardware: image_sample_l" in data,card)
            ignored={k for k,v in states.items() if v=="ignored"}
            if expected_ignored is None:
                expected_ignored=ignored
            require(len(ignored)==6 and ignored==expected_ignored,card)
            default[arm,card]=states
            summary=tuple(list(states.values()).count(k) for k in ("passed","failed","ignored"))
            records.append((arm,card,*summary,digest(run/(arm+"-larp-shader.exe"))))
        for host in ("tools",*CARDS):
            data,extra=parse(run/("extra-"+host)/(arm+".log"))
            key=CUBE if host=="tools" else PARTIAL
            require(extra=={key:"passed"},(host,key))
            if host!="tools":
                require(CARDS[host] in data and "all 36 values and 28 padding words matched" in data,host)
            checks.append((arm,host,key,"passed","-"))
        data,extra=parse(run/("release-"+arm+".log"))
        require(len(extra)==4 and set(extra)==expected_ignored-{CUBE,PARTIAL},arm)
        summary,=re.findall("50-module blake3=([0-9a-f]{64})",data)
        for name in sorted(extra):
            require(extra[name]=="passed",name)
            checks.append((arm,"release",name,"passed",summary if "bitcode_opt" in name else "-"))
    names=set.intersection(*map(set,default.values()))
    require(len(names)==291,"test names drifted between revisions")
    write(out/"tests.tsv","case main_radeon main_nvidia trial_radeon trial_nvidia",
          [(key,*[v[key] for v in default.values()]) for key in sorted(names)])
    write(out/"suites.tsv","revision device passed failed ignored test_binary_sha256",records)
    write(out/"extra.tsv","revision backend case result module_digest",checks)
    write(out/"source.tsv","revision file sha256",inputs)
    print("291 default test names per suite and 14 explicit invocations checked.")


if __name__=="__main__":
    harvest(Path(sys.argv[1]),Path(sys.argv[2]))

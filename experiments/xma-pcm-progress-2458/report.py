#!/usr/bin/env python3
"""Collect typed summaries from the pinned suite runs and validate the published tables."""
from pathlib import Path
import csv
from hashlib import sha256
import re
import sys
from export import PINS, AUDIO, XMA

HERE=Path(__file__).resolve().parent
CLEAN=("main","worker","simd","both","oldsimd")
CANDIDATES=("worker","progress","test","stack")
SOURCES=("worker","progress","test","stack","stalled","invalid","detected")
PCM="serial_and_two_worker_partitions_produce_identical_output"
WAKE="advance_read_dispatches_only_valid_slot_wakes"
TRAILER="synthetic_benchmark_frames_end_with_two_trailer_bits"
HEADERS={
    "suites":"toolchain platform revision unit passed ignored filtered executable_sha256",
    "sources":"toolchain revision source_pin_or_tree audio_sha256 xma_sha256",
    "scalar":"toolchain revision suite passed",
    "controls":"revision exit test"
}


def require(value,note):
    if not value:
        raise ValueError(note)


def table(root,name,header=True):
    with (root/(name+".tsv")).open() as f:
        data=list(csv.reader(f,delimiter="\t"))
    if header:
        require(data.pop(0)==HEADERS[name].split(),name)
    return data


def inputs():
    yield "1.100.1",CLEAN
    yield "1.98.1",CANDIDATES


def harvest(first,second,output):
    output.mkdir(exist_ok=True)
    rows={k:[v.split()] for k,v in HEADERS.items()}
    for ((toolchain,labels),src) in zip(inputs(),(first,second),strict=True):
        wanted=labels if src==first else SOURCES
        for arm,pin,a,x in table(src,"pins",False):
            if arm not in wanted:
                continue
            require(sha256((src/arm/AUDIO).read_bytes()).hexdigest()==a,arm)
            require(sha256((src/arm/XMA).read_bytes()).hexdigest()==x,arm)
            rows["sources"].append([toolchain,arm,pin,a,x])
        for host in ("native","windows"):
            for platform,arm,unit,count,failed,ignored,filtered,digest in table(src,host,False):
                if arm not in labels:
                    continue
                require(host==platform and failed=="0",arm)
                file=src/f"{host}-{arm}-{unit}"
                log=file.with_suffix(".log").read_text()
                suffix=f"test result: ok. {count} passed; 0 failed; {ignored} ignored; 0 measured; {filtered} filtered out;"
                require(log.count(suffix)==1,suffix)
                if unit=="larp-formats":
                    checks=[TRAILER] if arm in ("simd","both","stack") else []
                else:
                    checks=[PCM] if arm in ("worker","both","progress","test","stack") else []
                    if arm in ("test","stack"):
                        checks.append(WAKE)
                for check in checks:
                    require("::"+check+" ... ok" in log,check)
                rows["suites"].append([toolchain,host,arm,unit,count,ignored,filtered,digest])
        for arm,unit,count in table(src,"scalar",False):
            if arm in labels:
                rows["scalar"].append([toolchain,arm,unit,count])
    rows["controls"].extend(table(second,"controls",False))
    for name,lines in rows.items():
        with (output/(name+".tsv")).open("w") as f:
            csv.writer(f,delimiter="\t",lineterminator="\n").writerows(lines)
    (output/"boundaries.tsv").write_bytes((second/"frontiers"/"boundaries.tsv").read_bytes())


def validate(output):
    sha=lambda s: re.fullmatch("[0-9a-f]{64}",s)
    wanted={}
    for version,arms in inputs():
        for arm in arms:
            for host in ("native","windows"):
                if arm=="oldsimd" and host=="windows":
                    continue
                previous=arm=="oldsimd"
                simd=arm in ("simd","both","stack")
                worker=arm in ("worker","both","progress","test","stack")
                capture=arm in ("test","stack")
                key=(version,host,arm)
                wanted[(*key,"larp-formats")]=(90 if previous else 91 if simd else 88,7 if simd or previous else 6)
                if host=="native":
                    for unit in ("larp-audio-tests","diagnostics"):
                        wanted[(*key,unit)]=(27+3*worker+capture,0)
                else:
                    wanted[(*key,"larp-hle")]=(590+3*worker+capture,9)
    total=0
    for version,host,arm,unit,n,ign,flt,digest in table(output,"suites"):
        key=(version,host,arm,unit)
        require(wanted.pop(key)==(int(n),int(ign)) and flt=="0" and sha(digest),key)
        total+=1
    require(not wanted,wanted)
    mapping={"progress":"worker","test":"worker","stack":"both","stalled":"worker","detected":"worker","invalid":"before"}
    expected={("1.100.1",arm) for arm in CLEAN}|{("1.98.1",arm) for arm in SOURCES}
    sources={}
    for version,arm,pin,a,x in table(output,"sources"):
        expected.remove((version,arm))
        require(pin==PINS[mapping.get(arm,arm)] and sha(a) and sha(x),arm)
        if arm in sources:
            require(sources[arm]==(a,x),arm)
        sources[arm]=(a,x)
    require(not expected,expected)
    require(sources["both"]==(sources["worker"][0],sources["simd"][1]),"unexpected merged modules")
    require(sources["stack"]==(sources["test"][0],sources["simd"][1]),"unexpected augmented modules")
    require(len({sources[x][0] for x in ("worker","progress","test","stalled","detected")})==5,"patches missing")
    controls=table(output,"controls")
    require(controls==[["invalid","101","audio::xma_worker_tests::"+WAKE],
                       ["stalled","0","audio::tests::"+PCM],["detected","101","audio::tests::"+PCM]],controls)
    scalar=table(output,"scalar")
    wanted=[["1.100.1",arm,"formats","4"] for arm in ("simd","both")]
    wanted.extend([["1.100.1",arm,"audio","1"] for arm in ("worker","both")])
    wanted.append(["1.98.1","stack","formats","4"])
    wanted.extend([["1.98.1",arm,"audio",str(1+int(arm in ("test","stack")))] for arm in CANDIDATES])
    require(scalar==wanted,"scalar coverage changed")
    data=table(output,"boundaries",False)
    require(data[0]=="test fault block result first_bad_round".split(),"column mismatch")
    require(len(data)==391,"missing injected case")
    seen=set()
    for label,fault,pos,status,first in data[1:]:
        k=int(pos)
        require(label in ("worker","progress") and fault in ("stop","low","high") and k in range(65),pos)
        seen.add((label,fault,k))
        want=("pass","-")
        if label=="progress" and k<64:
            want=("detected",str(max(0,k-3)))
        elif label=="worker" and fault=="stop" and k==0:
            want=("all-zero","-")
        require((status,first)==want,(label,fault,pos,status,first))
    require(len(seen)==390,"duplicate experiment")
    print(total,"positive suite runs,",sum(int(x[-1]) for x in scalar),"tests with AVX2 off, 3 focused controls, 390 boundary trials")


if __name__=="__main__":
    if len(sys.argv)==4:
        first,second,output=map(Path,sys.argv[1:])
        harvest(first,second,output)
    else:
        output=Path(sys.argv[1]) if len(sys.argv)==2 else HERE/"reference"
    validate(output)

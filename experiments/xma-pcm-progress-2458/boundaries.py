#!/usr/bin/env python3
"""Check whether the serial and parallel test can detect the same stall or bit error in both arms."""
from pathlib import Path
import csv
import hashlib
import json
import os
import re
import subprocess as sp
import sys

from export import AUDIO, PINS, KIT

NAME="audio::tests::serial_and_two_worker_partitions_produce_identical_output"


def insert(s,anchor,mutation):
    if s.count(anchor)!=1:
        raise ValueError("unexpected audio source")
    return s.replace(anchor,mutation+anchor)


def build(repo,root,label):
    path=root/label
    path.mkdir()
    args=["git","-C",repo,"archive",PINS["worker"],"Cargo.toml","Cargo.lock","tools/audio-tests","crates/larp-formats","crates/larp-hle"]
    with sp.Popen(args,stdout=sp.PIPE) as p:
        sp.run(["tar","-xf","-","-C",path],stdin=p.stdout,check=True)
        if p.wait():
            raise RuntimeError("export failed")
    if label=="progress":
        sp.run(["git","apply","--whitespace=error-all",KIT/"pcm-progress.patch"],cwd=path,check=True)
    file=path/AUDIO
    s=insert(file.read_text(),
             "    let mut decoding = DecoderContext::new(context, ring);\n    let size = decoding.field(0, 22, 5);",
             """    let index = voice.trace.produced / SAMPLES_PER_BLOCK;
    let target: usize = std::env::var("PROBE_POSITION").unwrap().parse().unwrap();
    let kind = std::env::var("PROBE_KIND").unwrap();
    if kind == "stop" && index >= target {
        return false;
    }
""")
    s=insert(s,"    out.write_at(0, &pcm_bytes);",
             """    if index == target {
        match kind.as_str() {
            "low" => pcm_bytes[0] ^= 1,
            "high" => pcm_bytes[BLOCK_BYTES - 1] ^= 128,
            "stop" => (),
            _ => panic!("bad probe kind"),
        }
    }
""")
    file.write_text(s)
    for p in (path/"tools/audio-tests/src").glob("*.rs"):
        p.touch()
    cmd=["cargo","test","--manifest-path","tools/audio-tests/Cargo.toml","--locked","--offline",
         "--lib","-j","2","--no-run","--message-format=json"]
    result=sp.run(cmd,cwd=path,stdout=sp.PIPE,text=True)
    messages=[json.loads(line) for line in result.stdout.splitlines()]
    if result.returncode:
        for x in messages:
            if x["reason"]=="compiler-message":
                print(x["message"]["rendered"],file=sys.stderr)
        result.check_returncode()
    binary,=[Path(x["executable"]) for x in messages if x["reason"]=="compiler-artifact" and
             x["target"]["name"]=="larp_audio_tests" and x["profile"]["test"] and not x["fresh"]]
    return binary,hashlib.sha256(file.read_bytes()).hexdigest()


def run(exe,label,kind,k):
    result=sp.run([exe,"--exact",NAME,"--test-threads=1"],capture_output=True,text=True,timeout=20,
                  env=dict(os.environ,PROBE_POSITION=str(k),PROBE_KIND=kind))
    out=result.stdout
    if "running 1 test" not in out:
        raise RuntimeError(out[-450:])
    # Capacity is four blocks. Step zero fills the ring. Each subsequent step adds one.
    if label=="progress" and k<64:
        first=max(0,k-3)
        want=f"Some(({first}, 0))"
        if result.returncode!=101 or want not in out or "first PCM mismatch (round, slot)" not in out:
            raise ValueError((label,kind,k,want,out[-450:]))
        return "detected",str(first)
    if label=="worker" and kind=="stop" and k==0:
        if result.returncode!=101 or "produced all-zero PCM" not in out:
            raise ValueError((label,kind,k,out[-450:]))
        return "all-zero","-"
    if result.returncode!=0 or "test result: ok. 1 passed;" not in out:
        raise ValueError((label,kind,k,out[-450:]))
    return "pass","-"


def main():
    repo=Path(sys.argv[1]).resolve(strict=True)
    dest=Path(sys.argv[2]).resolve()
    dest.mkdir()
    os.environ.update(CARGO_TARGET_DIR=str(dest/"target"),CARGO_INCREMENTAL="0",
                      CARGO_PROFILE_TEST_DEBUG="0",GIT_NO_LAZY_FETCH="1",RUST_BACKTRACE="0")
    with (dest/"boundaries.tsv").open("w") as file:
        table=csv.writer(file,delimiter="\t",lineterminator="\n")
        table.writerow(("test","fault","block","result","first_bad_round"))
        for label in ("worker","progress"):
            exe,source_hash=build(repo,dest,label)
            for kind in ("stop","low","high"):
                for k in range(65):
                    table.writerow((label,kind,k,*run(exe,label,kind,k)))
            print(label,source_hash,"195 processes checked",flush=True)


if __name__=="__main__":
    main()

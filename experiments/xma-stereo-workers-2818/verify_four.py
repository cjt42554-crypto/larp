#!/usr/bin/env python3
"""Match the source overlays, executable identities, schedule and every published contrast."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

from build_four import source
from factor import HERE,PINS,TARGETS,schedule
import build_refill as mod
from dispatch_audit import verify as verify_dispatch

DATA=HERE/"four"
H=lambda data:sha256(data).hexdigest()
KIT=HERE/"kit"
AUDIO={"base":"c79f64ffe5b439309d00d2ef32eeae444131724f4fac0d5806fea8d04212a430",
       "head":"e38568719c383077440730c05faeea280f896a264c02902285630ebe57299ff8"}


def load(f):
    with (DATA/f).open() as stream:
        return list(csv.DictReader(stream,delimiter="\t"))


def receipts():
    signatures={}
    compilers=set()
    locks=set()
    fixture=H((KIT/"active-stereo.hex").read_bytes())
    for variant,pin in PINS.items():
        arm="base" if variant in "AC" else "head"
        pair="stock" if variant in "AB" else "simd"
        builder=source(pair)
        driver=(KIT/"probe.rs").read_text()
        overlay=mod.replace(builder,'kind = "latency" if args.latency else "plain"','kind = "refill"')
        overlay=mod.replace(overlay,'"latency_hooks": args.latency,','"latency_hooks": False,\n            "refill_hooks": True,')
        for host,target in TARGETS.items():
            for kind in ("plain","refill"):
                r=json.loads((DATA/"receipts"/pair/f"{arm}-{kind}-{target}.json").read_text())
                assert (r["arm"],r["commit"],r["build_target"])==(arm,pin,target)
                assert r["fixture_sha256"]==fixture and r["upstream_audio_sha256"]==AUDIO[arm]
                assert not r["latency_hooks"] and r.get("refill_hooks",False)==(kind=="refill")
                hashes={p:H((KIT/p).read_bytes()) for p in ("probe.rs","metrics.rs")}
                hashes["build.py"]=H(builder.encode())
                if kind=="refill":
                    assert r["original_parallel_build_sha256"]==hashes["build.py"]
                    assert r["original_parallel_probe_sha256"]==hashes["probe.rs"]
                    assert r["overlay_sha256"]==H((HERE/"refill/build_refill.py").read_bytes())
                    hashes.update({"build.py":H(overlay.encode()),"probe.rs":H(mod.edit_driver(driver).encode()),
                                   "timing.rs":H((HERE/"refill/refill.rs").read_bytes())})
                assert r["probe_sha256"]==hashes
                assert re.fullmatch("[0-9a-f]{64}",r["binary_sha256"])
                signatures[variant,host,kind]=r["binary_sha256"]
                compilers.add(tuple(r["rustc"]))
                locks.add(r["cargo_lock_sha256"])
    assert len(compilers)==len(locks)==1
    assert len(signatures)==16
    return signatures


def check():
    signatures=receipts()
    data=load("factor.tsv")
    raw=load("factor-inputs.tsv")
    assert len(data)==len(raw)==384
    for spec,row,r in zip(schedule(),data,raw,strict=True):
        host,kind,block,order,pos,v,voices=spec
        assert (row["platform"],row["kind"],int(row["round"]),row["order"],int(row["position"]),
                row["variant"],int(row["voices"]))==spec
        assert r["file"]==f"{block:02d}-{host}-{kind}-{voices}-{pos}-{v}.txt.gz"
        assert r["exe_sha256"]==signatures[v,host,kind]
        assert re.fullmatch("[a-f0-9]{64}",r["gzip_sha256"])
    with tempfile.TemporaryDirectory() as work:
        tmp=Path(work)
        sp.run([sys.executable,"-B",HERE/"contrast/analyze.py",DATA/"factor.tsv","--out",tmp],check=True)
        assert {p.name:p.read_bytes() for p in tmp.iterdir()}=={p.name:p.read_bytes() for p in (DATA/"analysis").iterdir()}
    count=lambda group,key:sum(int(r[key]) for r in group)
    probes=[r for r in data if r["kind"]=="refill"]
    assert len(probes)==192 and all(r["raw"]=="true" for r in probes)
    assert all((r["audio_lock"],r["requested_win_priority"],r["channels"])==("false","1","2") for r in data)
    assert count(data,"demand")==27033600 and count(probes,"demand")==13516800
    delivered=count(data,"delivered")
    short=count(data,"missing")
    assert delivered+short==27033600
    assert count(probes,"paired_blocks")==count(probes,"delivered")
    assert all(r["unpaired_blocks"]==r["unpaired_requests"]=="0" for r in probes)
    assert len({r["gzip_sha256"] for r in raw})==384
    print(f"{DATA.name} has 16 validated builds, 384 verified run identities, "
          f"{delivered:,} delivered blocks and {short:,} missing.")


def compare_captures():
    def all_builds(series):
        folder=HERE/series/"receipts"
        return {f.relative_to(folder):json.loads(f.read_text()) for f in folder.rglob("*.json")}
    left,right=all_builds("four"),all_builds("repeat")
    assert len(left)==16 and left.keys()==right.keys()
    for k in left:
        assert left[k].pop("binary_sha256")!=right[k].pop("binary_sha256")
        assert left[k]==right[k]
    def hashes(series):
        with (HERE/series/"factor-inputs.tsv").open() as f:
            return {r["gzip_sha256"] for r in csv.DictReader(f,delimiter="\t")}
    assert hashes("four").isdisjoint(hashes("repeat"))
    print("All rebuilt receipts agree outside the executable hashes. The two sets of raw gzip digests are disjoint.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    for roster in ("four","repeat"):
        DATA=HERE/roster
        check()
    compare_captures()
    verify_dispatch(HERE/"results/dispatch.tsv")
    for script in ("pcm/verify.py","contrast/report.py","contrast/crosscheck.py"):
        args=["four","repeat"] if script.endswith("crosscheck.py") else []
        sp.run([sys.executable,"-B",HERE/script,*args],cwd=HERE,check=True)

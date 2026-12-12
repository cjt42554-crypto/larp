#!/usr/bin/env python3
"""Interleave independent release processes for a worker-by-decoder comparison."""
import argparse
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"kit"))
sys.path.insert(0,str(HERE/"refill"))
import matrix
import refill_matrix

PINS=dict(zip("ABCD",(
    "35746f06691f80007b0e9f7753aaadeacc196983",
    "5857cebf8d2724876c358f0f852a1095c274a86e",
    "3c34ea6766d01a0a26b62dc8885d373018df0b37",
    "f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c")))
ORDERS=("ABDC","BCAD","CDBA","DACB")
CELLS=(("plain",16),("refill",96),("plain",96),("refill",16))
RUNTIMES=("linux","wine")
TARGETS={"linux":"host","wine":"x86_64-pc-windows-gnu"}
COLUMNS="""arm commit target scenario workers voices contexts ring batch ticks nominal_period_ns period_overridden
latency_hooks rate_hz channels audio_lock requested_win_priority wall_ns process_cpu_ns process_cpu_pct rss_before_bytes
rss_after_bytes lifetime_peak_rss_before_bytes lifetime_peak_rss_after_bytes preflight_pcm_bytes_per_voice demand
delivered missing slot_underruns underrun_ticks dispatch_late_p50_ns dispatch_late_p95_ns dispatch_late_max_ns
dispatch_late_at_least_period active raw prefill_per_slot accepted_requests partial_requests paired_requests
unpaired_requests accepted_blocks paired_blocks unpaired_blocks first_p50_ns first_p95_ns last_p50_ns last_p95_ns
tail_published_blocks first_in_tail last_in_tail tail_last_publish_ns""".split()
FIELDS="platform kind round order position variant".split()+COLUMNS


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def binaries(original,simd):
    result={}
    signatures={}
    for host in RUNTIMES:
        target=TARGETS[host]
        for kind in ("plain","refill"):
            for variant,pin in PINS.items():
                arm="base" if variant in "AC" else "head"
                root=original if variant in "AB" else simd
                stem=f"{arm}-{kind}-{target}"
                receipt=json.loads((root/(stem+".json")).read_text())
                exe=root/(stem+(".exe" if host=="wine" else ""))
                assert (receipt["commit"],receipt["arm"],receipt["build_target"])==(pin,arm,target)
                assert (receipt["latency_hooks"],receipt.get("refill_hooks",False))==(False,kind=="refill")
                assert receipt["binary_sha256"]==digest(exe)
                assert receipt["fixture_sha256"]==digest(HERE/"kit"/"active-stereo.hex")
                code=receipt["probe_sha256"].copy()
                del code["build.py"]
                for key,values in ((("audio",arm),receipt["upstream_audio_sha256"]),
                                   (("shim",kind),code),("lock",receipt["cargo_lock_sha256"]),
                                   ("compiler",receipt["rustc"])):
                    assert signatures.setdefault(key,values)==values
                result[host,kind,variant]=(arm,exe)
    return result


def schedule():
    for block in range(12):
        for h in ((0,1) if block%2==0 else (1,0)):
            for cursor in range(4):
                cell=(cursor+block//4+2*h)%4
                kind,voices=CELLS[cell]
                order=ORDERS[(block+cell+2*h)%4]
                for position,variant in enumerate(order,1):
                    yield RUNTIMES[h],kind,block+1,order,position,variant,voices


def run(original,simd,out,recheck):
    command=binaries(original,simd)
    out.mkdir(exist_ok=True)
    raws=out/"records"
    raws.mkdir(exist_ok=True)
    base=os.environ.copy()
    for k in ("LARP_XMA_DUMP","LARP_VOICE_LOG","COUNT_SCALAR","WAYLAND_DISPLAY","VK_ICD_FILENAMES","VK_ADD_DRIVER_FILES"):
        base.pop(k,None)
    base.update(LARP_AUDIO_LOCK="0",LARP_XMA_PRIORITY="1",WINEDEBUG="-all",WINEDLLOVERRIDES="mscoree=d;mshtml=d",
                VK_DRIVER_FILES=str(out/"absent-driver.json"))
    wine=base["WINE"]
    assert Path(wine).is_file() and Path(base["WINEPREFIX"]).is_dir()
    rows=[]
    receipts=[]
    for host,kind,block,order,pos,variant,voices in schedule():
        arm,exe=command[host,kind,variant]
        ticks,ring=(400,12) if voices==16 else (300,4)
        file=raws/f"{block:02d}-{host}-{kind}-{voices}-{pos}-{variant}.txt.gz"
        if not file.exists():
            assert not recheck,file
            cmd=([wine] if host=="wine" else [])+[str(exe),"balanced",str(ticks),str(voices),str(ring),"4"]
            obs=sp.run(cmd,capture_output=True,env=base|{"XMA_REFILL_RAW":str(int(kind=="refill"))},timeout=45)
            if obs.returncode:
                sys.stderr.buffer.write(obs.stderr[-1500:])
                raise RuntimeError((file.name,obs.returncode))
            output=obs.stdout.decode()
        else:
            with gzip.open(file,"rt") as fh:
                output=fh.read()
        matrix.ARMS={arm:PINS[variant]}
        values=matrix.verify(output,arm,False) if kind=="plain" else refill_matrix.validate(output,arm,True,matrix)
        assert values["target"]==TARGETS[host] and values["scenario"]=="balanced"
        assert (int(values["voices"]),int(values["ring"]),int(values["ticks"]),int(values["batch"]))==(voices,ring,ticks,4)
        assert set(values)==set(COLUMNS if kind=="refill" else COLUMNS[:COLUMNS.index("active")])
        if not file.exists():
            pending=file.with_suffix(".part")
            with gzip.open(pending,"wt",compresslevel=2) as fh:
                fh.write(output)
            pending.replace(file)
        rows.append((host,kind,block,order,pos,variant,*[values.get(k,"NA") for k in COLUMNS]))
        receipts.append((file.name,digest(file),digest(exe)))
        if pos==4:
            print(f"{len(rows):03d} / 384",host,kind,voices,block,order,flush=True)
    assert len(rows)==384==len(set(schedule()))
    for name,header,data in [("factor.tsv",FIELDS,rows),("factor-inputs.tsv",["file","gzip_sha256","exe_sha256"],receipts)]:
        expected="".join("\t".join(str(x) for x in row)+"\n" for row in [header,*data])
        path=out/name
        if recheck or path.exists():
            assert path.read_text()==expected,name
        else:
            path.write_text(expected)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("original","simd","output"):
        parser.add_argument(name,type=lambda s:Path(s).resolve())
    parser.add_argument("--recheck",action="store_true")
    a=parser.parse_args()
    run(a.original,a.simd,a.output,a.recheck)

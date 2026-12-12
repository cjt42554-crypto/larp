#!/usr/bin/env python3
"""Run a balanced, translation-only timing series and inspect emitted containers."""
from pathlib import Path
from itertools import permutations
import os
import subprocess as sp
import re
import sys
from hashlib import sha256
from capture import write

ARMS=("prior","trial","cached")
TITLES=tuple(f"{kind}-{depth}-{guest}-{cap}"
             for guest,cap in ((32,32),(64,32),(64,64))
             for kind in ("plain","constant","varying","mixed") for depth in (1,16,64))
BLOCKS=48
COLUMNS="block sequence position reverse arm title count ns bytes blake3"
CODE="arm title bytes sha256 width barriers first_calls"


def schedule():
    orders=list(permutations(ARMS))
    for b in range(BLOCKS):
        # Swap direction between cycles to cover each order in each direction equally.
        seq=orders[b%6]
        reverse=(b+b//6)%2
        for position,arm in enumerate(seq,1):
            yield b+1,"-".join(seq),position,reverse,arm


def invoke(root,arm,cpu,reverse,dest=None):
    env=os.environ.copy()
    for name in ("COST_REVERSE","COST_EXPORT","LARP_HOST_FLOAT","LARP_HOST_NVIDIA","LARP_HOST_MAX_WAVE"):
        env.pop(name,None)
    if dest:
        dest.mkdir()
        env["COST_EXPORT"]=str(dest)
    if reverse:
        env["COST_REVERSE"]="1"
    result=sp.run(["taskset","-c",str(cpu),root/arm,"--ignored","--exact","first_lane_translation_cost",
                   "--nocapture","--test-threads=1"],env=env,text=True,capture_output=True,timeout=120)
    if result.returncode:
        raise RuntimeError(result.stderr)
    assert "test result: ok. 1 passed; 0 failed;" in result.stdout
    values=[line.split("\t")[1:] for line in result.stdout.splitlines() if line.startswith("TIMES\t")]
    assert tuple(r[0] for r in values)==TITLES[::(-1 if reverse else 1)]
    return values


def capture(root,cpu,dxc,dxv,target):
    target.mkdir()
    cases=[]
    for arm in ARMS:
        dest=target/arm
        exports=invoke(root,arm,cpu,0,dest)
        for title,count,ns,length,digest in exports:
            path=dest/(title+".dxil")
            raw=path.read_bytes()
            assert len(raw)==int(length) and raw[:4]==b"DXBC"
            msg=sp.check_output([dxv,path],stderr=sp.STDOUT,text=True)
            assert "Validation succeeded." in msg
            asm=sp.check_output([dxc,"-dumpbin",path],text=True)
            assert "NumThreads=(128,1,1)" in asm
            width=re.findall(r"^; WaveSize=(\d+)$",asm,re.M)
            assert len(width)<=1
            cases.append([arm,title,length,sha256(raw).hexdigest(),*(width or [0]),
                          asm.count("call void @dx.op.barrier("),asm.count("call i32 @dx.op.waveReadLaneFirst.")])
    write(target/"cost-code.tsv",CODE,cases)
    # Export and DXV are outside the measured sequence. Warm each executable once.
    for arm in ARMS:
        invoke(root,arm,cpu,1)
    samples=[]
    for params in schedule():
        block,seq,pos,rev,arm=params
        for row in invoke(root,arm,cpu,rev):
            samples.append([*params,*row])
        if block%6==0 and pos==3:
            print("Completed",block,"blocks",flush=True)
    write(target/"cost-runs.tsv",COLUMNS,samples)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    path,core,dxc,dxv,dest=sys.argv[1:]
    capture(Path(path).resolve(),int(core),dxc,dxv,Path(dest).resolve())

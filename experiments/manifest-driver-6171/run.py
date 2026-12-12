#!/usr/bin/env python3
"""Persist six synthetic pipeline names, then reopen them under one switch change per process."""
from pathlib import Path
import hashlib,csv,os,subprocess as sp,sys
from tempfile import TemporaryDirectory

TEST="pipeline::blobs::tests::warm_lookup_and_derived_names"
KNOBS={"LARP_ALIAS_SHARE":"1","LARP_KEPT_MIPS_MB":"128","LARP_FG_MIDFRAME":"1","LARP_PRELOAD":"1",
       "LARP_SUBRENDER_WORKERS":"4","LARP_UNCLASSIFIED_CONTROL":"1","LARP_HOST_FLOAT":"7","LARP_SHADER_LOOP_LIMIT":"2000"}
START={"LARP_ALIAS_SHARE":"0","LARP_KEPT_MIPS_MB":"64","LARP_FG_MIDFRAME":"0","LARP_PRELOAD":"0",
       "LARP_SUBRENDER_WORKERS":"1","LARP_UNCLASSIFIED_CONTROL":"0","LARP_HOST_FLOAT":"0","LARP_SHADER_LOOP_LIMIT":"1000"}
COLUMNS="arm repetition sequence phase layout route header translation name relative listed present skip described passed compiled loaded"
NEG="arm repetition sequence phase control name"


def inventory(path):
    return {f.relative_to(path).as_posix():hashlib.sha256(f.read_bytes()).hexdigest()
            for f in path.rglob("*") if f.is_file()}


def write(file,header,data):
    with file.open("x") as f:
        writer=csv.writer(f,delimiter="\t",lineterminator="\n")
        writer.writerow(header.split())
        writer.writerows(data)


def run(out,arm,repetition):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(("LARP_","VKD3D_","VK_","RADV_"))}
    for name in ("DISPLAY","WAYLAND_DISPLAY"):
        env.pop(name,None)
    env.update(WINEDEBUG="-all",WINEPREFIX=os.environ["MANIFEST_WINEPREFIX"],WINEDLLOVERRIDES="mscoree=d;mshtml=d",
               VK_DRIVER_FILES=str(out/"absent-icd.json"),XDG_CACHE_HOME=str(out/"cache"),TMPDIR=str(out/"tmp"),
               FIXTURE_SHADERS="Z:"+str(out/"shaders"))
    for label in ("cache","tmp"):
        (out/label).mkdir(exist_ok=True)
    data,other=[],[]
    exe=out/(arm+"-paths.exe")
    dest=out/f"{arm}-series{repetition}"
    dest.mkdir()
    with TemporaryDirectory(dir=out,prefix="name-store-") as tmp:
        store=Path(tmp)
        (store/"fixture-marker").write_bytes(b"synthetic-name-probe")
        steps=list(KNOBS)
        if repetition%2==0:
            steps.reverse()
        for index,phase in enumerate(["seed","baseline",*steps,"reopen"]):
            overrides={phase:KNOBS[phase]} if phase in KNOBS else {}
            scope=env|START|overrides|{"FIXTURE_PHASE":phase,"FIXTURE_ROOT":"Z:"+str(store)}
            cmd=["xvfb-run","-a",scope["MANIFEST_WINE"],exe,"--test-threads=1","--exact","--nocapture",TEST]
            log=dest/f"{index:02d}.txt"
            with log.open("x") as f:
                rc=sp.run(cmd,cwd=dest,env=scope,stdout=f,stderr=sp.STDOUT,timeout=180)
            text=log.read_text()
            if rc.returncode or "test result: ok. 1 passed; 0 failed;" not in text:
                raise RuntimeError(log.name+"\n"+text[-1000:])
            if index==0:
                files=inventory(store)
                assert len(files)==25,sorted(files)
            else:
                assert files==inventory(store),"a read changed the store"
            for label,n,where in (("LOOKUP",12,data),("ALT",7,other)):
                rows=[s.split("\t")[1:] for s in text.splitlines() if s.startswith(label+"\t")]
                assert len(rows)==n and all(r[0]==phase for r in rows)
                where.extend((arm,repetition,index,*r) for r in rows)
    write(dest/"paths.tsv",COLUMNS,data)
    write(dest/"controls.tsv",NEG,other)
    print(arm,repetition,len(data),"primary rows,",len(other),"controls",flush=True)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    out=Path(sys.argv[1]).resolve(strict=True)
    for arm in sys.argv[2:] or ("main","alias","scopes"):
        for i in (1,2):
            run(out,arm,i)

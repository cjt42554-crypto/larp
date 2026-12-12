#!/usr/bin/env python3
"""Compare unknown vs known maximum widths through the real warm identity and on-disk shader cache."""
from pathlib import Path
import csv
import os
import re
import shutil
import subprocess as sp
import sys

ORDERS=((0,64,64,0),(64,0,0,64),(0,32,32,0),(32,64,64,32),(64,32,0,0,32,64),(0,32,64,64,32,0))


def check(test,note):
    if not test:
        raise ValueError(note)


def run(root,out):
    out.mkdir()
    inputs=root/"profile-export/keyed"
    off=(inputs/"keyed-amd-unknown-dynamic.dxil").read_bytes()
    on=(inputs/"keyed-amd-wave64-wine-dynamic.dxil").read_bytes()
    check(off== (inputs/"keyed-amd-wave32-dynamic.dxil").read_bytes() and off!=on,"need two distinct translations")
    os.environ.update(WINEPREFIX=os.environ["CHECK_PREFIX"],WINEDEBUG="-all",WINEDLLOVERRIDES="mscoree=d;mshtml=d",
                      VK_DRIVER_FILES=str(out/"no-device.json"),XDG_CACHE_HOME=str(out/"scratch"),LARP_HOST_FLOAT="0")
    for name in ("VK_ICD_FILENAMES","VK_ADD_DRIVER_FILES","LARP_HOST_MAX_WAVE","LARP_HOST_NVIDIA"):
        os.environ.pop(name,None)
    records=[]
    for arm in ("unkeyed","keyed"):
        digests={}
        executable=root/f"{arm}-larp-gpu.exe"
        for trial,seq in enumerate(ORDERS):
            folder=out/f"{arm}-{trial}"
            folder.mkdir()
            (folder/"off.dxil").write_bytes(off)
            (folder/"on.dxil").write_bytes(on)
            seen={}
            for pos,width in enumerate(seq):
                command=[os.environ["LEGACY_WINE"],str(executable),"--test-threads=1","--nocapture","--ignored",
                         "--exact","shader_cache::profile_test::persist_one_translation","pipeline::manifest::profile_test::translation_digest"]
                status=sp.run(command,env=dict(os.environ,CHECK_WAVE=str(width),CHECK_DIR="Z:"+folder.as_posix()),
                              cwd=folder,stdout=sp.PIPE,stderr=sp.STDOUT,text=True,errors="replace",timeout=75)
                (folder/f"step-{pos}.log").write_text(status.stdout)
                gate=int(width==64)
                hit,=re.findall(rf"CACHE_CHECK wave={width} gate={gate} build=([a-f0-9]{{64}}) converted=([01]) served=(on|off) correct=([01])",status.stdout)
                manifest,=re.findall(rf"MANIFEST_CHECK wave={width} gate={gate} digest=([a-f0-9]{{64}})",status.stdout)
                digest,converted,served,correct=hit
                group=width if arm=="keyed" else (32 if width==32 else 0)
                first=group not in seen
                value=seen.setdefault(group,"on" if gate else "off")
                ok=int(value==("on" if gate else "off"))
                check((int(converted),served,int(correct))==(int(first),value,ok),(arm,trial,pos,hit))
                check(status.returncode==(0 if ok else 101),status.stdout[-460:])
                if ok:
                    check("test result: ok. 2 passed; 0 failed;" in status.stdout,"test count")
                else:
                    check("test result: FAILED. 1 passed; 1 failed;" in status.stdout,"failure count")
                    check("the requested profile must get its own result" in status.stdout,"unexpected failure")
                check(digests.setdefault(group,(digest,manifest))==(digest,manifest),"inconsistent digests")
                records.append((arm,trial,pos,width,gate,converted,served,correct,group))
            print(arm,trial,seq,"checked",flush=True)
        for key in (0,1):
            check(len({row[key] for row in digests.values()})==len(digests),"same digest in separate groups")
    with (out/"results.tsv").open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow("arm trial step max_width policy converted served correct digest_group".split())
        w.writerows(records)


if __name__=="__main__":
    run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())

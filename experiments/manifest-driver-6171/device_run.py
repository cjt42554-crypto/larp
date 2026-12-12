#!/usr/bin/env python3
"""Create synthetic host PSOs in a disposable Wine prefix. Do not draw or dispatch."""
from pathlib import Path
import os
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from run import START,KNOBS,inventory

TEST="pipeline::host::replacement_fallback_tests::exercise_real_creation_and_cache"


def run(out,arm,repetition):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(("LARP_","VKD3D_","VK_","RADV_"))}
    for name in ("DISPLAY","WAYLAND_DISPLAY"):
        env.pop(name,None)
    root=out/f"device-{arm}"
    exe=root/(arm+"-paths.exe")
    dest=root/f"run{repetition}"
    dest.mkdir()
    for sub in ("xdg","tmp"):
        (dest/sub).mkdir()
    env.update(WINEDEBUG="-all",WINEPREFIX=os.environ["DEVICE_PREFIX"],
               WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d",
               VK_DRIVER_FILES=os.environ["NVIDIA_DRIVER"],XDG_CACHE_HOME=str(dest/"xdg"),
               TMPDIR=str(dest/"tmp"),FIXTURE_SHADERS="Z:"+str(out/"shaders"),
               DXVK_CONFIG="dxgi.hideNvidiaGpu = False",VKD3D_DEBUG="info",VKD3D_SHADER_CACHE="0",
               __GL_SHADER_DISK_CACHE="0",MESA_SHADER_CACHE_DISABLE="true")
    assert Path(env["VK_DRIVER_FILES"]).is_file()
    assert Path(env["WINEPREFIX"]).is_dir()
    steps=list(KNOBS)
    if repetition%2==0:
        steps.reverse()
    with TemporaryDirectory(dir=dest,prefix="private-cache-") as tmp:
        store=Path(tmp)
        (store/"fixture-marker").write_bytes(b"single-adapter-pso-probe")
        for index,phase in enumerate(["seed","baseline",*steps,"reopen"]):
            overrides={phase:KNOBS[phase]} if phase in KNOBS else {}
            scope=env|START|overrides|{"FIXTURE_PHASE":phase,"FIXTURE_ROOT":"Z:"+str(store)}
            log=dest/f"{index:02d}.txt"
            cmd=["xvfb-run","-a",scope["MANIFEST_WINE"],exe,"--test-threads=1","--ignored","--exact","--nocapture",TEST]
            with log.open("x") as f:
                rc=sp.run(cmd,cwd=dest,env=scope,stdout=f,stderr=sp.STDOUT,timeout=180)
            data=log.read_text()
            if rc.returncode or "test result: ok. 1 passed; 0 failed;" not in data:
                raise RuntimeError(log.name+"\n"+data[-1260:])
            assert "DEVICE\t10de:2d59\tblobs-" in data and "Found device: NVIDIA" in data
            assert data.count("\nDRIVER\t")==5
            if index==0:
                files=inventory(store)
                assert len(files)==11,sorted(files)
            else:
                assert files==inventory(store),"stored files changed"
            print(arm,repetition,index,phase,"passed",flush=True)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    out=Path(sys.argv[1]).resolve(strict=True)
    for arm in sys.argv[2:] or ("main","alias"):
        for i in (1,2):
            run(out,arm,i)

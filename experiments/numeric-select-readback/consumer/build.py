#!/usr/bin/env python3
"""Run serial offline builds in temporary exports with a shared Cargo dependency directory."""
import json
import os
import subprocess as sp
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
import shutil
import sys
from stage import stage

repo=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
out.mkdir(exist_ok=True)
os.environ.update(CARGO_INCREMENTAL="0", CARGO_PROFILE_TEST_DEBUG="0",
                  CARGO_TARGET_DIR=str(out/"target"),GIT_NO_LAZY_FETCH="1")
for arm in sys.argv[3:]:
    with TemporaryDirectory(prefix="probe-",dir=out) as wd:
        dest=Path(wd)
        results=stage(repo,dest,arm)
        for root in ("larp-shader","larp-core"):
            for f in (dest/"crates"/root).rglob("*.rs"):
                f.touch()
        cmd=["cargo","test",*(["--release"] if arm.endswith("-opt") else []),"--locked","--offline","--lib","--target","x86_64-pc-windows-gnu",
             "-j","3","-p","larp-shader","--no-run","--message-format=json"]
        with (out/(arm+".build")).open("w") as f:
            proc=sp.run(cmd,cwd=dest,stdout=sp.PIPE,stderr=f,text=True)
        messages=[json.loads(s) for s in proc.stdout.splitlines()]
        if proc.returncode:
            for message in messages:
                if message.get("reason")=="compiler-message" and message["message"]["level"]=="error":
                    print(message["message"]["rendered"],file=sys.stderr)
            proc.check_returncode()
        exe,=[m["executable"] for m in messages if m["reason"]=="compiler-artifact" and not m["fresh"] and
              m["target"]["name"]=="larp_shader" and m["profile"]["test"]]
        path=out/(arm+"-larp-shader.exe")
        if path.exists():
            raise FileExistsError(path)
        shutil.copy2(exe,path)
        print(arm,*results,sha256(path.read_bytes()).hexdigest(),sep="\t",flush=True)

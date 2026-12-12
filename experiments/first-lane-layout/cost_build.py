#!/usr/bin/env python3
"""Build exactly the same native translation benchmark on three emitter variants."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import os
import subprocess as sp
import json
import shutil
import sys

from stage import HERE,MAIN,EM
BASES={"prior":"aware","trial":"experiment","cached":"bounded"}


def prepare(repo,root,name):
    with sp.Popen(["git","-C",repo,"archive",MAIN],stdout=sp.PIPE) as p:
        sp.run(["tar","-C",root,"-xf","-"],stdin=p.stdout,check=True)
        if p.wait():
            raise RuntimeError("failed to export source")
    sp.run(["git","-C",root,"apply","--whitespace=error-all",HERE/(BASES[name]+".patch")],check=True)
    test=root/"crates/larp-shader/tests/perf_parity.rs"
    with test.open("a") as f:
        f.write("\n"+(HERE/"cost.rs").read_text())
    return [sha256(file.read_bytes()).hexdigest() for file in [test,root/EM/"lower.rs",root/EM/"alike.rs"]]


def build(repo,out,name):
    env=os.environ.copy()
    env.update(CARGO_NET_OFFLINE="true",CARGO_INCREMENTAL="0",CARGO_PROFILE_RELEASE_DEBUG="0",
               CARGO_TARGET_DIR=str(out/"target"))
    with TemporaryDirectory(dir=out,prefix="source-") as tmp:
        path=Path(tmp)
        hashes=prepare(repo,path,name)
        for f in (path/"crates").rglob("*.rs"):
            f.touch()
        cmd=["cargo","test","--offline","--locked","--release","--test","perf_parity","-j","3","-p","larp-shader",
             "--no-run","--message-format=json"]
        with (out/(name+".compile")).open("w") as log:
            process=sp.run(cmd,cwd=path,env=env,stdout=sp.PIPE,stderr=log,text=True,timeout=600)
        data=[json.loads(line) for line in process.stdout.splitlines()]
        if process.returncode:
            for m in data:
                if m["reason"]=="compiler-message" and m["message"]["level"]=="error":
                    print(m["message"]["rendered"],file=sys.stderr)
            process.check_returncode()
        binary,=[record["executable"] for record in data if record["reason"]=="compiler-artifact"
                 and record["target"]["name"]=="perf_parity" and record["profile"]["test"] and not record["fresh"]]
        target=out/name
        if target.exists():
            raise FileExistsError(target)
        shutil.copy2(binary,target)
        print(name,MAIN,*hashes,sha256(target.read_bytes()).hexdigest(),sep="\t",flush=True)


if __name__=="__main__":
    repo,out=map(lambda s:Path(s).resolve(),sys.argv[1:3])
    out.mkdir(exist_ok=True)
    for name in sys.argv[3:] or BASES:
        build(repo,out,name)

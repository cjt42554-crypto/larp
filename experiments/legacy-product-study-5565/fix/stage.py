#!/usr/bin/env python3
"""Prepare unchanged, test-only and fixed library test exports."""
from pathlib import Path
from hashlib import sha256
import subprocess as sp
import sys

HERE=Path(__file__).resolve().parent
PIN="2b581cc9c85a508a43ccb9dfa9870f22e5bc1831"
FIX="084b0e792935c0f4d05ec4933d70b29c932ee20f"
EM="crates/larp-shader/src/emit/"
BASE_FILES=("bitcode.rs","buffer_tests.rs","lower.rs")


def stage(repo,out,arm,check_commit=False):
    patch={"fresh":None,"tests":"red.patch","corrected":"sign.patch"}[arm]
    root=out/arm
    root.mkdir()
    with sp.Popen(["git","-C",repo,"archive",PIN],stdout=sp.PIPE) as child:
        sp.run(["tar","-C",root,"-xf","-"],stdin=child.stdout,check=True)
        if child.wait():
            raise RuntimeError("source export failed")
    if patch:
        sp.run(["git","-C",root,"apply","--whitespace=error-all",HERE/patch],check=True)
    if check_commit and arm=="corrected":
        git=lambda *args:sp.check_output(["git","-C",repo,*args])
        assert git("rev-parse",FIX+"^").decode().strip()==PIN
        assert set(git("diff","--name-only",PIN,FIX).decode().splitlines())=={EM+f for f in BASE_FILES}
        for f in BASE_FILES:
            assert (root/(EM+f)).read_bytes()==git("show",FIX+":"+EM+f)
    return [sha256((root/(EM+name)).read_bytes()).hexdigest() for name in BASE_FILES]


if __name__=="__main__":
    repo,out=map(lambda p:Path(p).resolve(),sys.argv[1:3])
    out.mkdir(exist_ok=True)
    for name in ("fresh","tests","corrected"):
        print(name,*stage(repo,out,name,"--check-commit" in sys.argv[3:]),sep="\t")

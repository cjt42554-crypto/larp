#!/usr/bin/env python3
"""Create separate base or topic exports. The optional collection hook is test-only."""
from pathlib import Path
from hashlib import sha256
import os
import subprocess as sp
import sys

BEFORE="b4d39f087516261f6912bd97a95ee8a68194033b"
MAIN="b6326a02c7b50753c6aadac8d33d157a94c67be3"
THREAD="8136ef6b1adf23cf537dabd5a98597bd9e67b89a"
MERGES={BEFORE:"b33daa0640de46d727b7eeed955458a8889948e0",MAIN:"a73c35fba62205fb59d0524f842bff5710b9f6e1"}
EM=Path("crates/larp-shader/src/emit")
KIT=Path(__file__).resolve().parent


def stage(repo,out,arm):
    os.environ["GIT_NO_LAZY_FETCH"]="1"
    src=arm.removeprefix("emit-")
    if src not in ("old-main","old-trial","main","trial"):
        raise ValueError(arm)
    pin=BEFORE if src.startswith("old-") else MAIN
    if src.endswith("trial"):
        target=sp.check_output(["git","-C",repo,"merge-tree","--write-tree",pin,THREAD],text=True).strip()
        if target!=MERGES[pin]:
            raise ValueError(target)
    else:
        target=pin
    dest=out/arm
    dest.mkdir()
    with sp.Popen(["git","-C",repo,"archive",target],stdout=sp.PIPE) as p:
        sp.run(["tar","-C",dest,"-xf","-"],stdin=p.stdout,check=True)
        if p.wait():
            raise RuntimeError("git archive failed")
    if src.endswith("trial"):
        for path in ("quotient.patch","integer.patch","center.patch"):
            sp.run(["git","-C",dest,"apply","--whitespace=error-all",KIT/path],check=True)
    if arm.startswith("emit-"):
        f=dest/EM/"buffer_tests.rs"
        s=f.read_text()
        token="mod gpu {\n"
        if s.count(token)!=1:
            raise ValueError("unexpected gpu test module")
        f.write_text(s.replace(token,token+"    mod writer;\n"))
        folder=f.with_suffix("")/"gpu"
        folder.mkdir(exist_ok=True,parents=True)
        with (folder/"writer.rs").open("xb") as stream:
            stream.write((KIT/"writer.rs").read_bytes())
    print(arm,pin,target,*[sha256((dest/EM/f).read_bytes()).hexdigest() for f in
                          ("buffer_tests.rs","bitcode.rs","lower.rs")],sep="\t")


if __name__=="__main__":
    repo,dest,*names=sys.argv[1:]
    for name in names:
        stage(Path(repo).resolve(),Path(dest).resolve(),name)

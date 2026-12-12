#!/usr/bin/env python3
"""Build the four fixed arms with matching plain and publication-observer fixtures."""
from pathlib import Path
import shutil
import subprocess as sp
import sys
from factor import HERE,PINS,TARGETS


def source(pair):
    text=(HERE/"kit/build.py").read_text()
    if pair=="stock":
        for old,new in (("C","A"),("D","B")):
            if text.count(PINS[old])!=1:
                raise ValueError("source pin count")
            text=text.replace(PINS[old],PINS[new])
    elif pair!="simd":
        raise ValueError(pair)
    return text


def verify_tree(repo):
    git=lambda *args:sp.check_output(["git","-C",repo,*args],text=True).strip()
    if git("merge-tree","--write-tree",PINS["B"],PINS["C"])!=PINS["D"]:
        raise ValueError("mismatched merge tree")
    paths=["Cargo.toml","tools/audio-tests","crates/larp-formats","crates/larp-hle/src/modules/audio.rs"]
    for i,j,expected in (("A","B",paths[-1]),("C","D",paths[-1]),
                         ("A","C","crates/larp-formats/src/xma.rs"),("B","D","crates/larp-formats/src/xma.rs")):
        if git("diff","--name-only",PINS[i],PINS[j],"--",*paths)!=expected:
            raise ValueError((i,j,"unexpected file changes"))


def build(repo,out):
    verify_tree(repo)
    out.mkdir(parents=True,exist_ok=False)
    for group in ("stock","simd"):
        kit=out/("kit-"+group)
        shutil.copytree(HERE/"kit",kit)
        (kit/"build.py").write_text(source(group))
        for host,target in TARGETS.items():
            args=[repo,out/group,"--offline"]
            if host=="wine":
                args+=["--target",target]
            sp.run([sys.executable,"-B",kit/"build.py",*args],check=True)
            sp.run([sys.executable,"-B",HERE/"refill/build_refill.py",kit,*args],check=True)


if __name__=="__main__":
    checkout=Path(sys.argv[1]).resolve()
    if len(sys.argv)==2:
        verify_tree(checkout)
        print("Verified each of the four source contrasts.")
    else:
        build(checkout,Path(sys.argv[2]).resolve())

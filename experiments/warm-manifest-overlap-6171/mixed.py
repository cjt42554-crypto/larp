#!/usr/bin/env python3
"""Reconcile the two runtime-only list changes on the v1 and v2 test trees."""

from pathlib import Path
import subprocess as sp
from prepare import PINS, SRC, KIT, install
import sys

def export(repo, out, arm):
    def git(*args):
        return sp.check_output(["git","-C",repo,*args])
    arena = PINS["6194"]
    if arm == "combined-v2":
        pin = git("merge-tree","--write-tree",PINS["5983"],arena).decode().strip()
        if pin != "3b8a04264071e81ca1fa620640e050b0d46097e1":
            raise ValueError("unexpected two-branch trial tree")
    elif arm == "combined-v1":
        pin = arena
    else:
        raise ValueError(arm)
    out.mkdir()
    with sp.Popen(["git","-C",repo,"archive",pin],stdout=sp.PIPE) as child:
        sp.run(["tar","-xf","-","-C",out],stdin=child.stdout,check=True)
        if child.wait():
            raise RuntimeError("git archive failed")
    def apply(diff):
        sp.run(["git","apply","--whitespace=error-all","-"],cwd=out,input=diff,check=True)
    if arm == "combined-v2":
        apply((KIT/"arena-scope.patch").read_bytes())
    # Only the array shape differs at this hunk. Preserve the alias commit's
    # conversion to a slice, avoiding a new handwritten length.
    delta = git("diff","--no-color","--no-ext-diff","--unified=2",PINS["main"],PINS["6192"],"--",SRC)
    marker = b"-const RUNTIME_ONLY: [&str; 36] = ["
    if delta.count(marker) != 1:
        raise ValueError("unexpected list change")
    apply(delta.replace(marker, marker.replace(b"36", b"37")))
    text=(out/SRC).read_text()
    region=text.split("const RUNTIME_ONLY: &[&str] = &[",1)[1].split("];",1)[0]
    for key in ("LARP_ALIAS_SHARE","LARP_ARENA_KEEP"):
        if region.count('"'+key+'"') != 1:
            raise ValueError("missing or duplicated exclusion")
    print(arm,pin,*install(out),sep="\t")


if __name__ == "__main__":
    export(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3])

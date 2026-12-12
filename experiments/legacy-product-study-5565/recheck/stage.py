from pathlib import Path
from hashlib import sha256
import subprocess as sp

MAIN="83dd1af615c19d35ec785069f89cf1d80f44560e"
FIX="084b0e792935c0f4d05ec4933d70b29c932ee20f"
TREE="05329f8a4bd13376bf26730c1f335b0dff4ac7d9"
FILES=("bitcode.rs","buffer_tests.rs","lower.rs")
HERE=Path(__file__).resolve().parent


def stage(repo,dest,arm):
    if arm not in ("mainline","signed"):
        raise ValueError(arm)
    git=lambda *a:sp.check_output(["git","-C",repo,*a],text=True).strip()
    tree=git("merge-tree","--write-tree",MAIN,FIX)
    if tree!=TREE:
        raise RuntimeError("merge mismatch")
    with sp.Popen(["git","-C",repo,"archive",MAIN],stdout=sp.PIPE) as p:
        sp.run(["tar","-C",dest,"-xf","-"],stdin=p.stdout,check=True)
        if p.wait():
            raise RuntimeError("source export failed")
    actual=MAIN if arm=="mainline" else TREE
    if arm=="signed":
        sp.run(["git","-C",dest,"apply","--whitespace=error-all",HERE.parent/"fix/sign.patch"],check=True)
    ids=[actual]
    for name in FILES:
        path="crates/larp-shader/src/emit/"+name
        if git("hash-object",dest/path)!=git("rev-parse",actual+":"+path):
            raise RuntimeError(path)
        ids.append(sha256((dest/path).read_bytes()).hexdigest())
    return ids

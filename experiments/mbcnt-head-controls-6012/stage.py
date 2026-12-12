"""Pinned before/after and observation-only variants for the updated lane test."""
from hashlib import sha256
from pathlib import Path
import subprocess as sp
import controls

PARENT="88394f66440745faeacb5d1747e1f49a07d09629"
HEAD="3486ca253ed3327f658ad30395611f225de38668"
TOPIC="8136ef6b1adf23cf537dabd5a98597bd9e67b89a"
TREE="c8aa0be312fbadc281080beb72b0c23b309708b0"
PATH="crates/larp-shader/src/emit/buffer_tests.rs"
HERE=Path(__file__).resolve().parent


def stage(repo,dest,arm):
    git=lambda *x:sp.check_output(["git","-C",repo,*x],text=True).strip()
    if git("show","--format=%P","--no-patch",HEAD)!=TOPIC+" "+PARENT:
        raise ValueError("parent change")
    if git("rev-parse",HEAD+"^{tree}")!=TREE or git("diff","--name-only",PARENT,HEAD)!=PATH:
        raise ValueError("unexpected input tree")
    if arm not in ("main","head","trace","width","rows","moved",*controls.VARIANTS):
        raise ValueError(arm)
    source=PARENT if arm=="main" else HEAD
    with sp.Popen(["git","-C",repo,"archive",source],stdout=sp.PIPE) as child:
        sp.run(["tar","-C",dest,"-xf","-"],stdin=child.stdout,check=True)
        if child.wait():
            raise RuntimeError("failed export")
    patches=[]
    if arm=="trace" or arm in controls.VARIANTS:
        patches.append("trace-confirmation.patch")
    if arm in ("width","rows","moved"):
        patches.append("mbcnt-width-readback.patch")
    if arm in ("rows","moved"):
        patches.append("readback-traces.patch")
    if arm=="moved":
        patches.append("negative-input.patch")
    for patch in patches:
        sp.run(["git","-C",dest,"apply","--whitespace=error-all",HERE/patch],check=True)
    if arm in controls.VARIANTS:
        controls.control(dest/PATH,arm)
    return [source,sha256((dest/PATH).read_bytes()).hexdigest()]

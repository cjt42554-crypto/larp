#!/usr/bin/env python3
"""Assemble pinned shader, readback and cache fixtures in separate scratch exports."""
from pathlib import Path
from hashlib import sha256
import sys
import subprocess as sp

PIN="b4d39f087516261f6912bd97a95ee8a68194033b"
HERE=Path(__file__).resolve().parent
EM="crates/larp-shader/src/emit/"
INT="legacy-zero-int32-guards.patch"
LOWER=EM+"lower.rs"


def replace(text,old,new):
    if text.count(old)!=1:
        raise ValueError(old)
    return text.replace(old,new)


def stage(repo,out,name):
    dest=out/name
    dest.mkdir()
    with sp.Popen(["git","-C",repo,"archive",PIN],stdout=sp.PIPE) as child:
        sp.run(["tar","-xf","-","-C",dest],stdin=child.stdout,check=True)
        if child.wait():
            raise RuntimeError("git archive failed")
    def patch(file,*args):
        sp.run(["git","-C",dest,"apply","--whitespace=error-all",*args,HERE/file],check=True)
    mode=name.removeprefix("probe-")
    current=mode in ("guarded","direct","cross")
    if current:
        patch("guarded.patch")
    if mode=="direct":
        patch("direct-control.patch")
    if mode=="integer":
        patch(INT)
    if mode=="cross":
        patch(INT,"--exclude="+LOWER)
        diff=(HERE/INT).read_text().split("+++ b/"+LOWER+"\n",1)[1]
        old="".join(t[1:] for t in diff.splitlines(True) if t.startswith("-"))
        updated="".join(t[1:] for t in diff.splitlines(True) if t.startswith("+"))
        f=dest/LOWER
        s=f.read_text()
        start=s.index("    fn legacy_mul(")
        f.write_text(s[:start]+replace(s[start:],old,updated))
    if mode not in ("base","guarded","direct","integer","cross"):
        raise ValueError(mode)
    if name.startswith("probe-"):
        source=dest/(EM+"buffer_tests.rs")
        text=source.read_text()
        stub=(HERE/"strict.rs").read_text().replace("@REVISION@",mode).replace("@HAS_GATE@",str(current).lower())
        override="""if !profile.nvidia && !profile.amd_on_wine { Some(false) } else { None }"""
        statement="lower::TEST_LEGACY_MUL_FORM.set("+override+");" if current else ""
        stub=replace(stub,"@OVERRIDE@",statement)
        stub=replace(stub,"@ENABLED@","lower::legacy_mul_selects_operands()" if current else "false")
        marker="    mod host_float_tests {\n        use super::*;\n"
        text=replace(text,marker,"    mod compare;\n\n"+marker+"\n"+stub)
        folder=dest/(EM+"buffer_tests/gpu")
        folder.mkdir(exist_ok=True,parents=True)
        with (folder/"compare.rs").open("xb") as f:
            f.write((HERE/"compare.rs").read_bytes())
        source.write_text(text)
    print(name,*[sha256((dest/(EM+p)).read_bytes()).hexdigest() for p in ("lower.rs","bitcode.rs","buffer_tests.rs")],sep="\t")


if __name__=="__main__":
    repo,out,*names=sys.argv[1:]
    for name in names:
        stage(Path(repo).resolve(),Path(out).resolve(),name)
